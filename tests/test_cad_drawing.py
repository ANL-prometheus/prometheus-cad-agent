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

"""Tests for the 2D line drawings (hidden-line projection, SVG, CairoSVG).

They convert for real: CairoSVG needs the Cairo library
(`apt-get install libcairo2`, as in the Dockerfile).
"""

import re

import build123d as bd
import numpy as np
import pytest
from PIL import Image

import cad_drawing as cdw
import cad_geometry as geo
import cad_render as cr

# The pin cell after the STEP round trip is in mm (OpenCascade stores STEP in mm).
PITCH_MM = 12.5984
HEIGHT_MM = 20.0
FUEL_R_MM = 3.9218


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    out = tmp_path_factory.mktemp("drawing")
    spec, _ = geo.PinCellSpec.from_params({}, "cm")
    pin = geo.export_step(geo.make_pin_cell(spec), out, "pin", "cm")
    box = geo.export_step(geo.make_shape("box", {"length": 3, "width": 2, "height": 1}), out, "box", "cm")
    stl = out / "box.stl"
    stl.write_text("solid part\n  facet normal 0 0 1\n    outer loop\n      vertex 0 0 0\n      vertex 1 0 0\n      vertex 0 1 0\n    endloop\n  endfacet\nendsolid part\n")
    return {"pin": pin, "box": box, "stl": stl, "dir": out}


@pytest.fixture(scope="module")
def pin_shape(files):
    return cdw.load_shape(files["pin"])


def _size(edges):
    box = bd.Compound(children=list(edges)).bounding_box()
    return [box.size.X, box.size.Y]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def test_load_step_keeps_the_whole_assembly(pin_shape):
    assert len(pin_shape.solids()) == 4


def test_stl_is_refused(files):
    with pytest.raises(cr.RenderError, match="STEP files only"):
        cdw.load_shape(files["stl"])


def test_not_a_cad_file(tmp_path):
    junk = tmp_path / "notes.txt"
    junk.write_text("hello")
    with pytest.raises(cr.RenderError):
        cdw.load_shape(junk)


# ---------------------------------------------------------------------------
# Projection
# ---------------------------------------------------------------------------


def test_front_view_of_the_pin_cell(pin_shape):
    front = cdw.project(pin_shape, "front")

    # Seen from the front, only the water box outline is visible...
    assert _size(front.visible) == pytest.approx([PITCH_MM, HEIGHT_MM], rel=1e-6)
    # ...the pin inside it is hidden: the fuel's silhouette is a full-height dashed
    # line at x = +/- the fuel radius.
    offsets = [
        abs(e.center().X) for e in front.hidden
        if e.geom_type == bd.GeomType.LINE and e.length == pytest.approx(HEIGHT_MM, rel=1e-6)
    ]
    assert any(x == pytest.approx(FUEL_R_MM, abs=1e-6) for x in offsets)


def test_top_view_of_the_pin_cell(pin_shape):
    top = cdw.project(pin_shape, "top")

    assert _size(top.visible) == pytest.approx([PITCH_MM, PITCH_MM], rel=1e-6)
    # The rings are on the top faces: the fuel circle is visible, not hidden.
    radii = [e.radius for e in top.visible if e.geom_type == bd.GeomType.CIRCLE]
    assert any(r == pytest.approx(FUEL_R_MM, abs=1e-6) for r in radii)


def test_projection_is_flat(pin_shape):
    iso = cdw.project(pin_shape, "iso")
    box = bd.Compound(children=iso.visible + iso.hidden).bounding_box()
    assert box.size.Z == pytest.approx(0, abs=1e-9)
    assert iso.visible and iso.hidden


# ---------------------------------------------------------------------------
# SVG and PNG
# ---------------------------------------------------------------------------


def test_svg_sheet(files, pin_shape):
    projections = {name: cdw.project(pin_shape, name) for name in cdw.VIEWS}
    with_path, without_path = files["dir"] / "with.svg", files["dir"] / "without.svg"

    cdw.build_sheet(projections, hidden_lines=True, title="pin").write(str(with_path))
    cdw.build_sheet(projections, hidden_lines=False).write(str(without_path))

    with_hidden, without = with_path.read_text(), without_path.read_text()
    for layer in ("hidden", "visible", "text", "caption"):
        assert f'id="{layer}"' in with_hidden
    hidden_tag = re.search(r'<g [^>]*id="hidden"[^>]*>', with_hidden).group(0)
    assert "stroke-dasharray" in hidden_tag
    # Without hidden lines the layer is empty, and ExportSVG leaves it out.
    assert 'id="hidden"' not in without and 'id="visible"' in without


def test_draw_views_png(files, pin_shape):
    out = files["dir"] / "pin.png"
    result = cdw.draw_views(pin_shape, out, title="pin", width=1200)

    assert result.svg.exists() and result.hidden_lines is True
    assert result.visible_edges["front"] == 4
    image = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert image.shape[1] == 1200 and 0.3 < image.shape[0] / 1200 < 0.5  # height follows the content
    assert (image[0, 0] == 255).all()  # painted white, not transparent
    for panel in np.array_split(image, 3, axis=1):
        assert (panel.max(axis=2) < 60).mean() > 0.002  # dark visible lines in every view
    front = np.array_split(image, 3, axis=1)[0]
    grey = (np.abs(front - 122).max(axis=2) < 25).mean()
    assert grey > 0.0005  # the dashed hidden lines of the pin


def test_draw_views_without_hidden_lines(files, pin_shape):
    def ink(path):
        image = np.asarray(Image.open(path).convert("RGB"))
        return int((image.max(axis=2) < 250).sum())  # non-white pixels

    with_path, without_path = files["dir"] / "pin_hidden.png", files["dir"] / "pin_nohidden.png"
    cdw.draw_views(pin_shape, with_path, hidden_lines=True, width=900)
    result = cdw.draw_views(pin_shape, without_path, hidden_lines=False, width=900)

    assert result.hidden_lines is False
    # The dashes reach the PNG: about 40 % more ink with hidden lines for the pin
    # cell. (Colors are no test here: antialiased black lines are grey too.)
    assert ink(with_path) > 1.2 * ink(without_path)


def test_width_is_clamped(files):
    out = files["dir"] / "small.png"
    cdw.draw_views(cdw.load_shape(files["box"]), out, width=50)
    assert Image.open(out).size[0] == 600
