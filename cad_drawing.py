# This file is part of Prometheus
# https://inl.gov/super-intelligence/prometheus/
#
# Copyright 2026 Battelle Energy Alliance, LLC
# All rights reserved, see NOTICE.txt for full restrictions
# https://github.com/idaholab/prometheus_core/blob/main/NOTICE.txt
#
# Licensed under the MIT License, please see LICENSE for details
# https://github.com/idaholab/prometheus_core/blob/main/LICENSE
#
# SPDX-License-Identifier: MIT

"""2D line drawings of CAD files for the Prometheus CAD Agent.

``draw_views`` makes one sheet with three labeled views side by side (front,
top, isometric): an SVG written by build123d's ``ExportSVG``, converted to PNG
with CairoSVG. Nothing here talks to the platform.

How:

1. OpenCascade's hidden-line removal (build123d ``project_to_viewport``) gives
   the visible and hidden edges of the whole model for each view, flattened to
   2D. The whole assembly is projected at once, so a part behind another one is
   drawn hidden.
2. Each view's edges are moved to their own panel, side by side, in one 2D
   coordinate system, and the view labels are build123d ``Text`` shapes. All of
   it goes into a single ``ExportSVG``, so the three views share one scale, as on
   an engineering drawing. Layers: ``visible`` (solid), ``hidden`` (dashed), and
   ``text`` (filled).
3. CairoSVG converts the SVG to a PNG of the requested width, on white (the SVG
   background is transparent, which would hide black lines on a dark chat theme).

Projection blocks: call ``draw_views`` from a worker thread. CairoSVG needs the
system Cairo library (the image installs libcairo2).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import build123d as bd

import cad_render

# View name -> (camera direction from the model center, up vector). Parallel
# projection for all three: the isometric view is an isometric axonometry.
VIEWS = {
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "iso": ((1.0, 1.0, 1.0), (0.0, 0.0, 1.0)),
}
VIEW_TITLES = {"front": "Front", "top": "Top", "iso": "Isometric"}
FONT = "DejaVu Sans"  # installed in the image with libcairo2; OpenCascade falls back if missing
# Hex integers: ExportSVG deprecates 0-255 RGB tuples.
INK = 0x111111
HIDDEN_INK = 0x787878
CAPTION_INK = 0x444444


class DrawingError(ValueError):
    """A user-facing problem with the file to draw."""


@dataclass
class Projection:
    visible: list[bd.Edge]  # 2D edges (z = 0) in the view's own coordinates
    hidden: list[bd.Edge]

    def bounding_box(self, hidden_lines: bool = True) -> bd.BoundBox:
        edges = self.visible + self.hidden if hidden_lines else (self.visible or self.hidden)
        return bd.Compound(children=edges).bounding_box()


@dataclass
class DrawingResult:
    png: Path
    svg: Path
    visible_edges: dict[str, int]
    hidden_edges: dict[str, int]
    hidden_lines: bool


def load_shape(path: Path) -> bd.Shape:
    """The whole model of a STEP file (an assembly stays one compound)."""
    fmt = cad_render.detect_format(path)
    if fmt != "step":
        raise DrawingError(
            "Line drawings need a STEP file: an STL is a triangle mesh without the exact "
            "edges of the model. Use cad_render_views for STL files."
        )
    try:
        shape = bd.import_step(path)
    except Exception as exc:  # OpenCascade raises plain exceptions on bad files
        raise DrawingError(f"Could not read the STEP file: {exc}") from None
    if not shape.solids() and not shape.faces():
        raise DrawingError("The STEP file has no geometry to draw.")
    return shape


def project(shape: bd.Shape, view: str) -> Projection:
    """Visible and hidden edges of ``shape`` seen from ``view``, in 2D."""
    direction, up = VIEWS[view]
    box = shape.bounding_box()
    center = box.center()
    distance = max(box.diagonal, 1e-9) * 4
    norm = sum(d * d for d in direction) ** 0.5
    origin = tuple(c + d / norm * distance for c, d in zip((center.X, center.Y, center.Z), direction))
    visible, hidden = shape.project_to_viewport(origin, up, look_at=(center.X, center.Y, center.Z))
    if not visible and not hidden:
        raise DrawingError(f"Nothing to draw in the {VIEW_TITLES[view].lower()} view.")
    return Projection(visible=list(visible), hidden=list(hidden))


def build_sheet(
    projections: dict[str, Projection], hidden_lines: bool = True, title: str = ""
) -> bd.ExportSVG:
    """One ExportSVG with the views side by side at one scale, labeled.

    Sizes are in model units, relative to the largest view, so line weights and
    text look the same whatever the size of the model.
    """
    boxes = {name: p.bounding_box(hidden_lines) for name, p in projections.items()}
    largest = max(max(b.size.X, b.size.Y) for b in boxes.values())
    panel = largest * 1.35  # panel pitch: the largest view plus room between views
    line = panel * 0.004

    svg = bd.ExportSVG(unit=bd.Unit.MM, margin=panel * 0.08)
    svg.add_layer("hidden", line_color=HIDDEN_INK, line_weight=line * 0.6, line_type=bd.LineType.HIDDEN)
    svg.add_layer("visible", line_color=INK, line_weight=line)
    svg.add_layer("text", fill_color=INK, line_color=None, line_weight=0)
    svg.add_layer("caption", fill_color=CAPTION_INK, line_color=None, line_weight=0)

    label_y = largest / 2 + panel * 0.12
    for i, (name, proj) in enumerate(projections.items()):
        center = boxes[name].center()
        to_panel = bd.Location((i * panel - center.X, -center.Y, 0))
        if hidden_lines and proj.hidden:
            svg.add_shape([e.moved(to_panel) for e in proj.hidden], layer="hidden")
        if proj.visible:
            svg.add_shape([e.moved(to_panel) for e in proj.visible], layer="visible")
        label = bd.Text(VIEW_TITLES[name], font_size=panel * 0.07, font=FONT)
        svg.add_shape(label.moved(bd.Location((i * panel, label_y, 0))), layer="text")

    caption = "All views at the same scale." + (" Hidden edges dashed." if hidden_lines else "")
    if title:
        caption = f"{title}. {caption}"
    text = bd.Text(
        caption, font_size=panel * 0.04, font=FONT, text_align=(bd.TextAlign.LEFT, bd.TextAlign.TOPFIRSTLINE)
    )
    svg.add_shape(text.moved(bd.Location((-panel * 0.5, -largest / 2 - panel * 0.1, 0))), layer="caption")
    return svg


def draw_views(
    shape: bd.Shape,
    out_png: Path,
    hidden_lines: bool = True,
    title: str = "",
    width: int = 1500,
) -> DrawingResult:
    """Project the three views, write ``<stem>.svg`` next to ``out_png`` with
    ExportSVG, and convert it to a PNG ``width`` pixels wide with CairoSVG."""
    import cairosvg

    width = int(min(max(width, 600), 3000))
    projections = {name: project(shape, name) for name in VIEWS}
    svg_path = out_png.with_suffix(".svg")
    build_sheet(projections, hidden_lines=hidden_lines, title=title).write(str(svg_path))
    cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), output_width=width, background_color="white")
    return DrawingResult(
        png=out_png,
        svg=svg_path,
        visible_edges={n: len(p.visible) for n, p in projections.items()},
        hidden_edges={n: len(p.hidden) for n, p in projections.items()},
        hidden_lines=hidden_lines,
    )
