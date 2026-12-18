"""Shared build123d geometry builders. Every function takes a ``Design``.

This module has no physical inputs of its own: every dimension comes from the Design (``d``) or its
parameters (``d.p``), both annotated with their sources (parameters.py, design.py). The only
literals here are CAD settings, marked "model choice".
"""
import copy
from pathlib import Path

from build123d import *

from .design import Design, polar_xy

BASE_ALIGN = (Align.CENTER, Align.CENTER, Align.MIN)   # cylinders start at their base; model choice
MIN_FILLET = 0.05                                       # skip fillets below 0.5 mm; model choice


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------
def polar(r, angle_deg) -> Vector:
    return Vector(*polar_xy(r, angle_deg))


def mirrored(shape):
    """Shape + its mirror about the YZ plane (the kidney is symmetric about the Y axis)."""
    return (shape + mirror(shape, about=Plane.YZ)).clean()


def slot_profile(d: Design, r_in, r_out) -> Sketch:
    """Half kidney: inner/outer arcs (concentric with the vessel axis, [U2]), straight side on the
    Y axis, right end cap (semicircle of radius (r_out - r_in)/2 centred on the mid-line)."""
    r_cap = 0.5 * (r_out - r_in)
    cap_center = polar(0.5 * (r_in + r_out), d.a_right)
    with BuildSketch() as sk:
        with BuildLine():
            CenterArc((0, 0), r_out, start_angle=d.a_right, arc_size=d.theta)
            CenterArc((0, 0), r_in, start_angle=d.a_right, arc_size=d.theta)
            Line((0, r_in), (0, r_out))
            CenterArc(cap_center, r_cap, start_angle=d.a_right - 180.0, arc_size=180.0)
        make_face()
    return sk.sketch


def full_kidney(d: Design, r_in, r_out) -> Sketch:
    return mirrored(slot_profile(d, r_in, r_out))


def slot_face(d: Design, r_in, r_out, z) -> Face:
    return Pos(0, 0, z) * slot_profile(d, r_in, r_out).faces()[0]


def fillet_ring(solid, z, radius):
    """Fillet all non-straight edges in the plane Z = z."""
    edges = (solid.edges()
             .filter_by_position(Axis.Z, z, z)
             .filter_by(GeomType.LINE, reverse=True))
    return fillet(edges, radius=radius)


def kidney_prism(d: Design, radii, z0, height, bottom_fillet=0.0, top_fillet=0.0,
                 full=True):
    """Kidney prism of radii (r_in, r_out) from z0, optional ring fillets."""
    half = Pos(0, 0, z0) * extrude(slot_profile(d, *radii), amount=height)
    if bottom_fillet > MIN_FILLET:
        half = fillet_ring(half, z0, bottom_fillet)
    if top_fillet > MIN_FILLET:
        half = fillet_ring(half, z0 + height, top_fillet)
    return mirrored(half) if full else half


def stepped_slot(d: Design, big, small, z0, zt0, zt1, z_top,
                 bottom_fillet=0.0, top_fillet=0.0):
    """Half body: enlarged prism (z0->zt0) + ruled loft (zt0->zt1) + prism (zt1->z_top).  [A9]"""
    eps = d.p.eps
    lower = Pos(0, 0, z0) * extrude(slot_profile(d, *big), amount=zt0 - z0)
    if bottom_fillet > MIN_FILLET:
        lower = fillet_ring(lower, z0, bottom_fillet)
    transition = loft([slot_face(d, *big, zt0), slot_face(d, *small, zt1)], ruled=True)
    upper = Pos(0, 0, zt1 - eps) * extrude(slot_profile(d, *small),
                                           amount=z_top - zt1 + eps)
    if top_fillet > MIN_FILLET:
        upper = fillet_ring(upper, z_top, top_fillet)
    return (lower + transition + upper).clean()


# ---------------------------------------------------------------------------
# Shell and internals
# ---------------------------------------------------------------------------
def shell_outer_half(d: Design):
    p = d.p
    return stepped_slot(d, d.outer_big, d.outer_small, 0.0, d.z_trans0, d.z_trans1,
                        d.total_height, p.fillet_radius, p.cap_fillet_radius)


def shell_cavity_half(d: Design, z_top=None, top_fillet=None):
    p = d.p
    z_top = d.cav_top if z_top is None else z_top
    top_fillet = p.cap_fillet_radius if top_fillet is None else top_fillet
    return stepped_slot(d, d.cav_big, d.cav_small, p.floor_thickness, d.cav_zt0,
                        d.cav_zt1, z_top, p.fillet_radius, top_fillet)


def shell(d: Design):
    return mirrored(shell_outer_half(d) - shell_cavity_half(d))


def lower_plate(d: Design):
    return kidney_prism(d, d.lower_plate_r, d.lower_plate_z0, d.p.plate_thickness)


def upper_plate(d: Design):
    return kidney_prism(d, d.upper_plate_r, d.upper_plate_z0, d.p.plate_thickness)


def inlet_cutters(d: Design):
    """Radial cylinders through the shell wall (one TShape, located copies).  [A8, U8]"""
    cutter = Cylinder(d.inlet_r, d.inlet_cutter_len)
    out = []
    for (x, y, nx, ny) in d.inlet_frames:
        inst = copy.copy(cutter)
        inst.locate(Plane(origin=(x, y, d.inlet_z), z_dir=(nx, ny, 0.0)).location)
        out.append(inst)
    return out


def bowl_envelope(d: Design, top_extra=None):
    """Filled outer body of the bowl (extends top_extra into the lower plate).  [A10]"""
    p = d.p
    e = p.eps if top_extra is None else top_extra
    return kidney_prism(d, d.bowl_r_outer, d.bowl_z0, d.bowl_depth + e,
                        bottom_fillet=p.bowl_fillet_radius)


def bowl_pocket(d: Design, top_extra=None):
    """Inner volume of the bowl (top_extra above the lower plate underside).  [A10]"""
    p = d.p
    e = 2.0 * p.eps if top_extra is None else top_extra
    return kidney_prism(d, d.bowl_r_inner, d.bowl_z0 + p.bowl_thickness,
                        d.bowl_depth - p.bowl_thickness + e,
                        bottom_fillet=d.bowl_inner_fillet)


def bowl(d: Design):
    return (bowl_envelope(d) - bowl_pocket(d)).clean()


# ---------------------------------------------------------------------------
# Cylinders: downcomer, outlet, exits, tubes
# ---------------------------------------------------------------------------
def cylinder_at(x, y, z0, r, h):
    return Pos(x, y, z0) * Cylinder(r, h, align=BASE_ALIGN)


def annulus_at(x, y, z0, r_in, r_out, h):
    return Pos(x, y, z0) * (Cylinder(r_out, h, align=BASE_ALIGN)
                            - Cylinder(r_in, h, align=BASE_ALIGN))


def downcomer_od(d: Design, z0=None, z1=None):
    """Full downcomer envelope (pipe OD 40.6 cm, T II.3-5).  [A3]"""
    z0 = d.dc_z_bottom if z0 is None else z0
    z1 = d.dc_z_top if z1 is None else z1
    return cylinder_at(*d.dc_center, z0, d.dc_r_out, z1 - z0)


def downcomer_bore(d: Design):
    """Flow bore inside the liner, extended eps past both ends for clean booleans.  [A3]"""
    eps = d.p.eps
    return cylinder_at(*d.dc_center, d.dc_z_bottom - eps, d.dc_r_in, d.downcomer_height + 2 * eps)


def downcomer_wall(d: Design):
    """Everything between the flow bore and the pipe OD (liner + gas gap + pipe).  [A3]"""
    return annulus_at(*d.dc_center, d.dc_z_bottom, d.dc_r_in, d.dc_r_out,
                      d.downcomer_height)


def downcomer_gas_gap(d: Design):
    """Sealed insulating gas gap between liner and pipe: closed at the bottom by a ring of
    downcomer_seal_thickness, open at the model's top cut (it continues to the head in the plant).  [A3]"""
    eps = d.p.eps
    return annulus_at(*d.dc_center, d.dc_seal_z1, d.dc_liner_r_out, d.dc_pipe_r_in,
                      d.dc_z_top - d.dc_seal_z1 + eps)


def outlet_wall(d: Design):
    return annulus_at(*d.dc_center, d.out_z0, d.out_r_in, d.out_r_out, d.out_len)


def outlet_gap(d: Design):
    """Cutter opening the top plate between downcomer OD and outlet ID."""
    return annulus_at(*d.dc_center, d.open_z0, d.dc_r_out, d.out_r_in,
                      d.open_z1 - d.open_z0)


def outlet_annulus_fluid(d: Design):
    """Fluid in the outlet annulus, from inside the upper plenum to the outlet face."""
    return annulus_at(*d.dc_center, d.open_z0, d.dc_r_out, d.out_r_in,
                      d.out_z1 - d.open_z0)


def exit_pipe_walls(d: Design):
    """Exit nozzles (bore 36 cm, [A4]) under the end-cap centres ([U10])."""
    h = d.p.exit_protrusion + d.p.floor_thickness
    return [cylinder_at(x, y, d.exit_z_bottom, d.exit_r_out, h) for x, y in d.exit_centers]


def exit_pipe_bores(d: Design):
    h = d.p.exit_protrusion + d.p.floor_thickness + d.p.eps
    return [cylinder_at(x, y, d.exit_z_bottom, d.exit_r_in, h) for x, y in d.exit_centers]


def tube_cylinders(d: Design, radius, z0, z1):
    return [cylinder_at(x, y, z0, radius, z1 - z0) for x, y in d.tube_centers]


# ---------------------------------------------------------------------------
# Baffles
# ---------------------------------------------------------------------------
def baffle_sketch(d: Design, spec, *, tube_holes, flow_holes, embed, dc_hole_r):
    """Disc (band |d| < w) or doughnut (w < |d| < local cavity) with tube and flow holes. The downcomer
    hole is cut from every plate; for discs it leaves thin crescents because w ~ downcomer radius.
    [U5, U6, A5, A14]"""
    rm, w, hw = d.r_mid, spec.w, spec.hw_cav
    if spec.kind == "disc":
        base = full_kidney(d, rm - w, rm + w)
    else:
        base = full_kidney(d, rm - hw - embed, rm + hw + embed) - full_kidney(d, rm - w, rm + w)
    holes = [Pos(*d.dc_center) * Circle(dc_hole_r)]
    tubes, flows = d.baffle_hole_sets(spec.kind, w, hw)
    if tube_holes:
        holes += [Pos(x, y) * Circle(d.tube_hole_r) for x, y in tubes]
    if flow_holes:
        holes += [Pos(x, y) * Circle(d.flow_r) for x, y in flows]
    return base.cut(*holes)


def baffle_instances(d: Design, *, tube_holes, flow_holes, embed, dc_hole_r,
                     label="baffle"):
    """One master per unique design, located shallow copies along Z."""
    masters, insts = {}, []
    for spec in d.baffles:
        if spec.key not in masters:
            sk = baffle_sketch(d, spec, tube_holes=tube_holes, flow_holes=flow_holes,
                               embed=embed, dc_hole_r=dc_hole_r)
            m = extrude(sk, amount=d.p.baffle_thickness)
            m.label = f"{label}_master_{spec.kind}_{len(masters) + 1}"
            masters[spec.key] = m
        inst = copy.copy(masters[spec.key])
        inst.locate(Pos(0, 0, spec.z0))
        inst.label = f"{label}_{spec.index:02d}_{spec.kind}"
        insts.append(inst)
    return insts, masters


def solid_baffles(d: Design):
    """Baffles of the solid model."""
    p = d.p
    return baffle_instances(d, tube_holes=p.make_baffle_holes and d.drill_tube_holes,
                            flow_holes=p.make_baffle_holes, embed=d.baffle_embed,
                            dc_hole_r=d.dc_cut_r)


def fluid_baffle_tools(d: Design):
    """Baffles used as cutting tools for the primary fluid domain.
    Contact fit: no tube holes (tubes are subtracted too). Clearance fit: holes
    keep the tube/baffle gap as fluid. Doughnuts reach into the wall and the
    downcomer hole overlaps the downcomer wall for clean booleans."""
    p = d.p
    return baffle_instances(d, tube_holes=(p.tube_baffle_fit == "clearance"),
                            flow_holes=p.fluid_include_flow_holes,
                            embed=p.fluid_baffle_overlap, dc_hole_r=d.dc_r_in,
                            label="baffle_tool")


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
def export(shape, filename, d: Design) -> Path:
    """Write a STEP file labelled in the modelling unit (cm by default)."""
    path = Path(d.p.output_dir) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        unit = Unit[d.p.step_unit.upper()]
    except KeyError:
        raise ValueError(f"Unknown step_unit '{d.p.step_unit}' "
                         f"(use MM, CM, M, IN or FT).") from None
    export_step(shape, str(path), unit=unit)
    return path
