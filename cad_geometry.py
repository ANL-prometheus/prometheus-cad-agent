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

"""Pure build123d geometry for the Prometheus CAD Agent.

Nothing here talks to the platform (no artifacts, no event queue), so it is fast
to unit-test. ``agent.py`` wires these functions into the skills.

Units: every function takes plain numbers in the caller's unit. ``export_files``
tells OpenCascade which unit those numbers are in, and the STEP file is written
with the right scale (STEP files from OpenCascade are always stored in mm).
STL files carry no unit; their numbers are the model's numbers.

OpenCascade calls block and use the CPU: call these from a worker thread.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import build123d as bd

# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

UNITS: dict[str, bd.Unit] = {"mm": bd.Unit.MM, "cm": bd.Unit.CM, "m": bd.Unit.M, "in": bd.Unit.IN}
UNIT_IN_CM = {"mm": 0.1, "cm": 1.0, "m": 100.0, "in": 2.54}
DEFAULT_UNIT = "cm"


class GeometryError(ValueError):
    """A user-facing problem with the requested geometry (bad or missing values)."""


def check_unit(unit: str | None) -> str:
    unit = (unit or DEFAULT_UNIT).strip().lower()
    if unit not in UNITS:
        raise GeometryError(f"Unknown unit '{unit}'. Use one of: {', '.join(UNITS)}.")
    return unit


def convert(value: float, from_unit: str, to_unit: str) -> float:
    return value * UNIT_IN_CM[from_unit] / UNIT_IN_CM[to_unit]


# ---------------------------------------------------------------------------
# Simple shapes
# ---------------------------------------------------------------------------

# The dimensions each shape needs, in order, with a short description for forms.
SHAPE_DIMENSIONS: dict[str, dict[str, str]] = {
    "box": {"length": "Length along x", "width": "Width along y", "height": "Height along z"},
    "cylinder": {"radius": "Radius", "height": "Height along z"},
    "tube": {
        "outer_radius": "Outer radius",
        "inner_radius": "Inner radius (smaller than the outer radius)",
        "height": "Height along z",
    },
    "sphere": {"radius": "Radius"},
    "cone": {
        "bottom_radius": "Radius at the bottom",
        "top_radius": "Radius at the top (0 for a sharp tip)",
        "height": "Height along z",
    },
    "torus": {
        "major_radius": "Distance from the center to the middle of the tube",
        "minor_radius": "Radius of the tube (smaller than the major radius)",
    },
    "hex_prism": {"flat_to_flat": "Distance across the flats of the hexagon", "height": "Height along z"},
}
SHAPES = tuple(SHAPE_DIMENSIONS)
# Dimensions that may be zero; all others must be strictly positive.
_ZERO_ALLOWED = {"top_radius"}


def missing_dimensions(shape: str, dims: dict[str, Any]) -> list[str]:
    """The dimensions ``shape`` needs that ``dims`` does not give."""
    return [name for name in SHAPE_DIMENSIONS[shape] if dims.get(name) is None]


def _positive(name: str, value: Any, allow_zero: bool = False) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise GeometryError(f"{name} must be a number, not {value!r}.") from None
    if not math.isfinite(number) or number < 0 or (number == 0 and not allow_zero):
        rule = "zero or more" if allow_zero else "greater than zero"
        raise GeometryError(f"{name} must be {rule}; got {value}.")
    return number


def make_shape(shape: str, dims: dict[str, Any]) -> bd.Part:
    """Build one solid, centered on the origin, with its axis along z.

    Raises GeometryError for an unknown shape, a missing or bad dimension, or
    dimensions that cannot make a solid (e.g. a tube whose inner radius is too big).
    """
    if shape not in SHAPE_DIMENSIONS:
        raise GeometryError(f"Unknown shape '{shape}'. Use one of: {', '.join(SHAPES)}.")
    missing = missing_dimensions(shape, dims)
    if missing:
        raise GeometryError(f"A {shape} needs: {', '.join(missing)}.")
    d = {
        name: _positive(name, dims[name], allow_zero=name in _ZERO_ALLOWED)
        for name in SHAPE_DIMENSIONS[shape]
    }

    if shape == "box":
        part = bd.Box(d["length"], d["width"], d["height"])
    elif shape == "cylinder":
        part = bd.Cylinder(d["radius"], d["height"])
    elif shape == "tube":
        if d["inner_radius"] >= d["outer_radius"]:
            raise GeometryError("inner_radius must be smaller than outer_radius.")
        part = bd.Cylinder(d["outer_radius"], d["height"]) - bd.Cylinder(d["inner_radius"], d["height"])
    elif shape == "sphere":
        part = bd.Sphere(d["radius"])
    elif shape == "cone":
        if d["bottom_radius"] == d["top_radius"]:
            raise GeometryError("A cone needs two different radii; for equal radii ask for a cylinder.")
        part = bd.Cone(d["bottom_radius"], d["top_radius"], d["height"])
    elif shape == "torus":
        if d["minor_radius"] >= d["major_radius"]:
            raise GeometryError("minor_radius must be smaller than major_radius.")
        part = bd.Torus(d["major_radius"], d["minor_radius"])
    else:  # hex_prism: flats parallel to x, centered in z
        hexagon = bd.RegularPolygon(d["flat_to_flat"] / 2, 6, major_radius=False)
        part = bd.extrude(hexagon, amount=d["height"] / 2, both=True)
    part.label = shape
    return part


# ---------------------------------------------------------------------------
# PWR pin cell
# ---------------------------------------------------------------------------

# OpenMC's examples/pincell/build_xml.py (develop branch), in cm. That model is
# infinite in z with reflective sides; its source box spans z = -1..1 cm, which
# gives the default height here.
OPENMC_PINCELL_CM = {
    "fuel_radius": 0.39218,
    "clad_inner_radius": 0.40005,
    "clad_outer_radius": 0.45720,
    "pitch": 1.25984,
    "height": 2.0,
}

# Region name -> (OpenMC material name, display color).
PIN_REGIONS = {
    "fuel": ("UO2 fuel at 2.4% wt enrichment", "firebrick"),
    "gap": ("Helium for gap", "gold"),
    "clad": ("Zircaloy 4", "silver"),
    "water": ("Borated water", "dodgerblue"),
}


@dataclass(frozen=True)
class PinCellSpec:
    fuel_radius: float
    clad_inner_radius: float
    clad_outer_radius: float
    pitch: float
    height: float
    include_moderator: bool = True

    @classmethod
    def from_params(cls, params: dict[str, Any], unit: str) -> tuple[PinCellSpec, list[str]]:
        """A spec from user values, filling the rest with OpenMC's values converted
        to ``unit``. Also returns the names that took the default."""
        values: dict[str, float] = {}
        defaulted = []
        for name, default_cm in OPENMC_PINCELL_CM.items():
            if params.get(name) is None:
                values[name] = round(convert(default_cm, "cm", unit), 10)
                defaulted.append(name)
            else:
                values[name] = _positive(name, params[name])
        include = params.get("include_moderator")
        spec = cls(**values, include_moderator=True if include is None else _as_bool(include))
        spec.validate()
        return spec, defaulted

    def validate(self) -> None:
        if not self.fuel_radius <= self.clad_inner_radius:
            raise GeometryError("fuel_radius must not exceed clad_inner_radius.")
        if not self.clad_inner_radius < self.clad_outer_radius:
            raise GeometryError("clad_inner_radius must be smaller than clad_outer_radius.")
        if not self.clad_outer_radius < self.pitch / 2:
            raise GeometryError(
                f"clad_outer_radius ({self.clad_outer_radius}) must be smaller than half the "
                f"pitch ({self.pitch / 2}), or the pin does not fit in its cell."
            )

    def as_dict(self) -> dict[str, Any]:
        return {
            "fuel_radius": self.fuel_radius,
            "clad_inner_radius": self.clad_inner_radius,
            "clad_outer_radius": self.clad_outer_radius,
            "pitch": self.pitch,
            "height": self.height,
            "include_moderator": self.include_moderator,
        }


def make_pin_cell(spec: PinCellSpec) -> bd.Compound:
    """A PWR pin cell as an assembly of named solids, centered on the origin:
    fuel, gap (left out when the fuel touches the clad), clad, and water (the
    square cell of side ``pitch`` minus the pin; left out on request). Solids
    share faces exactly, so the assembly suits CAD-based transport (e.g. DAGMC)."""
    spec.validate()
    h = spec.height
    children = [bd.Cylinder(spec.fuel_radius, h)]
    names = ["fuel"]
    if spec.clad_inner_radius > spec.fuel_radius:
        children.append(bd.Cylinder(spec.clad_inner_radius, h) - bd.Cylinder(spec.fuel_radius, h))
        names.append("gap")
    children.append(bd.Cylinder(spec.clad_outer_radius, h) - bd.Cylinder(spec.clad_inner_radius, h))
    names.append("clad")
    if spec.include_moderator:
        children.append(bd.Box(spec.pitch, spec.pitch, h) - bd.Cylinder(spec.clad_outer_radius, h))
        names.append("water")
    for solid, name in zip(children, names):
        solid.label = name
        solid.color = bd.Color(PIN_REGIONS[name][1])
    return bd.Compound(label="pwr_pin_cell", children=children)


def analytic_pin_volumes(spec: PinCellSpec) -> dict[str, float]:
    """The exact region volumes, to check the CAD volumes against."""
    area = {
        "fuel": math.pi * spec.fuel_radius**2,
        "gap": math.pi * (spec.clad_inner_radius**2 - spec.fuel_radius**2),
        "clad": math.pi * (spec.clad_outer_radius**2 - spec.clad_inner_radius**2),
        "water": spec.pitch**2 - math.pi * spec.clad_outer_radius**2,
    }
    if spec.clad_inner_radius == spec.fuel_radius:
        del area["gap"]
    if not spec.include_moderator:
        del area["water"]
    return {name: a * spec.height for name, a in area.items()}


def cutaway(shape: bd.Shape) -> bd.Shape:
    """The shape with its +x/+y quarter removed, so nested regions show in a preview."""
    box = shape.bounding_box()
    size = max(box.size.X, box.size.Y, box.size.Z) * 2 + 1
    quarter = bd.Box(size, size, size, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.CENTER))
    quarter = quarter.moved(bd.Location((0, 0, box.center().Z)))
    if isinstance(shape, bd.Compound) and shape.children:
        kept = []
        for child in shape.children:
            cut = child - quarter
            cut.label = child.label
            kept.append(cut)
        return bd.Compound(label=shape.label, children=kept)
    return shape - quarter


# ---------------------------------------------------------------------------
# Summaries and export
# ---------------------------------------------------------------------------


def _round(value: float, digits: int = 6) -> float:
    return float(f"{value:.{digits}g}")


def summarize(shape: bd.Shape) -> dict[str, Any]:
    """Volume, bounding box, and per-part volumes, in the model's unit."""
    box = shape.bounding_box()
    summary: dict[str, Any] = {
        "volume": _round(shape.volume),
        "bounding_box": {
            "min": [_round(box.min.X), _round(box.min.Y), _round(box.min.Z)],
            "max": [_round(box.max.X), _round(box.max.Y), _round(box.max.Z)],
        },
        "solids": len(shape.solids()),
    }
    if isinstance(shape, bd.Compound) and shape.children:
        summary["parts"] = {child.label: _round(child.volume) for child in shape.children}
    return summary


def safe_stem(text: str, fallback: str = "shape") -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", (text or "").strip()).strip("_")
    return stem[:60] or fallback


@dataclass
class ExportedFiles:
    step: Path
    stl: Path | None


def export_files(
    shape: bd.Shape,
    out_dir: Path,
    stem: str,
    unit: str,
    stl: bool = True,
    stl_shape: bd.Shape | None = None,
) -> ExportedFiles:
    """Write ``<stem>.step`` (exact B-rep, with part names) and, optionally,
    ``<stem>.stl`` (a tessellated preview of ``stl_shape`` or ``shape``)."""
    step_path = out_dir / f"{stem}.step"
    if not bd.export_step(shape, step_path, unit=UNITS[unit]):
        raise RuntimeError("OpenCascade could not write the STEP file.")
    stl_path = None
    if stl:
        preview = stl_shape if stl_shape is not None else shape
        box = preview.bounding_box()
        # Chord tolerance relative to the part size: smooth but small files.
        tolerance = max(box.diagonal, 1e-9) * 5e-4
        stl_path = out_dir / f"{stem}.stl"
        if not bd.export_stl(preview, stl_path, tolerance=tolerance, angular_tolerance=0.2):
            raise RuntimeError("OpenCascade could not write the STL file.")
    return ExportedFiles(step=step_path, stl=stl_path)


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"true", "yes", "1", "on"}
    return bool(value)
