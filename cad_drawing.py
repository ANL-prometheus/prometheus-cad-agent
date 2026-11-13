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
top, isometric), as an SVG converted to PNG with CairoSVG. Nothing here talks to
the platform.

How: OpenCascade's hidden-line removal (build123d ``project_to_viewport``) gives
the visible and hidden edges of the whole model for each view, already flattened
to 2D. They are drawn as polylines on one common scale for all three views, as
on an engineering drawing: visible edges solid, hidden edges dashed. The whole
assembly is projected at once, so a part behind another one is drawn hidden.

The sheet is written by hand rather than with build123d's ExportSVG: that writes
one view per file, and fitting three files into panels would give each view its
own scale and line weight.

Projection blocks: call ``draw_views`` from a worker thread. CairoSVG needs the
system Cairo library (the image installs libcairo2).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import build123d as bd
import numpy as np

import cad_render

# View name -> (camera direction from the model center, up vector). Parallel
# projection for all three: the isometric view is an isometric axonometry.
VIEWS = {
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "iso": ((1.0, 1.0, 1.0), (0.0, 0.0, 1.0)),
}
VIEW_TITLES = {"front": "Front", "top": "Top", "iso": "Isometric"}
_CURVE_POINTS = 64  # points per curved edge (lines need only their ends)


class DrawingError(ValueError):
    """A user-facing problem with the file to draw."""


@dataclass
class Projection:
    visible: list[np.ndarray]  # one (n, 2) polyline per edge
    hidden: list[np.ndarray]

    def points(self) -> np.ndarray:
        return np.vstack(self.visible + self.hidden)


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


def _polylines(edges) -> list[np.ndarray]:
    lines = []
    for edge in edges:
        n = 2 if edge.geom_type == bd.GeomType.LINE else _CURVE_POINTS
        points = edge.positions(np.linspace(0.0, 1.0, n))
        lines.append(np.array([(p.X, p.Y) for p in points], dtype=float))
    return lines


def project(shape: bd.Shape, view: str) -> Projection:
    """Visible and hidden edges of ``shape`` seen from ``view``, in 2D."""
    direction, up = VIEWS[view]
    box = shape.bounding_box()
    center = box.center()
    distance = max(box.diagonal, 1e-9) * 4
    d = np.asarray(direction) / np.linalg.norm(direction)
    origin = (center.X + d[0] * distance, center.Y + d[1] * distance, center.Z + d[2] * distance)
    visible, hidden = shape.project_to_viewport(origin, up, look_at=(center.X, center.Y, center.Z))
    if not visible and not hidden:
        raise DrawingError(f"Nothing to draw in the {VIEW_TITLES[view].lower()} view.")
    return Projection(visible=_polylines(visible), hidden=_polylines(hidden))


def build_svg(
    projections: dict[str, Projection],
    width: int,
    hidden_lines: bool = True,
    title: str = "",
) -> str:
    """The SVG sheet: three panels on one common scale, labeled, with a caption."""
    height = int(width * 0.38)
    panel_w = width / len(projections)
    label_h = width * 0.04  # room for the view label at the top of each panel
    margin = width * 0.025
    usable_w = panel_w - 2 * margin
    usable_h = height - label_h - 2 * margin - (width * 0.02)  # and for the caption

    used = {
        name: (p.points() if hidden_lines else np.vstack(p.visible or p.hidden))
        for name, p in projections.items()
    }
    extents = [pts.max(axis=0) - pts.min(axis=0) for pts in used.values()]
    scale = min(
        min(usable_w / max(e[0], 1e-12), usable_h / max(e[1], 1e-12)) for e in extents
    )

    stroke = width / 750
    font = width / 70
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
    ]
    for i, (name, proj) in enumerate(projections.items()):
        pts = used[name]
        mid = (pts.max(axis=0) + pts.min(axis=0)) / 2
        cx = panel_w * (i + 0.5)
        cy = label_h + margin + usable_h / 2

        def path(line: np.ndarray) -> str:
            xy = np.column_stack([cx + (line[:, 0] - mid[0]) * scale, cy - (line[:, 1] - mid[1]) * scale])
            return " ".join(f"{x:.2f},{y:.2f}" for x, y in xy)

        out.append(f'<g id="{name}">')
        if hidden_lines:
            dash = f"{stroke * 4:.2f} {stroke * 2.5:.2f}"
            for line in proj.hidden:
                out.append(
                    f'<polyline points="{path(line)}" fill="none" stroke="#7a7a7a" '
                    f'stroke-width="{stroke * 0.6:.2f}" stroke-dasharray="{dash}" '
                    'stroke-linecap="round" stroke-linejoin="round"/>'
                )
        for line in proj.visible:
            out.append(
                f'<polyline points="{path(line)}" fill="none" stroke="#111111" '
                f'stroke-width="{stroke:.2f}" stroke-linecap="round" stroke-linejoin="round"/>'
            )
        out.append(
            f'<text x="{cx:.1f}" y="{label_h * 0.75:.1f}" font-family="DejaVu Sans, sans-serif" '
            f'font-size="{font:.1f}" text-anchor="middle" fill="#111111">{VIEW_TITLES[name]}</text>'
        )
        out.append("</g>")
    caption = "All views at the same scale." + (" Hidden edges dashed." if hidden_lines else "")
    if title:
        caption = f"{title}. {caption}"
    out.append(
        f'<text x="{margin * 0.4:.1f}" y="{height - margin * 0.4:.1f}" '
        f'font-family="DejaVu Sans, sans-serif" font-size="{font * 0.7:.1f}" '
        f'fill="#444444">{escape(caption)}</text>'
    )
    out.append("</svg>")
    return "\n".join(out)


def draw_views(
    shape: bd.Shape,
    out_png: Path,
    hidden_lines: bool = True,
    title: str = "",
    width: int = 1500,
) -> DrawingResult:
    """Project the three views, write ``<stem>.svg`` next to ``out_png``, and
    convert it to ``out_png`` with CairoSVG."""
    import cairosvg

    width = int(min(max(width, 600), 3000))
    projections = {name: project(shape, name) for name in VIEWS}
    svg = build_svg(projections, width, hidden_lines=hidden_lines, title=title)
    svg_path = out_png.with_suffix(".svg")
    svg_path.write_text(svg, encoding="utf-8")
    cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(out_png))
    return DrawingResult(
        png=out_png,
        svg=svg_path,
        visible_edges={n: len(p.visible) for n, p in projections.items()},
        hidden_edges={n: len(p.hidden) for n, p in projections.items()},
        hidden_lines=hidden_lines,
    )
