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

"""Offscreen PyVista renders of CAD files for the Prometheus CAD Agent.

``render_views`` draws one PNG with three labeled panels: front (looking along +y),
top (looking down -z), and isometric. Nothing here talks to the platform.

Sections: for an assembly, the outer parts hide the inner ones, so the front view
can drop the half of the model nearest the camera and the isometric view a
quarter. The cuts are made on the exact B-rep (build123d) before tessellation, so
the cut faces are clean. STL input has no B-rep and is never sectioned.

Headless: VTK picks X11, then EGL, then OSMesa at runtime. A container has no
display, so we ask for OSMesa directly (the image installs libosmesa6).
Rendering blocks and VTK keeps global state: call ``render_views`` from a worker
thread; a lock lets one render run at a time.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import build123d as bd
import numpy as np

import cad_geometry as geo

os.environ.setdefault("VTK_DEFAULT_OPENGL_WINDOW", "vtkOSOpenGLRenderWindow")

# Colors for parts without a known name (fuel, gap, clad, water have their own).
PALETTE = ["#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8172B3", "#937860", "#DA8BC3", "#8C8C8C"]
VIEW_TITLES = {"front": "Front", "top": "Top", "iso": "Isometric"}
_RENDER_LOCK = threading.Lock()


class RenderError(ValueError):
    """A user-facing problem with the file to render."""


@dataclass
class Part:
    label: str
    color: str
    shape: bd.Shape | None = None  # the B-rep (STEP); None for STL
    mesh: Any = None  # a pyvista.PolyData (STL), built lazily for STEP


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def detect_format(path: Path) -> str:
    """'step' or 'stl', from the suffix, else from the content."""
    suffix = path.suffix.lower()
    if suffix in {".step", ".stp"}:
        return "step"
    if suffix == ".stl":
        return "stl"
    head = path.read_bytes()[:512]
    if head.lstrip().startswith(b"ISO-10303-21"):
        return "step"
    if head.lstrip().lower().startswith(b"solid") or len(head) >= 84:
        return "stl"
    raise RenderError("That file is neither a STEP nor an STL file.")


def _color_for(label: str, index: int) -> str:
    if label in geo.PIN_REGIONS:
        return geo.PIN_REGIONS[label][1]
    return PALETTE[index % len(PALETTE)]


def load_parts(path: Path) -> list[Part]:
    """The named parts of a STEP assembly (or the one solid), or one STL mesh."""
    fmt = detect_format(path)
    if fmt == "stl":
        import pyvista as pv

        try:
            mesh = pv.read(str(path), force_ext=".stl")
        except Exception as exc:  # VTK raises a variety of reader errors
            raise RenderError(f"Could not read the STL file: {exc}") from None
        if mesh.n_points == 0:
            raise RenderError("The STL file has no triangles.")
        return [Part(label=path.stem, color=PALETTE[0], mesh=mesh)]

    try:
        shape = bd.import_step(path)
    except Exception as exc:  # OpenCascade raises plain exceptions on bad files
        raise RenderError(f"Could not read the STEP file: {exc}") from None
    children = [c for c in (shape.children or []) if c.solids()] or [shape]
    if not any(c.solids() for c in children):
        raise RenderError("The STEP file has no solids to render.")
    return [
        Part(label=(c.label or f"part {i + 1}"), color=_color_for(c.label or "", i), shape=c)
        for i, c in enumerate(children)
    ]


# ---------------------------------------------------------------------------
# Sections and meshes
# ---------------------------------------------------------------------------


def _bounds(parts: list[Part]) -> bd.BoundBox:
    shapes = [p.shape for p in parts if p.shape is not None]
    if not shapes:
        raise RenderError("No B-rep to section.")
    box = shapes[0].bounding_box()
    for shape in shapes[1:]:
        box = box.add(shape.bounding_box())
    return box


def section(parts: list[Part], view: str) -> list[Part]:
    """Parts with the region facing the ``view`` camera removed: the -y half for
    front, a +x/+y quarter for iso. Top and STL parts are returned unchanged."""
    if view == "top" or any(p.shape is None for p in parts):
        return parts
    box = _bounds(parts)
    size = max(box.size.X, box.size.Y, box.size.Z) * 2 + 1
    c = box.center()
    if view == "front":
        cutter = bd.Box(size, size, size, align=(bd.Align.CENTER, bd.Align.MAX, bd.Align.CENTER))
    else:
        cutter = bd.Box(size, size, size, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.CENTER))
    cutter = cutter.moved(bd.Location((c.X, c.Y, c.Z)))
    kept = []
    for part in parts:
        cut = part.shape - cutter
        if cut.solids():  # a part entirely inside the cut region disappears
            kept.append(Part(label=part.label, color=part.color, shape=cut))
    return kept


def to_mesh(part: Part, tolerance: float) -> Any:
    """A pyvista.PolyData of the part (tessellated from the B-rep when needed)."""
    import pyvista as pv

    if part.mesh is not None:
        return part.mesh
    vertices, triangles = part.shape.tessellate(tolerance, 0.2)
    if not triangles:
        raise RenderError(f"Part '{part.label}' could not be tessellated.")
    points = np.array([(v.X, v.Y, v.Z) for v in vertices], dtype=float)
    faces = np.hstack([np.full((len(triangles), 1), 3), np.asarray(triangles)]).ravel()
    return pv.PolyData(points, faces)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _legend(plotter: Any, parts: list[Part], panel_aspect: float) -> None:
    """Color swatches (2D quads) with black labels in the lower right of the active
    panel. VTK's own legend draws each label in its part color, which is unreadable
    for light colors on white, and its font has no square glyph for a swatch."""
    import pyvista as pv
    from vtkmodules.vtkRenderingCore import vtkActor2D, vtkCoordinate, vtkPolyDataMapper2D

    step = 0.075
    for i, part in enumerate(parts):
        y = 0.04 + step * (len(parts) - 1 - i)
        h = 0.05
        x, w = 0.80, h / panel_aspect  # square swatch: panel_aspect = panel width / height
        quad = pv.PolyData(
            np.array([[x, y, 0], [x + w, y, 0], [x + w, y + h, 0], [x, y + h, 0]], dtype=float),
            faces=[4, 0, 1, 2, 3],
        )
        coordinate = vtkCoordinate()
        coordinate.SetCoordinateSystemToNormalizedViewport()
        mapper = vtkPolyDataMapper2D()
        mapper.SetInputData(quad)
        mapper.SetTransformCoordinate(coordinate)
        actor = vtkActor2D()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(pv.Color(part.color).float_rgb)
        plotter.renderer.AddViewProp(actor)
        plotter.add_text(part.label, position=(x + w + 0.015, y), viewport=True, color="black", font_size=10)


@dataclass
class RenderResult:
    path: Path
    parts: list[str]
    sectioned: bool


def render_views(
    parts: list[Part],
    out_path: Path,
    sectioned: bool | None = None,
    title: str = "",
    width: int = 1500,
) -> RenderResult:
    """Write a PNG with the front, top, and isometric views side by side.

    ``sectioned=None`` sections assemblies (more than one part) and leaves single
    solids whole. Front and top use parallel projection, as in a drawing.
    """
    import pyvista as pv

    if not parts:
        raise RenderError("Nothing to render.")
    if sectioned is None:
        sectioned = len(parts) > 1
    sectioned = sectioned and all(p.shape is not None for p in parts)
    width = int(min(max(width, 600), 3000))
    height = int(width * 0.36) + (40 if title else 0)

    if parts[0].shape is not None:
        diagonal = _bounds(parts).diagonal
    else:
        diagonal = float(np.linalg.norm(np.ptp(np.asarray(parts[0].mesh.points), axis=0)))
    tolerance = max(diagonal, 1e-9) * 5e-4

    with _RENDER_LOCK:
        plotter = pv.Plotter(off_screen=True, shape=(1, 3), window_size=(width, height), border=False)
        try:
            plotter.set_background("white")
            for column, view in enumerate(("front", "top", "iso")):
                plotter.subplot(0, column)
                shown = section(parts, view) if sectioned else parts
                for part in shown:
                    mesh = to_mesh(part, tolerance)
                    plotter.add_mesh(mesh, color=part.color, smooth_shading=False)
                    edges = mesh.extract_feature_edges(
                        feature_angle=30, boundary_edges=True, non_manifold_edges=False, manifold_edges=False
                    )
                    if edges.n_points:
                        plotter.add_mesh(edges, color="#222222", line_width=1)
                label = VIEW_TITLES[view] + (
                    " (half section)" if sectioned and view == "front" else
                    " (cutaway)" if sectioned and view == "iso" else ""
                )
                plotter.add_text(label, font_size=11, position="upper_edge", color="black")
                {"front": plotter.view_xz, "top": plotter.view_xy, "iso": plotter.view_isometric}[view]()
                if view != "iso":
                    plotter.enable_parallel_projection()
                plotter.reset_camera()
                plotter.camera.zoom(0.9)
                if view == "top" and len(parts) > 1:
                    _legend(plotter, parts, panel_aspect=(width / 3) / height)
            if title:
                plotter.subplot(0, 0)
                plotter.add_text(title, font_size=9, position="lower_left", color="#444444")
            plotter.screenshot(str(out_path))
        finally:
            plotter.close()
    return RenderResult(path=out_path, parts=[p.label for p in parts], sectioned=sectioned)
