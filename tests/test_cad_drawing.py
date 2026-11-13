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
    pin = geo.export_files(geo.make_pin_cell(spec), out, "pin", "cm", stl=False)
    box = geo.export_files(geo.make_shape("box", {"length": 3, "width": 2, "height": 1}), out, "box", "cm")
    return {"pin": pin.step, "box": box.step, "box_stl": box.stl, "dir": out}


@pytest.fixture(scope="module")
def pin_shape(files):
    return cdw.load_shape(files["pin"])


def _extent(lines):
    points = np.vstack(lines)
    return points.max(axis=0) - points.min(axis=0)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def test_load_step_keeps_the_whole_assembly(pin_shape):
    assert len(pin_shape.solids()) == 4


def test_stl_is_refused(files):
    with pytest.raises(cdw.DrawingError, match="need a STEP file"):
        cdw.load_shape(files["box_stl"])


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
    assert _extent(front.visible) == pytest.approx([PITCH_MM, HEIGHT_MM], rel=1e-6)
    # ...the pin inside it is hidden: the fuel's silhouette is a full-height dashed
    # line at x = +/- the fuel radius.
    offsets = [abs(float(line[:, 0].mean())) for line in front.hidden if np.ptp(line[:, 1]) > HEIGHT_MM * 0.99]
    assert any(x == pytest.approx(FUEL_R_MM, abs=1e-6) for x in offsets)


def test_top_view_of_the_pin_cell(pin_shape):
    top = cdw.project(pin_shape, "top")

    assert _extent(top.visible) == pytest.approx([PITCH_MM, PITCH_MM], rel=1e-6)
    # The rings are on the top faces: the fuel circle is visible, not hidden.
    # Mean distance from the center (the model is centered on the origin).
    radii = [float(np.hypot(line[:, 0], line[:, 1]).mean()) for line in top.visible]
    assert any(r == pytest.approx(FUEL_R_MM, abs=1e-6) for r in radii)


def test_projection_is_flat(pin_shape):
    iso = cdw.project(pin_shape, "iso")
    assert all(line.shape[1] == 2 for line in iso.visible + iso.hidden)
    assert iso.visible and iso.hidden


# ---------------------------------------------------------------------------
# SVG and PNG
# ---------------------------------------------------------------------------


def test_svg_sheet(pin_shape):
    projections = {name: cdw.project(pin_shape, name) for name in cdw.VIEWS}

    with_hidden = cdw.build_svg(projections, 1500, hidden_lines=True, title="A & B")
    without = cdw.build_svg(projections, 1500, hidden_lines=False)

    for name in ("front", "top", "iso"):
        assert f'<g id="{name}">' in with_hidden
    assert ">Front<" in with_hidden and ">Isometric<" in with_hidden
    assert "stroke-dasharray" in with_hidden and "stroke-dasharray" not in without
    assert "A &amp; B." in with_hidden  # the title is escaped


def test_draw_views_png(files, pin_shape):
    out = files["dir"] / "pin.png"
    result = cdw.draw_views(pin_shape, out, title="pin", width=1200)

    assert result.svg.exists() and result.hidden_lines is True
    assert result.visible_edges["front"] == 4
    image = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert image.shape[1] == 1200 and image.shape[0] == int(1200 * 0.38)
    for panel in np.array_split(image, 3, axis=1):
        assert (panel.max(axis=2) < 60).mean() > 0.002  # dark visible lines in every view
    front = np.array_split(image, 3, axis=1)[0]
    grey = (np.abs(front - 122).max(axis=2) < 25).mean()
    assert grey > 0.0005  # the dashed hidden lines of the pin


def test_draw_views_without_hidden_lines(files, pin_shape):
    out = files["dir"] / "pin_nohidden.png"
    cdw.draw_views(pin_shape, out, hidden_lines=False, width=900)

    front = np.array_split(np.asarray(Image.open(out).convert("RGB")).astype(int), 3, axis=1)[0]
    # Without hidden lines the front view is just the water box: no grey dashes inside.
    inner = front[int(front.shape[0] * 0.3) : int(front.shape[0] * 0.7), int(front.shape[1] * 0.4) : int(front.shape[1] * 0.6)]
    assert (inner.max(axis=2) < 200).mean() == 0


def test_width_is_clamped(files):
    out = files["dir"] / "small.png"
    cdw.draw_views(cdw.load_shape(files["box"]), out, width=50)
    assert Image.open(out).size[0] == 600
