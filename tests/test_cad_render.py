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

"""Tests for the offscreen PyVista renderer.

These render for real: they need an OpenGL backend that works without a display
(OSMesa: `apt-get install libosmesa6`, as in the Dockerfile).
"""

import numpy as np
import pytest
from PIL import Image

import cad_geometry as geo
import cad_render as cr


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """A pin cell STEP, a tube STEP, and a small STL (to check it is refused), written once."""
    out = tmp_path_factory.mktemp("cad")
    spec, _ = geo.PinCellSpec.from_params({}, "cm")
    pin = geo.export_step(geo.make_pin_cell(spec), out, "pin", "cm")
    tube = geo.export_step(
        geo.make_shape("tube", {"outer_radius": 2, "inner_radius": 1.5, "height": 6}), out, "tube", "cm"
    )
    stl = out / "tube.stl"
    stl.write_text("solid part\n  facet normal 0 0 1\n    outer loop\n      vertex 0 0 0\n      vertex 1 0 0\n      vertex 0 1 0\n    endloop\n  endfacet\nendsolid part\n")
    return {"pin": pin, "tube": tube, "stl": stl, "dir": out}


def _red_fraction(panel: np.ndarray) -> float:
    """Share of pixels that look like the fuel's firebrick red (any shading)."""
    r, g, b = panel[..., 0].astype(int), panel[..., 1].astype(int), panel[..., 2].astype(int)
    return float(((r > 90) & (r > 2 * g) & (r > 2 * b)).mean())


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def test_require_step(files, tmp_path):
    cr.require_step(files["pin"])
    renamed = tmp_path / "model.bin"
    renamed.write_bytes(files["pin"].read_bytes())
    cr.require_step(renamed)  # recognized from the content
    with pytest.raises(cr.RenderError, match="looks like an STL mesh"):
        cr.require_step(files["stl"])
    stl_renamed = tmp_path / "mesh.dat"
    stl_renamed.write_bytes(files["stl"].read_bytes())
    with pytest.raises(cr.RenderError, match="looks like an STL mesh"):
        cr.require_step(stl_renamed)
    junk = tmp_path / "notes.txt"
    junk.write_text("hello")
    with pytest.raises(cr.RenderError, match="not a STEP file"):
        cr.require_step(junk)


def test_load_pin_cell_parts(files):
    parts = cr.load_parts(files["pin"])

    assert [p.label for p in parts] == ["fuel", "gap", "clad", "water"]
    assert [p.color for p in parts] == [geo.PIN_REGIONS[p.label][1] for p in parts]
    assert all(p.shape is not None for p in parts)


def test_load_single_solid(files):
    (tube,) = cr.load_parts(files["tube"])
    assert tube.label and tube.shape.solids()


def test_load_refuses_stl(files):
    with pytest.raises(cr.RenderError, match="STEP files only"):
        cr.load_parts(files["stl"])


def test_load_bad_step(tmp_path):
    bad = tmp_path / "bad.step"
    bad.write_text("ISO-10303-21;\nthis is not a model\n")
    with pytest.raises(cr.RenderError):
        cr.load_parts(bad)


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("view", "kept"), [("front", 0.5), ("iso", 0.75), ("top", 1.0)])
def test_section_removes_the_part_facing_the_camera(files, view, kept):
    parts = cr.load_parts(files["pin"])
    cut = cr.section(parts, view)

    assert [p.label for p in cut] == [p.label for p in parts]
    for before, after in zip(parts, cut):
        assert after.shape.volume == pytest.approx(kept * before.shape.volume, rel=1e-6)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def test_render_pin_cell_three_panels(files):
    out = files["dir"] / "pin_views.png"
    result = cr.render_views(cr.load_parts(files["pin"]), out, title="pin", width=1200)

    assert result.sectioned is True
    assert result.parts == ["fuel", "gap", "clad", "water"]
    image = np.asarray(Image.open(out).convert("RGB"))
    assert image.shape[1] == 1200
    # The fuel is visible in every panel: the sections expose it in the front and
    # isometric views, and the top view shows it inside the rings.
    for panel in np.array_split(image, 3, axis=1):
        assert _red_fraction(panel) > 0.01


def test_render_unsectioned_pin_cell_hides_the_fuel_from_the_front(files):
    out = files["dir"] / "pin_whole.png"
    result = cr.render_views(cr.load_parts(files["pin"]), out, sectioned=False, width=900)

    assert result.sectioned is False
    front = np.array_split(np.asarray(Image.open(out).convert("RGB")), 3, axis=1)[0]
    assert _red_fraction(front) < 0.001  # only the water box is seen from the front


def test_render_single_solid(files):
    out = files["dir"] / "tube.png"
    result = cr.render_views(cr.load_parts(files["tube"]), out, width=600)
    assert result.sectioned is False
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_render_width_is_clamped(files):
    out = files["dir"] / "small.png"
    cr.render_views(cr.load_parts(files["tube"]), out, width=10)
    assert Image.open(out).size[0] == 600
