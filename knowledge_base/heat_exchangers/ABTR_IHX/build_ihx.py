"""Build the ABTR IHX CAD models from parameters.py.

    python build_ihx.py                  # all three models (same as: python build_ihx.py all)
    python build_ihx.py solid primary    # only some of them: solid, secondary, primary

The script first derives every dimension from parameters.py and checks it, so a bad value stops
the run within seconds, before any CAD is built. It then prints the design report (the numbers to
check against ANL-ABR-1) and writes the requested models to output/:

  solid      ihx_solid.step            shell with the enlarged lower section, tubesheets, inlet
                                       windows, lower header (bowl), double-walled downcomer,
                                       outlet riser and exit nozzle stubs, tubes and baffles
  secondary  ihx_secondary_fluid.step  tube-side sodium: downcomer bore -> lower header -> tube
                                       bores -> upper plenum -> riser annulus
  primary    ihx_primary_fluid.step    shell-side sodium: inlet windows -> around the tubes and
                                       baffles -> return gap -> under the bowl -> exit nozzles

Inputs are written p.<name> (from parameters.py); every other name is derived in this file.
Units: the model is built in cm and written to STEP in mm (see write_step).
Coordinates: origin on the reactor vessel axis at the shell floor underside, Z up; the kidney is
centred on +Y and symmetric about the YZ plane.
"""

import argparse
import copy
import math
import time
from dataclasses import dataclass
from pathlib import Path

import parameters as p
from build123d import (
    Align,
    Axis,
    BuildLine,
    BuildSketch,
    CenterArc,
    Circle,
    Compound,
    Cylinder,
    GeomType,
    Line,
    Plane,
    Pos,
    Unit,
    Vector,
    export_step,
    extrude,
    fillet,
    loft,
    make_face,
    mirror,
)

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
FILES = {"solid": "ihx_solid.step", "secondary": "ihx_secondary_fluid.step",
         "primary": "ihx_primary_fluid.step"}

# =================================================================================================
# Tube lattice and planform solve
# =================================================================================================
SQRT3 = math.sqrt(3.0)


def polar_xy(r, angle_deg):
    a = math.radians(angle_deg)
    return (r * math.cos(a), r * math.sin(a))


def cap_centres(theta):
    """End-cap centres on the mid-line radius at 90 -/+ theta deg (right, left)."""
    return polar_xy(p.kidney_r_mid, 90.0 - theta), polar_xy(p.kidney_r_mid, 90.0 + theta)


def centerline_dist(x, y, theta, cap_a, cap_b):
    """Distance from (x, y) to the kidney centre line (the arc r_mid between the cap centres).
    A kidney of half-width w is exactly the set of points with distance <= w."""
    ang = math.degrees(math.atan2(y, x))
    if 90.0 - theta <= ang <= 90.0 + theta:
        return abs(math.hypot(x, y) - p.kidney_r_mid)
    return min(math.hypot(x - cap_a[0], y - cap_a[1]), math.hypot(x - cap_b[0], y - cap_b[1]))


def lattice_points(theta, half_w, lig_wall, x0, y0, rot_deg=0.0):
    """Centres of the triangular lattice (anchored on the downcomer axis, offset by (x0, y0),
    rotated by rot_deg) that keep the wall and downcomer clearances."""
    r_mid = p.kidney_r_mid
    cap_a, cap_b = cap_centres(theta)
    tube_ro = 0.5 * p.tube_od
    row_pitch = p.tube_pitch * SQRT3 / 2.0              # row spacing of a triangular lattice
    max_d = half_w - tube_ro - lig_wall                 # max tube-centre distance from the centre line
    min_dc = 0.5 * p.downcomer_od + tube_ro + p.lig_dc  # min tube-centre distance from the downcomer axis
    dcx, dcy = 0.0, r_mid                               # downcomer on the mid-line at the kidney centre
    c, s = math.cos(math.radians(rot_deg)), math.sin(math.radians(rot_deg))
    # scan extents, with 3 spare rows / columns; model choice
    n_i = int(((r_mid + half_w) * math.sin(math.radians(theta)) + half_w) / p.tube_pitch) + 3
    n_j = int(2 * half_w / row_pitch) + 3
    pts = []
    for j in range(-n_j, n_j + 1):
        for i in range(-n_i, n_i + 1):
            lx = x0 + (i + 0.5 * (j % 2)) * p.tube_pitch
            ly = y0 + j * row_pitch
            x = dcx + c * lx - s * ly
            y = dcy + s * lx + c * ly
            if (centerline_dist(x, y, theta, cap_a, cap_b) <= max_d
                    and math.hypot(x - dcx, y - dcy) >= min_dc):
                pts.append((x, y))
    return pts


def lattice_offsets():
    """(rotations, x offsets, y offsets) tried by the lattice search. A mirror-symmetric bundle
    allows x offsets 0 and pitch/2 only, and no rotation; otherwise +/-30 deg is scanned."""
    row_pitch = p.tube_pitch * SQRT3 / 2.0
    y_offsets = [row_pitch * k / p.n_scan for k in range(p.n_scan)]
    if p.symmetric_bundle:
        return [0.0], [0.0, p.tube_pitch / 2.0], y_offsets
    x_offsets = [p.tube_pitch * k / p.n_scan for k in range(p.n_scan)]
    return [float(a) for a in range(-30, 30)], x_offsets, y_offsets


def count_tubes(theta, half_w, lig_wall):
    """Most tubes the symmetric lattice fits for this planform and wall clearance."""
    _, x_offsets, y_offsets = lattice_offsets()
    return max(len(lattice_points(theta, half_w, lig_wall, x0, y0))
               for x0 in x_offsets for y0 in y_offsets)


def plateau(count, lo, hi, target, tol):
    """Middle of the interval of the (increasing) parameter in [lo, hi] that gives exactly
    `target` tubes. Returns (value, count, interval or None if no value gives exactly target)."""
    n_lo, n_hi = count(lo), count(hi)
    if not n_lo < target <= n_hi:
        raise ValueError(f"Target {target} not bracketed: {n_lo} tubes at {lo}, {n_hi} at {hi}. "
                         f"Widen the search interval.")

    def first_reaching(n_target, a, b):
        while b - a > tol:
            m = 0.5 * (a + b)
            if count(m) >= n_target:
                b = m
            else:
                a = m
        return b

    a = first_reaching(target, lo, hi)
    n_a = count(a)
    if n_a == target:
        b = first_reaching(target + 1, a, hi)
        return 0.5 * (a + b), n_a, (a, b)
    return a, n_a, None


def solve_planform():
    """(theta, half-width, wall clearance, message) holding exactly p.target_n_tubes tubes; see
    target_n_tubes and solve_for in parameters.py. Tolerances (1e-4 cm, 1e-3 deg) and the rounding
    of the result are model choices."""
    n = p.target_n_tubes
    if n is None or p.solve_for is None:
        return (float(p.theta), float(p.half_width), float(p.lig_wall),
                f"planform fixed: theta = {p.theta} deg, half-width = {p.half_width} cm, "
                f"lig_wall = {p.lig_wall} cm")
    if not p.symmetric_bundle:
        raise ValueError("The planform solve assumes symmetric_bundle = True.")
    if p.solve_for == "lig_wall":
        lo, hi = p.lig_wall_search
        # the tube count falls as the clearance grows, so bisect on x = -clearance
        val, got, plat = plateau(lambda x: count_tubes(p.theta, p.half_width, -x), -hi, -lo, n, 1e-4)
        lw = round(-val, 4)
        if plat:
            msg = (f"wall clearance solved: {lw} cm -> {count_tubes(p.theta, p.half_width, lw)} "
                   f"tubes in the drawn kidney (half-width {p.half_width} cm, theta {p.theta} deg; "
                   f"valid {-plat[1]:.4f}-{-plat[0]:.4f} cm)")
        else:
            msg = f"WARNING: exactly {n} tubes is not reachable (count jumps to {got}); lig_wall = {lw} cm."
        return float(p.theta), float(p.half_width), lw, msg
    if p.solve_for == "half_width":
        val, got, plat = plateau(lambda hw: count_tubes(p.theta, hw, p.lig_wall),
                                 *p.half_width_search, n, 1e-4)
        hw = round(val, 4)
        if plat:
            msg = f"half-width solved: {hw} cm -> {count_tubes(p.theta, hw, p.lig_wall)} tubes"
        else:
            msg = f"WARNING: exactly {n} tubes is not reachable (count jumps to {got}); half-width = {hw} cm."
        return float(p.theta), hw, float(p.lig_wall), msg
    if p.solve_for == "theta":
        val, got, plat = plateau(lambda th: count_tubes(th, p.half_width, p.lig_wall),
                                 *p.theta_search, n, 1e-3)
        th = round(val, 3)
        if plat:
            msg = f"theta solved: {th} deg -> {count_tubes(th, p.half_width, p.lig_wall)} tubes"
        else:
            msg = f"WARNING: exactly {n} tubes is not reachable (count jumps to {got}); theta = {th} deg."
        return th, float(p.half_width), float(p.lig_wall), msg
    raise ValueError(f"Unknown solve_for = {p.solve_for!r}.")


# =================================================================================================
# Derived dimensions. Each follows from parameters.py as its comment says. A failed check raises
# ValueError, so nothing is built from bad inputs; a doubtful one prints a WARNING.
# =================================================================================================

# ---- Kidney planform ----------------------------------------------------------------------------
theta, half_w, lig_wall, planform_msg = solve_planform()
r_mid = p.kidney_r_mid
r1 = r_mid - half_w                       # cavity inner arc radius
r2 = r_mid + half_w                       # cavity outer arc radius
a_right = 90.0 - theta                    # polar angle of the right end-cap centre
cap_a, cap_b = cap_centres(theta)         # right and left end-cap centres
base_offset = p.return_gap + p.bowl_thickness   # enlarged cavity offset per side: the return gap
                                                # plus the bowl skirt (the lower TS edge is flush
                                                # with the skirt's outer face)
# Arc radii (inner, outer) of the shell surfaces. "big" = enlarged lower section, "small" = upper
# section; "outer" = outside of the wall, "cav" = the cavity inside it.
outer_big = (r1 - base_offset - p.wall_thickness, r2 + base_offset + p.wall_thickness)
outer_small = (r1 - p.wall_thickness, r2 + p.wall_thickness)
cav_big = (r1 - base_offset, r2 + base_offset)
cav_small = (r1, r2)
r_outer_max = outer_big[1]                # outermost radius of the shell (the enlarged base)


def kidney_area(r_in, r_out):
    """Area of the kidney with arc radii r_in and r_out."""
    r_cap = 0.5 * (r_out - r_in)
    return math.radians(theta) * (r_out ** 2 - r_in ** 2) + math.pi * r_cap ** 2


def kidney_perimeter(hw):
    """Perimeter of the kidney of half-width hw."""
    return 4.0 * math.radians(theta) * r_mid + 2.0 * math.pi * hw


def kidney_perimeter_point(s, hw):
    """Point (x, y) and outward unit normal (nx, ny) at arc length s along the kidney of
    half-width hw, starting at (0, r_mid + hw) and going clockwise."""
    t = math.radians(theta)
    r_o, r_i = r_mid + hw, r_mid - hw
    lengths = [t * r_o, math.pi * hw, 2.0 * t * r_i, math.pi * hw, t * r_o]
    s = s % sum(lengths)
    if s <= lengths[0]:
        a = math.pi / 2.0 - s / r_o
        return r_o * math.cos(a), r_o * math.sin(a), math.cos(a), math.sin(a)
    s -= lengths[0]
    if s <= lengths[1]:
        q = math.radians(90.0 - theta) - s / hw
        return cap_a[0] + hw * math.cos(q), cap_a[1] + hw * math.sin(q), math.cos(q), math.sin(q)
    s -= lengths[1]
    if s <= lengths[2]:
        a = math.radians(90.0 - theta) + s / r_i
        return r_i * math.cos(a), r_i * math.sin(a), -math.cos(a), -math.sin(a)
    s -= lengths[2]
    if s <= lengths[3]:
        q = math.radians(270.0 + theta) - s / hw
        return cap_b[0] + hw * math.cos(q), cap_b[1] + hw * math.sin(q), math.cos(q), math.sin(q)
    s -= lengths[3]
    a = math.radians(90.0 + theta) - s / r_o
    return r_o * math.cos(a), r_o * math.sin(a), math.cos(a), math.sin(a)


def dist_to_centerline(x, y):
    return centerline_dist(x, y, theta, cap_a, cap_b)


# ---- Vertical stack: floor, lower plenum, lower TS, active length, upper TS, upper plenum, cap ----
# The plenums take whatever shell_height leaves; plenum_split divides it.
non_active = (p.shell_height - p.floor_thickness - p.cap_thickness - 2.0 * p.plate_thickness
              - p.active_tube_length)
if non_active <= 0.0:
    raise ValueError("shell_height too small for floor + cap + tubesheets + active length.")
lower_plenum = p.plenum_split * non_active        # floor top -> lower TS underside
upper_plenum = non_active - lower_plenum          # upper TS top -> cap underside
lower_plate_z0 = p.floor_thickness + lower_plenum
lower_plate_z1 = lower_plate_z0 + p.plate_thickness
upper_plate_z0 = lower_plate_z1 + p.active_tube_length    # active length between the TS faces
upper_plate_z1 = upper_plate_z0 + p.plate_thickness
cav_top = upper_plate_z1 + upper_plenum           # cap underside
total_height = cav_top + p.cap_thickness          # = shell_height by construction
lower_plate_r = (r1 - p.bowl_thickness, r2 + p.bowl_thickness)   # floating, flush with the bowl skirt
upper_plate_r = (r1 - p.plate_embed, r2 + p.plate_embed)         # welded, embedded in the wall

# ---- Baffle levels: equal spaces close to baffle_pitch_target (385 / 6 = 64.17 cm, 5 plates) -----
if p.first_baffle not in ("doughnut", "disc"):
    raise ValueError('first_baffle must be "doughnut" or "disc".')
baffle_span = upper_plate_z0 - lower_plate_z1
n_spaces = max(2, round(baffle_span / p.baffle_pitch_target))
baffle_pitch = baffle_span / n_spaces
n_baffles = n_spaces - 1
second_kind = "disc" if p.first_baffle == "doughnut" else "doughnut"
baffle_z = [lower_plate_z1 + k * baffle_pitch for k in range(1, n_baffles + 1)]   # mid-planes
baffle_types = [p.first_baffle if k % 2 == 0 else second_kind for k in range(n_baffles)]

# ---- Enlarged lower section: straight to the step above the lowest baffle, then a ruled loft -----
z_trans0 = baffle_z[0] + p.step_above_lowest_baffle    # top of the straight part (outer surface)
alpha = math.radians(p.transition_angle)               # slope of the step
transition_height = base_offset * math.tan(alpha)
z_trans1 = z_trans0 + transition_height                # top of the loft (outer surface)
k_shift = p.wall_thickness * (1.0 - math.sin(alpha)) / math.cos(alpha)     # the cavity loft is
cav_zt0 = z_trans0 - k_shift                           # shifted down so the sloped wall keeps its
cav_zt1 = z_trans1 - k_shift                           # thickness normal to the slope
if cav_zt0 - p.floor_thickness <= 1e-3:
    raise ValueError("Enlarged section too low: cavity loft starts below the floor.")
if cav_top - cav_zt1 <= p.cap_fillet_radius:
    raise ValueError("Upper section too short for the cap fillet.")
if lower_plate_z1 >= cav_zt0:
    raise ValueError("Lower tubesheet must lie inside the enlarged section (return gap, p.73).")
if upper_plate_z0 <= cav_zt1:
    raise ValueError("Upper tubesheet would sit in the transition loft.")

# ---- Primary inlet windows: one row, equally spaced along the mid-wall perimeter -----------------
inlet_r = 0.5 * p.inlet_hole_d
inlet_z = upper_plate_z0 - p.inlet_depth_below_ts      # centreline below the upper TS underside
inlet_z_lo = inlet_z - inlet_r
inlet_z_hi = inlet_z + inlet_r
hw_mid = half_w + 0.5 * p.wall_thickness               # the windows are centred on the mid-wall
if p.n_inlet_holes < 2 or p.n_inlet_holes % 2:
    raise ValueError("n_inlet_holes must be an even number >= 2 (mirror symmetry).")
if inlet_r >= half_w:
    raise ValueError("Inlet opening larger than the end-cap radius.")
if inlet_z_lo <= cav_zt1 + 1.0:                        # 1 cm margin; model choice
    raise ValueError("Inlet openings reach the transition loft.")
if inlet_z_hi >= upper_plate_z0 - 1.0:                 # 1 cm margin; model choice
    raise ValueError("Inlet openings reach the upper tubesheet.")
inlet_perimeter = kidney_perimeter(hw_mid)
inlet_pitch = inlet_perimeter / p.n_inlet_holes
inlet_frames = [kidney_perimeter_point((k + 0.5) * inlet_pitch, hw_mid)   # first window half a
                for k in range(p.n_inlet_holes)]                         # pitch from the top centre
inlet_lig = min(math.hypot(inlet_frames[k][0] - inlet_frames[k - 1][0],
                           inlet_frames[k][1] - inlet_frames[k - 1][1])
                for k in range(p.n_inlet_holes)) - p.inlet_hole_d
if inlet_lig < p.inlet_lig_min:
    raise ValueError(f"Inlet ligament {inlet_lig:.1f} cm < {p.inlet_lig_min:.1f} cm.")
if inlet_lig < p.inlet_lig_recommended:
    print(f"WARNING: inlet ligament {inlet_lig:.1f} cm is below the recommended "
          f"{p.inlet_lig_recommended:.1f} cm.")
inlet_sag = half_w - math.sqrt(half_w ** 2 - inlet_r ** 2)   # depth of a window across a curved cap
inlet_cutter_len = 2.0 * (p.wall_thickness + inlet_sag + p.eps)
slab_z0 = inlet_z_lo - 1.0                     # the primary fluid's inlet plugs reach 1 cm past
slab_h = p.inlet_hole_d + 2.0                  # each window (construction margin; model choice)
if slab_z0 <= z_trans1:
    raise ValueError("Inlet slab reaches the transition loft.")

# ---- Lower header (bowl) ------------------------------------------------------------------------
bowl_r_outer = (r1 - p.bowl_thickness, r2 + p.bowl_thickness)
bowl_r_inner = (r1, r2)
bowl_z0 = p.floor_thickness + p.bowl_floor_gap         # underside
bowl_z1 = lower_plate_z0                               # top = lower TS underside
bowl_depth = bowl_z1 - bowl_z0
header_depth = bowl_depth - p.bowl_thickness           # inner depth of the lower header
bowl_inner_fillet = p.bowl_fillet_radius - p.bowl_thickness
bowl_floor_top = bowl_z0 + p.bowl_thickness
if bowl_depth <= p.bowl_fillet_radius + 0.1:           # 0.1 cm margin; model choice
    raise ValueError("Bowl too shallow for its fillet.")
if bowl_r_outer[0] <= cav_big[0] or bowl_r_outer[1] >= cav_big[1]:
    raise ValueError("Bowl skirt would touch the enlarged shell wall.")

# ---- Downcomer: pipe, sealed gas gap, liner; the flow bore is inside the liner -------------------
dc_center = (0.0, r_mid)
dc_r_out = 0.5 * p.downcomer_od                        # pipe outer radius
dc_pipe_r_in = dc_r_out - p.downcomer_thickness        # pipe inner radius
dc_liner_r_out = dc_pipe_r_in - p.downcomer_gas_gap    # liner outer radius
dc_r_in = dc_liner_r_out - p.downcomer_liner_thickness # liner inner radius = flow bore
if not 0.0 < dc_r_in < dc_liner_r_out < dc_pipe_r_in < dc_r_out:
    raise ValueError("Downcomer pipe / gas gap / liner radii are not nested.")
dc_z_top = total_height + p.downcomer_protrusion       # truncated inlet face
dc_z_bottom = lower_plate_z0 - p.downcomer_below_ts    # outlet in the lower header
dc_seal_z1 = dc_z_bottom + p.downcomer_seal_thickness  # top of the ring closing the gas gap
downcomer_height = dc_z_top - dc_z_bottom
if dc_z_bottom <= bowl_floor_top + 1.0:                # 1 cm margin; model choice
    raise ValueError("Downcomer outlet would hit the bowl floor.")
dc_curtain = 2.0 * math.pi * dc_r_in * (dc_z_bottom - bowl_floor_top)   # outlet curtain area
if dc_curtain < math.pi * dc_r_in ** 2:
    print(f"WARNING: downcomer outlet curtain {dc_curtain:.0f} cm^2 is smaller than its bore "
          f"{math.pi * dc_r_in ** 2:.0f} cm^2 (deepen the header or reduce downcomer_below_ts).")

# ---- Outlet riser: annular, concentric with the downcomer ---------------------------------------
out_r_out = 0.5 * p.outlet_od
out_r_in = out_r_out - p.outlet_thickness
out_z0 = cav_top
out_z1 = dc_z_top
out_len = out_z1 - out_z0
open_z0 = cav_top - p.cap_fillet_radius - p.eps        # cutter opening the cap between the
open_z1 = out_z1 + p.eps                               # downcomer OD and the riser ID
if out_r_in <= dc_r_out:
    raise ValueError("Outlet ID must be larger than the downcomer OD.")
if r_mid - out_r_in <= r1 or r_mid + out_r_in >= r2:
    raise ValueError("Outlet bore would breach the shell walls.")
if open_z0 <= upper_plate_z1:
    raise ValueError("Top-plate opening would cut into the upper plate.")

# ---- Exit nozzles: under the end-cap centres ----------------------------------------------------
exit_r_in = 0.5 * p.exit_id
exit_r_out = exit_r_in + p.exit_thickness
exit_centers = [(cap_a[0], cap_a[1]), (-cap_a[0], cap_a[1])]
exit_z_bottom = -p.exit_protrusion
if exit_r_out >= half_w + base_offset - p.fillet_radius:
    raise ValueError("Exit nozzle does not fit inside the enlarged end cap.")
if 2.0 * math.pi * exit_r_in * p.bowl_floor_gap < math.pi * exit_r_in ** 2:
    print("WARNING: the curtain under the bowl is smaller than each exit-nozzle bore "
          "(bowl_floor_gap < exit_id / 4), which throttles the nozzles.")

# ---- Tube bundle: the lattice that fits the planform with the required clearances ---------------
tube_ro = 0.5 * p.tube_od
tube_ri = tube_ro - p.tube_thickness
max_center_dist = half_w - tube_ro - lig_wall          # largest tube-centre distance from the centre line
min_dc_dist = dc_r_out + tube_ro + p.lig_dc            # smallest tube-centre distance from the downcomer axis
if lig_wall <= 0.0:
    raise ValueError("Tube-to-shell clearance must be positive.")
if max_center_dist < 0:
    raise ValueError("Tube OD + ligament does not fit in the channel width.")


def best_lattice():
    """The lattice offset (and rotation) with the most tubes, then the largest spare clearance.
    Returns (tube centres, (count, spare clearance), rotation)."""
    def spare_clearance(pts):
        if not pts:
            return -1.0
        return min(min(max_center_dist - dist_to_centerline(x, y),
                       math.hypot(x - dc_center[0], y - dc_center[1]) - min_dc_dist)
                   for x, y in pts)

    rotations, x_offsets, y_offsets = lattice_offsets()
    best = ([], (-1, -1e9), 0.0)
    for rot in rotations:
        for x0 in x_offsets:
            for y0 in y_offsets:
                pts = lattice_points(theta, half_w, lig_wall, x0, y0, rot)
                key = (len(pts), spare_clearance(pts))
                if key > best[1]:
                    best = (pts, key, rot)
    return best


tube_centers, best_key, best_rot = best_lattice()
if not tube_centers:
    raise ValueError("No tube fits: reduce ligaments or tube OD.")
if p.target_n_tubes is not None and len(tube_centers) != p.target_n_tubes:
    print(f"WARNING: bundle has {len(tube_centers)} tubes, target was {p.target_n_tubes}.")
tube_z0 = lower_plate_z0 - p.tube_protrusion
tube_z1 = upper_plate_z1 + p.tube_protrusion
tube_len = tube_z1 - tube_z0

# ---- Baffle holes: tube holes, and flow holes at the triangle centroids (2 per unit cell) --------
if p.tube_baffle_fit not in ("clearance", "contact"):
    raise ValueError('tube_baffle_fit must be "clearance" or "contact".')
tube_hole_r = 0.5 * (p.tube_od + p.baffle_tube_clearance) if p.tube_baffle_fit == "clearance" else tube_ro
drill_tube_holes = not (p.fuse_baffles and p.tube_baffle_fit == "contact")
baffle_embed = 0.5 * p.wall_thickness if p.fuse_baffles else 0.0     # baffles overlap the wall if fused
dc_cut_r = (dc_r_out - 0.5 * p.downcomer_thickness) if p.fuse_baffles else dc_r_out
cent_dist = p.tube_pitch / SQRT3                       # tube centre -> triangle centroid
flow_r = 0.5 * p.flow_hole_d
lig_tube_flow = cent_dist - tube_hole_r - flow_r
lig_flow_flow = cent_dist - 2.0 * flow_r
if lig_tube_flow < p.flow_lig_min - 1e-9 or lig_flow_flow < p.flow_lig_min - 1e-9:
    raise ValueError(f"Flow holes too large: ligament {lig_tube_flow * 10:.2f} mm (max diameter "
                     f"{2.0 * (cent_dist - tube_hole_r - p.flow_lig_min) * 10:.2f} mm).")


def flow_hole_candidates():
    """Every triangle centroid next to a tube (each once)."""
    found = {}
    for x, y in tube_centers:
        for k in range(6):
            a = math.radians(best_rot + 30.0 + 60.0 * k)
            cx, cy = x + cent_dist * math.cos(a), y + cent_dist * math.sin(a)
            found[(round(cx * 1000), round(cy * 1000))] = (cx, cy)
    return list(found.values())


flow_candidates = flow_hole_candidates()
# Porosity = open area / free axial area of a unit cell (cell minus tube), the definition of the
# ABR-1000 table (see flow_hole_d in parameters.py).
cell = p.tube_pitch ** 2 * SQRT3 / 2.0
free = cell - math.pi * tube_ro ** 2
annulus = math.pi * (tube_hole_r ** 2 - tube_ro ** 2)  # tube-hole clearance area per tube
open_per_cell = 2.0 * math.pi * flow_r ** 2 + annulus
porosity = open_per_cell / free


# ---- Baffle plates ------------------------------------------------------------------------------
@dataclass
class Baffle:
    index: int
    z: float          # mid-plane
    z0: float         # bottom face
    kind: str         # "disc" or "doughnut"
    hw_cav: float     # cavity half-width at the plate (the doughnut's outer extent)
    w: float          # disc / doughnut boundary half-width
    n_tube: int       # tubes passing through the plate
    n_flow: int       # flow holes
    win_gross: float  # window area
    win_net: float    # window area minus the downcomer
    a_tot: float      # cavity area at the plate

    @property
    def key(self):
        """Plates with equal keys are identical (one CAD master is built per key)."""
        return (self.kind, round(self.w, 6), round(self.hw_cav, 6))


def dc_area_in_band(w):
    """Area of the downcomer (outer diameter) inside the band |d| < w around the centre line."""
    r = dc_r_out
    if w >= r:
        return math.pi * r * r
    return 2.0 * (w * math.sqrt(r * r - w * w) + r * r * math.asin(w / r))


def window_half_width():
    """Disc / doughnut boundary w, the same for every plate (see equalize_net_windows in
    parameters.py): each plate blocks half the net flow area of the bundle cavity (cavity minus
    downcomer), or baffle_coverage of its gross area. Found by bisection (80 steps)."""
    if p.equalize_net_windows and abs(p.baffle_coverage - 0.5) > 1e-9:
        print("WARNING: equalize_net_windows = True fixes a 50/50 net cut; baffle_coverage is ignored.")
    a_tot = kidney_area(r_mid - half_w, r_mid + half_w)
    a_dc = math.pi * dc_r_out ** 2

    def excess(w):
        if p.equalize_net_windows:
            return 2.0 * kidney_area(r_mid - w, r_mid + w) - (a_tot - a_dc) - 2.0 * dc_area_in_band(w)
        return kidney_area(r_mid - w, r_mid + w) - p.baffle_coverage * a_tot

    lo, hi = 0.0, half_w
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if excess(mid) < 0.0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def baffle_hole_sets(kind, w, hw_cav):
    """(tubes passing through one plate, its flow-hole centres)."""
    tubes = []
    for x, y in tube_centers:
        dd = dist_to_centerline(x, y)
        if kind == "disc" and dd - tube_hole_r >= w:
            continue
        if kind == "doughnut" and dd + tube_hole_r <= w:
            continue
        tubes.append((x, y))
    flows = []
    m = flow_r + p.flow_lig_min
    for x, y in flow_candidates:
        if math.hypot(x - dc_center[0], y - dc_center[1]) < dc_r_out + m:
            continue
        dd = dist_to_centerline(x, y)
        if (dd <= w - m) if kind == "disc" else (w + m <= dd <= hw_cav - m):
            flows.append((x, y))
    return tubes, flows


def make_baffles():
    """The plates, bottom to top, with their window areas and hole counts."""
    a_dc = math.pi * dc_r_out ** 2
    a_in = kidney_area(r_mid - w_window, r_mid + w_window)     # area of the band |d| < w
    a_dc_in = dc_area_in_band(w_window)
    plates = []
    for index, (zc, kind) in enumerate(zip(baffle_z, baffle_types), 1):
        z0 = zc - 0.5 * p.baffle_thickness
        if z0 + p.baffle_thickness <= cav_zt0 - 1e-6:         # below the loft: enlarged cavity
            hw_cav = half_w + base_offset
        elif z0 >= cav_zt1 + 1e-6:                            # above the loft
            hw_cav = half_w
        else:
            raise ValueError(f"Baffle at z = {zc:.2f} cm falls in the transition loft "
                             f"({cav_zt0:.2f}-{cav_zt1:.2f} cm).")
        tubes, flows = baffle_hole_sets(kind, w_window, hw_cav)
        a_tot = kidney_area(r_mid - hw_cav, r_mid + hw_cav)
        if kind == "doughnut":                                # the window is the band inside w
            gross, net = a_in, a_in - a_dc_in
        else:                                                 # the window is the ring outside w
            gross, net = a_tot - a_in, (a_tot - a_in) - (a_dc - a_dc_in)
        plates.append(Baffle(index, zc, z0, kind, hw_cav, w_window, len(tubes), len(flows),
                             gross, net, a_tot))
    return plates


top_baffle_top = baffle_z[-1] + 0.5 * p.baffle_thickness
if top_baffle_top >= inlet_z_lo:
    raise ValueError(f"Top baffle (top z = {top_baffle_top:.1f} cm) crosses the inlet openings.")
if baffle_types[-1] != "doughnut":
    print("WARNING: the top baffle is a disc; F II.3-8 / F II.2-1 show a doughnut.")
w_window = window_half_width()           # the same disc / doughnut boundary for every plate
baffles = make_baffles()
if baffles[0].hw_cav <= half_w:
    print("WARNING: the lowest baffle is not inside the enlarged section (F II.3-8 / F II.2-1).")

# ---- The shell must fit inside the reactor vessel -----------------------------------------------
if r_outer_max >= p.vessel_inner_radius:
    raise ValueError(f"IHX (outer radius {r_outer_max:.1f} cm) does not fit inside the vessel "
                     f"(inner radius {p.vessel_inner_radius} cm).")


# =================================================================================================
# Design report
# =================================================================================================
def report_lines():
    """Every derived quantity a reviewer checks against ANL-ABR-1."""
    n_t = len(tube_centers)
    a_ht = n_t * math.pi * p.tube_od * p.active_tube_length / 1e4
    lines = [
        planform_msg,
        f"Kidney: r_mid {r_mid:.2f} cm, half-angle {theta} deg, cavity half-width {half_w:.4f} cm "
        f"-> cavity arcs r1/r2 = {r1:.2f}/{r2:.2f} cm; tube-to-shell clearance {lig_wall:.4f} cm",
        f"  cavity area {kidney_area(r1, r2) / 1e4:.3f} m2 (minus downcomer "
        f"{(kidney_area(r1, r2) - math.pi * dc_r_out ** 2) / 1e4:.3f} m2), outer area "
        f"{kidney_area(*outer_small) / 1e4:.3f} m2, outer perimeter "
        f"{kidney_perimeter(half_w + p.wall_thickness) / 100:.2f} m",
        f"  vessel fit: outermost radius {r_outer_max:.1f} cm vs vessel inner radius "
        f"{p.vessel_inner_radius} cm (clearance {p.vessel_inner_radius - r_outer_max:.1f} cm)",
        f"Tube bundle: {n_t} tubes, OD {p.tube_od} cm, pitch {p.tube_pitch} cm, active length "
        f"{p.active_tube_length:.1f} cm, total {tube_len:.1f} cm, heat-transfer area {a_ht:.1f} m2, "
        f"min extra clearance {best_key[1]:.3f} cm",
        f"Vertical stack: shell height {total_height:.1f} cm = floor {p.floor_thickness} + lower "
        f"plenum {lower_plenum:.2f} + TS {p.plate_thickness} + active {p.active_tube_length} + TS "
        f"{p.plate_thickness} + upper plenum {upper_plenum:.2f} + cap {p.cap_thickness}",
        f"Lower plate: z = {lower_plate_z0:.2f} -> {lower_plate_z1:.2f} cm, radii "
        f"{lower_plate_r[0]:.2f} -> {lower_plate_r[1]:.2f} cm",
        f"Upper plate: z = {upper_plate_z0:.2f} -> {upper_plate_z1:.2f} cm, radii "
        f"{upper_plate_r[0]:.2f} -> {upper_plate_r[1]:.2f} cm",
        f"Enlarged section: outer radii {outer_big[0]:.2f} -> {outer_big[1]:.2f} cm, z = 0 -> "
        f"{z_trans0:.2f} cm; loft ({p.transition_angle:.0f} deg) to {z_trans1:.2f} cm (cavity "
        f"{cav_zt0:.2f} -> {cav_zt1:.2f} cm)",
        f"Upper section: z = {z_trans1:.2f} -> {total_height:.2f} cm",
    ]
    top = baffles[-1]
    a_inlet = p.n_inlet_holes * math.pi * inlet_r ** 2
    a_bundle_free = kidney_area(r1, r2) - math.pi * dc_r_out ** 2 - n_t * math.pi * tube_ro ** 2
    a_win_free = top.win_net - (n_t - top.n_tube) * math.pi * tube_ro ** 2
    lines += [
        f"Primary inlet openings: {p.n_inlet_holes} x D{p.inlet_hole_d:.1f} cm, centreline z = "
        f"{inlet_z:.2f} cm ({p.inlet_depth_below_ts} cm below the upper TS), pitch "
        f"{inlet_pitch:.1f} cm along the mid-wall, min ligament {inlet_lig:.1f} cm, clearance to "
        f"top baffle {inlet_z_lo - top_baffle_top:.1f} cm",
        f"  total opening area {a_inlet:.0f} cm^2 = {a_inlet / a_win_free:.2f} x top-baffle window "
        f"free area ({a_win_free:.0f} cm^2), {a_inlet / a_bundle_free:.2f} x bundle axial free "
        f"area ({a_bundle_free:.0f} cm^2)",
    ]
    if p.primary_m_dot is not None:
        q = p.primary_m_dot / p.rho_primary
        v_in, v_win, v_bun = (q / (a * 1e-4) for a in (a_inlet, a_win_free, a_bundle_free))
        dp_in = p.k_inlet * p.rho_primary * v_in ** 2 / 2.0
        lines.append(f"  m_dot {p.primary_m_dot:.0f} kg/s: v_openings {v_in:.2f} m/s (loss "
                     f"{dp_in / 1000:.2f} kPa at K = {p.k_inlet}), v_window {v_win:.2f} m/s, "
                     f"v_bundle {v_bun:.2f} m/s")
    basis = ("50 % of the bundle-cavity net area (equal net windows), same w for all plates"
             if p.equalize_net_windows else f"{p.baffle_coverage:.0%} of the bundle-cavity gross area")
    lines += [
        f"Baffles: {n_baffles} plates, pitch {baffle_pitch:.2f} cm (target "
        f"{p.baffle_pitch_target:.1f}), thickness {p.baffle_thickness:.2f} cm, cut {basis}",
        f"  tube fit {p.tube_baffle_fit} (holes {2 * tube_hole_r:.3f} cm), flow holes "
        f"D{p.flow_hole_d * 10:.2f} mm, ligaments {lig_tube_flow * 10:.3f} mm (tube-flow) / "
        f"{lig_flow_flow * 10:.3f} mm (flow-flow)",
        f"  disc/doughnut boundary w = {w_window:.2f} cm vs downcomer radius {dc_r_out:.2f} cm "
        f"(difference {10 * (w_window - dc_r_out):.1f} mm: disc crescents / doughnut slits next "
        f"to the downcomer, see equalize_net_windows)",
        f"  porosity: {100 * porosity:.1f} % of free flow area ({100 * open_per_cell / cell:.1f} % "
        f"of total cell area)",
    ]
    for b in baffles:
        lines.append(f"  #{b.index}: z = {b.z:7.2f} cm, {b.kind:8s}, w = {b.w:.2f} cm, window "
                     f"{b.win_gross:.0f} gross / {b.win_net:.0f} net of {b.a_tot:.0f} cm^2, "
                     f"{b.n_tube} tubes through, {b.n_flow} flow holes"
                     + (" (enlarged section)" if b.hw_cav > half_w else ""))
    side_gap = bowl_r_outer[0] - cav_big[0]
    side_gap_area = kidney_area(*cav_big) - kidney_area(*bowl_r_outer)
    dc_bore = math.pi * dc_r_in ** 2
    exit_curtain = 2.0 * math.pi * exit_r_in * p.bowl_floor_gap
    exit_bore = math.pi * exit_r_in ** 2
    out_area = math.pi * (out_r_in ** 2 - dc_r_out ** 2)
    tube_area = n_t * math.pi * tube_ri ** 2
    lines += [
        f"Return gap: {side_gap:.2f} cm between lower TS / bowl skirt and enlarged shell (area "
        f"{side_gap_area:.0f} cm^2)",
        f"Lower header (bowl): z = {bowl_z0:.2f} -> {bowl_z1:.2f} cm, inner depth "
        f"{header_depth:.2f} cm, {p.bowl_floor_gap} cm above the floor",
        f"Downcomer: axis (0, {dc_center[1]:.2f}), pipe OD {2 * dc_r_out:.2f} x "
        f"{p.downcomer_thickness} cm, gas gap {p.downcomer_gas_gap} cm, liner "
        f"{p.downcomer_liner_thickness} cm, bore D {2 * dc_r_in:.2f} cm ({dc_bore:.0f} cm^2); "
        f"z = {dc_z_bottom:.2f} -> {dc_z_top:.2f} cm (outlet {p.downcomer_below_ts} cm below the "
        f"lower TS), outlet curtain {dc_curtain:.0f} cm^2",
        f"Outlet annulus: riser ID {2 * out_r_in:.2f} cm, flow area {out_area:.1f} cm^2",
        "Exit nozzles at " + ", ".join(f"({x:.1f}, {y:.1f})" for x, y in exit_centers)
        + f" cm, bore D {2 * exit_r_in:.1f} cm ({exit_bore:.0f} cm^2 each), curtain under the "
        f"bowl {exit_curtain:.0f} cm^2 ({100 * exit_curtain / exit_bore:.0f} % of bore)",
    ]
    if p.secondary_m_dot is not None and p.primary_m_dot is not None:
        qs, qp = p.secondary_m_dot / p.rho_secondary, p.primary_m_dot / p.rho_primary
        lines.append(f"Velocities: downcomer bore {qs / (dc_bore * 1e-4):.2f} m/s, tubes "
                     f"{qs / (tube_area * 1e-4):.2f} m/s, riser annulus "
                     f"{qs / (out_area * 1e-4):.2f} m/s, return gap "
                     f"{qp / (side_gap_area * 1e-4):.2f} m/s, exit nozzles "
                     f"{qp / (2 * exit_bore * 1e-4):.2f} m/s")
    return lines


# =================================================================================================
# CAD helpers. Conventions (model choices): kidney solids are built as the half x >= 0 and
# mirrored about the YZ plane; cutting tools overlap the faces they cut by p.eps so that no boolean
# meets coplanar faces; repeated parts are built once and placed as located copies.
# =================================================================================================
BASE_ALIGN = (Align.CENTER, Align.CENTER, Align.MIN)   # cylinders start at their base
MIN_FILLET = 0.05                                      # smaller fillets are skipped, cm


def mirrored(shape):
    """The shape plus its mirror image about the YZ plane."""
    return (shape + mirror(shape, about=Plane.YZ)).clean()


def slot_profile(r_in, r_out):
    """Half kidney (x >= 0): inner and outer arcs about the vessel axis, the straight side on the
    Y axis, and the right end cap (a semicircle centred on the mid-line)."""
    r_cap = 0.5 * (r_out - r_in)
    cap_center = Vector(*polar_xy(0.5 * (r_in + r_out), a_right))
    with BuildSketch() as sketch:
        with BuildLine():
            CenterArc((0, 0), r_out, start_angle=a_right, arc_size=theta)
            CenterArc((0, 0), r_in, start_angle=a_right, arc_size=theta)
            Line((0, r_in), (0, r_out))
            CenterArc(cap_center, r_cap, start_angle=a_right - 180.0, arc_size=180.0)
        make_face()
    return sketch.sketch


def full_kidney(r_in, r_out):
    return mirrored(slot_profile(r_in, r_out))


def slot_face(r_in, r_out, z):
    return Pos(0, 0, z) * slot_profile(r_in, r_out).faces()[0]


def fillet_ring(solid, z, radius):
    """Fillet all non-straight edges in the plane Z = z."""
    edges = solid.edges().filter_by_position(Axis.Z, z, z).filter_by(GeomType.LINE, reverse=True)
    return fillet(edges, radius=radius)


def kidney_prism(radii, z0, height, bottom_fillet=0.0, top_fillet=0.0):
    """Kidney prism with arc radii (r_in, r_out) from z0, with optional ring fillets."""
    half = Pos(0, 0, z0) * extrude(slot_profile(*radii), amount=height)
    if bottom_fillet > MIN_FILLET:
        half = fillet_ring(half, z0, bottom_fillet)
    if top_fillet > MIN_FILLET:
        half = fillet_ring(half, z0 + height, top_fillet)
    return mirrored(half)


def stepped_slot(big, small, z0, zt0, zt1, z_top, bottom_fillet=0.0, top_fillet=0.0):
    """Half body: enlarged prism (z0 -> zt0) + ruled loft (zt0 -> zt1) + prism (zt1 -> z_top)."""
    lower = Pos(0, 0, z0) * extrude(slot_profile(*big), amount=zt0 - z0)
    if bottom_fillet > MIN_FILLET:
        lower = fillet_ring(lower, z0, bottom_fillet)
    transition = loft([slot_face(*big, zt0), slot_face(*small, zt1)], ruled=True)
    upper = Pos(0, 0, zt1 - p.eps) * extrude(slot_profile(*small), amount=z_top - zt1 + p.eps)
    if top_fillet > MIN_FILLET:
        upper = fillet_ring(upper, z_top, top_fillet)
    return (lower + transition + upper).clean()


def shell_cavity_half(z_top=cav_top, top_fillet=p.cap_fillet_radius):
    return stepped_slot(cav_big, cav_small, p.floor_thickness, cav_zt0, cav_zt1, z_top,
                        p.fillet_radius, top_fillet)


def shell():
    outer = stepped_slot(outer_big, outer_small, 0.0, z_trans0, z_trans1, total_height,
                         p.fillet_radius, p.cap_fillet_radius)
    return mirrored(outer - shell_cavity_half())


def lower_plate():
    return kidney_prism(lower_plate_r, lower_plate_z0, p.plate_thickness)


def upper_plate():
    return kidney_prism(upper_plate_r, upper_plate_z0, p.plate_thickness)


def inlet_cutters():
    """Radial cylinders through the shell wall at the inlet windows (located copies of one)."""
    cutter = Cylinder(inlet_r, inlet_cutter_len)
    out = []
    for x, y, nx, ny in inlet_frames:
        located = copy.copy(cutter)
        located.locate(Plane(origin=(x, y, inlet_z), z_dir=(nx, ny, 0.0)).location)
        out.append(located)
    return out


def bowl_envelope():
    """The filled outer body of the bowl, reaching eps into the lower plate."""
    return kidney_prism(bowl_r_outer, bowl_z0, bowl_depth + p.eps, bottom_fillet=p.bowl_fillet_radius)


def bowl_pocket(top_extra=2.0 * p.eps):
    """The inside of the bowl (the lower header), top_extra above the lower plate underside."""
    return kidney_prism(bowl_r_inner, bowl_z0 + p.bowl_thickness,
                        bowl_depth - p.bowl_thickness + top_extra, bottom_fillet=bowl_inner_fillet)


def cylinder_at(x, y, z0, r, h):
    return Pos(x, y, z0) * Cylinder(r, h, align=BASE_ALIGN)


def annulus_at(x, y, z0, r_in, r_out, h):
    return Pos(x, y, z0) * (Cylinder(r_out, h, align=BASE_ALIGN) - Cylinder(r_in, h, align=BASE_ALIGN))


def tube_cylinders(radius, z0, z1):
    return [cylinder_at(x, y, z0, radius, z1 - z0) for x, y in tube_centers]


def exit_pipe_bores():
    h = p.exit_protrusion + p.floor_thickness + p.eps
    return [cylinder_at(x, y, exit_z_bottom, exit_r_in, h) for x, y in exit_centers]


def outlet_annulus_fluid():
    """Fluid in the riser annulus, from inside the upper plenum to the outlet face."""
    return annulus_at(*dc_center, open_z0, dc_r_out, out_r_in, out_z1 - open_z0)


def downcomer_wall():
    """Everything between the flow bore and the pipe OD (liner + gas gap + pipe)."""
    return annulus_at(*dc_center, dc_z_bottom, dc_r_in, dc_r_out, downcomer_height)


def baffle_plates(*, tube_holes, flow_holes, embed, dc_hole_r, label):
    """One extruded master per unique plate, placed as located copies along Z. A disc is the band
    |d| < w about the centre line, a doughnut the ring w < |d| < local cavity; the downcomer hole
    is cut from every plate (for discs it leaves thin crescents, see equalize_net_windows)."""
    masters, plates = {}, []
    for b in baffles:
        if b.key not in masters:
            if b.kind == "disc":
                sketch = full_kidney(r_mid - b.w, r_mid + b.w)
            else:
                sketch = (full_kidney(r_mid - b.hw_cav - embed, r_mid + b.hw_cav + embed)
                          - full_kidney(r_mid - b.w, r_mid + b.w))
            holes = [Pos(*dc_center) * Circle(dc_hole_r)]
            tubes, flows = baffle_hole_sets(b.kind, b.w, b.hw_cav)
            if tube_holes:
                holes += [Pos(x, y) * Circle(tube_hole_r) for x, y in tubes]
            if flow_holes:
                holes += [Pos(x, y) * Circle(flow_r) for x, y in flows]
            master = extrude(sketch.cut(*holes), amount=p.baffle_thickness)
            master.label = f"{label}_master_{b.kind}_{len(masters) + 1}"
            masters[b.key] = master
        plate = copy.copy(masters[b.key])
        plate.locate(Pos(0, 0, b.z0))
        plate.label = f"{label}_{b.index:02d}_{b.kind}"
        plates.append(plate)
    return plates


def one_solid(shape, what):
    """Stop if a boolean failed: the mesher must get one closed volume, not several pieces."""
    if len(shape.solids()) != 1:
        raise RuntimeError(f"{what} has {len(shape.solids())} solids, expected 1 (try plain "
                           f"baffles or another eps).")
    return shape


# =================================================================================================
# The three models
# =================================================================================================
def build_solid():
    part = shell()
    part = part + lower_plate()
    part = (part + upper_plate()).clean()
    part = part.cut(*inlet_cutters()).clean()
    part = (part + (bowl_envelope() - bowl_pocket()).clean()).clean()
    part = part + cylinder_at(*dc_center, dc_z_bottom, dc_r_out, downcomer_height)
    part = (part - cylinder_at(*dc_center, dc_z_bottom - p.eps, dc_r_in,      # flow bore
                               downcomer_height + 2 * p.eps)).clean()
    part = (part - annulus_at(*dc_center, dc_seal_z1, dc_liner_r_out, dc_pipe_r_in,   # gas gap
                              dc_z_top - dc_seal_z1 + p.eps)).clean()
    part = part + annulus_at(*dc_center, out_z0, out_r_in, out_r_out, out_len)        # riser wall
    part = (part - annulus_at(*dc_center, open_z0, dc_r_out, out_r_in, open_z1 - open_z0)).clean()
    for x, y in exit_centers:                                                         # nozzle walls
        part = part + cylinder_at(x, y, exit_z_bottom, exit_r_out,
                                  p.exit_protrusion + p.floor_thickness)
    for bore in exit_pipe_bores():
        part = part - bore
    part = part.clean()
    plates = baffle_plates(tube_holes=p.make_baffle_holes and drill_tube_holes,
                           flow_holes=p.make_baffle_holes, embed=baffle_embed, dc_hole_r=dc_cut_r,
                           label="baffle")
    tubes = tube_cylinders(tube_ro, tube_z0, tube_z1)
    bores = tube_cylinders(tube_ri, tube_z0 - p.eps, tube_z1 + p.eps)
    part = part.fuse(*tubes, *plates).clean() if p.fuse_baffles else part.fuse(*tubes).clean()
    part = one_solid(part.cut(*bores).clean(), "The solid model body")
    if p.fuse_baffles:
        part.label = "ihx_solid"
        return part, f"metal volume {part.volume:.0f} cm^3, one fused solid"
    part.label = "ihx_shell_plates_tubes"
    metal = part.volume + sum(plate.volume for plate in plates)
    model = Compound(label="ihx_solid", children=[part, *plates])
    return model, f"metal volume {metal:.0f} cm^3, body + {len(plates)} separate baffles"


def build_secondary_fluid():
    lower_header = bowl_pocket(top_extra=0.0)              # bowl floor -> lower TS underside
    plenum = kidney_prism(cav_small, upper_plate_z1, cav_top - upper_plate_z1,   # upper TS -> cap
                          top_fillet=p.cap_fillet_radius)
    bore = cylinder_at(*dc_center, dc_z_bottom, dc_r_in, downcomer_height)   # outlet to inlet face
    tube_bores = tube_cylinders(tube_ri, tube_z0 - p.eps, tube_z1 + p.eps)
    fluid = lower_header.fuse(plenum, bore, outlet_annulus_fluid(), *tube_bores).clean()
    tools = [downcomer_wall()]                             # the solid downcomer inside the plenums
    if p.tube_protrusion > 0.0:                            # tube ends sticking into the plenums
        for z0, z1 in ((tube_z0, lower_plate_z0), (upper_plate_z1, tube_z1)):
            tools += [annulus_at(x, y, z0, tube_ri, tube_ro, z1 - z0) for x, y in tube_centers]
    fluid = one_solid(fluid.cut(*tools).clean(), "The secondary fluid")
    fluid.label = "ihx_secondary_fluid"
    return fluid, f"fluid volume {fluid.volume / 1000:.1f} L"


def build_primary_fluid():
    cavity = mirrored(shell_cavity_half(z_top=upper_plate_z0, top_fillet=0.0))   # floor -> upper TS
    # Inlet plugs: the window cutters clipped to a slab of the outer shell envelope, so that each
    # window ends exactly on the curved outer wall.
    slab = kidney_prism(outer_small, slab_z0, slab_h)
    plugs = [slab & cutter for cutter in inlet_cutters()]
    fluid = cavity.fuse(*plugs, *exit_pipe_bores()).clean()
    tools = [lower_plate(), bowl_envelope(),               # the bowl with its pocket
             cylinder_at(*dc_center, dc_z_bottom, dc_r_out, upper_plate_z0 + p.eps - dc_z_bottom)]
    tools += tube_cylinders(tube_ro, lower_plate_z0, upper_plate_z0 + p.eps)
    # Contact fit: no tube holes (the tubes are cut too); clearance fit: the holes keep the gap as
    # fluid. Doughnuts reach into the wall and the downcomer hole overlaps the downcomer wall.
    tools += baffle_plates(tube_holes=p.tube_baffle_fit == "clearance",
                           flow_holes=p.fluid_include_flow_holes, embed=p.fluid_baffle_overlap,
                           dc_hole_r=dc_r_in, label="baffle_tool")
    fluid = one_solid(fluid.cut(*tools).clean(), "The primary fluid")
    fluid.label = "ihx_primary_fluid"
    return fluid, f"fluid volume {fluid.volume / 1000:.1f} L"


BUILDERS = {"solid": build_solid, "secondary": build_secondary_fluid,
            "primary": build_primary_fluid}


def write_step(shape, name):
    """Write output/<name>. The model's numbers are cm; OpenCascade writes STEP files in mm,
    scaled from the unit given here, so the file has the right size in any CAD tool. (v0.2.2 had
    a step_unit parameter described as the file's unit; it was really this model unit, and any
    value but CM gave a file 10x too large or too small.)"""
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = OUTPUT_DIR / name
    export_step(shape, str(path), unit=Unit.CM)
    return path


def main():
    parser = argparse.ArgumentParser(description="Build the ABTR IHX CAD models from parameters.py.")
    parser.add_argument("models", nargs="*", metavar="MODEL",
                        help="solid, secondary, primary or all (default: all)")
    models = parser.parse_args().models or ["all"]
    unknown = set(models) - {"all", *BUILDERS}
    if unknown:
        parser.error(f"unknown model(s): {', '.join(sorted(unknown))}")
    print("\n".join(report_lines()))
    for name in BUILDERS if "all" in models else [m for m in BUILDERS if m in models]:
        t0 = time.time()
        shape, summary = BUILDERS[name]()
        path = write_step(shape, FILES[name])
        print(f"{path.relative_to(OUTPUT_DIR.parent)}: {summary} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
