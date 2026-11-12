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

"""Tests for the pure build123d geometry: shapes, the pin cell, and export."""

import math

import build123d as bd
import pytest

import cad_geometry as geo

REL = 1e-6  # OpenCascade volumes of these exact primitives match to ~1e-12


# ---------------------------------------------------------------------------
# Simple shapes: volume against the formula
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("shape", "dims", "volume"),
    [
        ("box", {"length": 2, "width": 3, "height": 4}, 24.0),
        ("cylinder", {"radius": 1.5, "height": 2}, math.pi * 1.5**2 * 2),
        ("tube", {"outer_radius": 2, "inner_radius": 1, "height": 3}, math.pi * (4 - 1) * 3),
        ("sphere", {"radius": 2}, 4 / 3 * math.pi * 8),
        ("cone", {"bottom_radius": 2, "top_radius": 1, "height": 3}, math.pi * 3 / 3 * (4 + 2 + 1)),
        ("cone", {"bottom_radius": 2, "top_radius": 0, "height": 3}, math.pi * 4 * 3 / 3),
        ("torus", {"major_radius": 3, "minor_radius": 1}, 2 * math.pi**2 * 3 * 1),
        ("hex_prism", {"flat_to_flat": 2, "height": 5}, math.sqrt(3) / 2 * 2**2 * 5),
    ],
)
def test_shape_volume(shape, dims, volume):
    part = geo.make_shape(shape, dims)

    assert part.volume == pytest.approx(volume, rel=REL)
    assert part.label == shape


def test_shapes_are_centered_on_the_origin():
    for shape, dims in [
        ("box", {"length": 2, "width": 4, "height": 6}),
        ("hex_prism", {"flat_to_flat": 2, "height": 4}),
        ("cone", {"bottom_radius": 2, "top_radius": 1, "height": 4}),
    ]:
        center = geo.make_shape(shape, dims).bounding_box().center()
        assert (center.X, center.Y, center.Z) == pytest.approx((0, 0, 0), abs=1e-9)


def test_hex_prism_flats_are_parallel_to_x():
    box = geo.make_shape("hex_prism", {"flat_to_flat": 2, "height": 1}).bounding_box()
    assert box.size.Y == pytest.approx(2)
    assert box.size.X == pytest.approx(4 / math.sqrt(3))


@pytest.mark.parametrize(
    ("shape", "dims", "message"),
    [
        ("pyramid", {}, "Unknown shape"),
        ("box", {"length": 1, "width": 1}, "needs: height"),
        ("cylinder", {"radius": -1, "height": 1}, "greater than zero"),
        ("cylinder", {"radius": "wide", "height": 1}, "must be a number"),
        ("tube", {"outer_radius": 1, "inner_radius": 1, "height": 1}, "inner_radius"),
        ("torus", {"major_radius": 1, "minor_radius": 2}, "minor_radius"),
        ("cone", {"bottom_radius": 1, "top_radius": 1, "height": 1}, "cylinder"),
    ],
)
def test_shape_errors(shape, dims, message):
    with pytest.raises(geo.GeometryError, match=message):
        geo.make_shape(shape, dims)


def test_missing_dimensions():
    assert geo.missing_dimensions("tube", {"height": 2}) == ["outer_radius", "inner_radius"]
    assert geo.missing_dimensions("cone", {"bottom_radius": 1, "top_radius": 0, "height": 1}) == []


# ---------------------------------------------------------------------------
# PWR pin cell (OpenMC examples/pincell)
# ---------------------------------------------------------------------------


@pytest.fixture
def openmc_spec():
    spec, defaulted = geo.PinCellSpec.from_params({}, "cm")
    assert defaulted == list(geo.OPENMC_PINCELL_CM)
    return spec


def test_openmc_pin_cell_dimensions(openmc_spec):
    assert openmc_spec.fuel_radius == 0.39218
    assert openmc_spec.clad_inner_radius == 0.40005
    assert openmc_spec.clad_outer_radius == 0.45720
    assert openmc_spec.pitch == 1.25984
    assert openmc_spec.height == 2.0


def test_openmc_pin_cell_regions_and_volumes(openmc_spec):
    cell = geo.make_pin_cell(openmc_spec)

    assert [c.label for c in cell.children] == ["fuel", "gap", "clad", "water"]
    expected = geo.analytic_pin_volumes(openmc_spec)
    for child in cell.children:
        assert child.volume == pytest.approx(expected[child.label], rel=REL)
    # The regions fill the square cell exactly: no overlap, no void.
    assert sum(c.volume for c in cell.children) == pytest.approx(
        openmc_spec.pitch**2 * openmc_spec.height, rel=REL
    )
    box = cell.bounding_box()
    half = openmc_spec.pitch / 2
    assert (box.min.X, box.max.X, box.min.Z, box.max.Z) == pytest.approx((-half, half, -1, 1))


def test_openmc_pin_cell_step_round_trip(openmc_spec, tmp_path):
    """The STEP file keeps the part names, and its scale is right: the model is in
    cm, OpenCascade writes mm, so volumes read back in mm^3 are 1000x larger."""
    cell = geo.make_pin_cell(openmc_spec)
    files = geo.export_files(cell, tmp_path, "pin", "cm", stl=True, stl_shape=geo.cutaway(cell))

    back = bd.import_step(files.step)
    volumes_mm3 = {c.label: c.volume for c in back.children}
    expected = geo.analytic_pin_volumes(openmc_spec)
    assert set(volumes_mm3) == {"fuel", "gap", "clad", "water"}
    for name, cm3 in expected.items():
        assert volumes_mm3[name] == pytest.approx(cm3 * 1000, rel=1e-5)
    assert files.stl.stat().st_size > 1000


def test_pin_cell_without_gap_or_water():
    spec = geo.PinCellSpec(
        fuel_radius=0.4, clad_inner_radius=0.4, clad_outer_radius=0.46, pitch=1.26, height=1,
        include_moderator=False,
    )
    cell = geo.make_pin_cell(spec)

    assert [c.label for c in cell.children] == ["fuel", "clad"]
    assert set(geo.analytic_pin_volumes(spec)) == {"fuel", "clad"}


def test_pin_cell_defaults_follow_the_unit():
    spec, _ = geo.PinCellSpec.from_params({"height": 100}, "mm")
    assert spec.fuel_radius == pytest.approx(3.9218)
    assert spec.pitch == pytest.approx(12.5984)
    assert spec.height == 100


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"fuel_radius": 0.41}, "fuel_radius"),
        ({"clad_outer_radius": 0.39}, "clad_inner_radius"),
        ({"pitch": 0.9}, "half the pitch"),
        ({"height": 0}, "greater than zero"),
    ],
)
def test_pin_cell_errors(params, message):
    with pytest.raises(geo.GeometryError, match=message):
        geo.PinCellSpec.from_params(params, "cm")


def test_cutaway_removes_a_quarter(openmc_spec):
    cell = geo.make_pin_cell(openmc_spec)
    cut = geo.cutaway(cell)

    assert [c.label for c in cut.children] == ["fuel", "gap", "clad", "water"]
    assert cut.volume == pytest.approx(0.75 * cell.volume, rel=REL)


# ---------------------------------------------------------------------------
# Units, summary, export
# ---------------------------------------------------------------------------


def test_units():
    assert geo.check_unit(None) == "cm"
    assert geo.check_unit("MM") == "mm"
    with pytest.raises(geo.GeometryError, match="Unknown unit"):
        geo.check_unit("furlong")
    assert geo.convert(2.54, "cm", "in") == pytest.approx(1)


def test_summarize_assembly(openmc_spec):
    summary = geo.summarize(geo.make_pin_cell(openmc_spec))

    assert summary["solids"] == 4
    assert set(summary["parts"]) == {"fuel", "gap", "clad", "water"}
    assert summary["bounding_box"]["max"][2] == pytest.approx(1)


def test_export_step_in_mm_without_stl(tmp_path):
    part = geo.make_shape("box", {"length": 10, "width": 20, "height": 30})
    files = geo.export_files(part, tmp_path, "box", "mm", stl=False)

    assert files.stl is None
    assert files.step.read_text().startswith("ISO-10303-21;")
    assert bd.import_step(files.step).volume == pytest.approx(6000, rel=REL)


def test_safe_stem():
    assert geo.safe_stem("my pin/cell v2") == "my_pin_cell_v2"
    assert geo.safe_stem("", fallback="tube") == "tube"
