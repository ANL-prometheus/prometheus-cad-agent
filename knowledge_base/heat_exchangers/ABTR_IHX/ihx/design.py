"""Derived IHX design quantities (pure Python, no CAD kernel).

Everything that can be computed without build123d lives here: the solved kidney planform, the
vertical stack, the tube lattice, the baffle layout, the flow-hole positions and the design report.

All inputs come from ``ihx.parameters`` (each value there is annotated with its source). Comments
here say how every DERIVED quantity follows from those inputs. "model choice" marks numerical
tolerances or margins with no physical meaning. [Un]/[An] refer to the items in
review/ihx_parameters_and_assumptions.txt.

Use ``get_design()`` to obtain a cached ``Design`` instance.
"""
import math
from dataclasses import dataclass
from functools import lru_cache

from . import parameters as P

SQRT3 = math.sqrt(3.0)    # triangular-lattice geometry constant


def polar_xy(r: float, angle_deg: float):
    a = math.radians(angle_deg)
    return (r * math.cos(a), r * math.sin(a))


# ---------------------------------------------------------------------------
# Kidney centre line / tube lattice (shared by the planform solver and Design)
# ---------------------------------------------------------------------------
def _cap_centres(r_mid, theta):
    """End-cap centres on the mid-line radius, at 90 -/+ theta deg (kidney symmetric about the
    Y axis; F II.2-2 measures r_mid and theta, see parameters.py).  [U2]"""
    return polar_xy(r_mid, 90.0 - theta), polar_xy(r_mid, 90.0 + theta)


def _centerline_dist(x, y, theta, r_mid, cap_a, cap_b):
    """Distance to the kidney centre-line arc (r_mid, 90 +/- theta).
    A kidney of half-width w (same r_mid) is exactly {dist <= w}."""
    ang = math.degrees(math.atan2(y, x))
    if 90.0 - theta <= ang <= 90.0 + theta:
        return abs(math.hypot(x, y) - r_mid)
    return min(math.hypot(x - cap_a[0], y - cap_a[1]),
               math.hypot(x - cap_b[0], y - cap_b[1]))


def lattice_points(p, theta, half_w, lig_wall, x0, y0, rot_deg=0.0):
    """Triangular lattice (pitch p.tube_pitch) anchored on the downcomer axis, offset (x0, y0) and
    rotated by rot_deg, keeping the tubes that satisfy the wall and downcomer clearances.  [A7]"""
    r_mid = p.kidney_r_mid
    cap_a, cap_b = _cap_centres(r_mid, theta)
    tube_ro = 0.5 * p.tube_od                        # from tube_od (T II.3-5)
    row_pitch = p.tube_pitch * SQRT3 / 2.0           # row spacing of a triangular lattice
    max_d = half_w - tube_ro - lig_wall              # max tube-centre distance from the centre line
    min_dc = 0.5 * p.downcomer_od + tube_ro + p.lig_dc   # min tube-centre distance from the downcomer axis
    dcx, dcy = 0.0, r_mid                            # downcomer on the mid-line at the kidney centre
                                                     # (F II.2-2, F II.3-8 top view)
    c, s = math.cos(math.radians(rot_deg)), math.sin(math.radians(rot_deg))
    n_i = int(((r_mid + half_w) * math.sin(math.radians(theta)) + half_w) / p.tube_pitch) + 3
    n_j = int(2 * half_w / row_pitch) + 3            # scan extents (+3 rows/columns margin; model choice)
    pts = []
    for j in range(-n_j, n_j + 1):
        for i in range(-n_i, n_i + 1):
            lx = x0 + (i + 0.5 * (j % 2)) * p.tube_pitch
            ly = y0 + j * row_pitch
            x = dcx + c * lx - s * ly
            y = dcy + s * lx + c * ly
            if (_centerline_dist(x, y, theta, r_mid, cap_a, cap_b) <= max_d
                    and math.hypot(x - dcx, y - dcy) >= min_dc):
                pts.append((x, y))
    return pts


def lattice_offsets(p):
    """(rotations, x offsets, y offsets) scanned by the lattice search (model choice). A mirror-
    symmetric bundle allows x offsets 0 and pitch/2 only, and no rotation.  [A7]"""
    row_pitch = p.tube_pitch * SQRT3 / 2.0
    y_offsets = [row_pitch * k / p.n_scan for k in range(p.n_scan)]
    if p.symmetric_bundle:
        return [0.0], [0.0, p.tube_pitch / 2.0], y_offsets
    x_offsets = [p.tube_pitch * k / p.n_scan for k in range(p.n_scan)]
    return [float(a) for a in range(-30, 30)], x_offsets, y_offsets   # +/-30 deg rotation scan (non-symmetric only); model choice


def count_tubes(p, theta, half_w, lig_wall):
    """Max number of tubes of the symmetric lattice for the given planform and wall clearance."""
    _, x_offsets, y_offsets = lattice_offsets(p)
    return max(len(lattice_points(p, theta, half_w, lig_wall, x0, y0))
               for x0 in x_offsets for y0 in y_offsets)


def _plateau(count, lo, hi, target, tol):
    """Middle of the interval of the (increasing) parameter in [lo, hi] that gives exactly
    `target` tubes. Returns (value, count, plateau or None)."""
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


def solve_planform(p=P):
    """Return (theta, half_width, lig_wall, message): the planform and wall clearance holding exactly
    target_n_tubes (T II.3-5).
    Default (solve_for = "lig_wall"): keep the whole drawn kidney envelope (r_mid, theta, half_width
    from F II.2-2) and solve the tube-to-shell clearance.  [U3]
    "half_width" / "theta": keep lig_wall as given and solve that planform dimension instead."""
    if p.target_n_tubes is None or p.solve_for is None:
        if p.half_width is None:
            raise ValueError("half_width must be given when no tube-count solve is requested.")
        return float(p.theta), float(p.half_width), float(p.lig_wall), (
            f"planform fixed: theta = {p.theta} deg, half-width = {p.half_width} cm, "
            f"lig_wall = {p.lig_wall} cm")
    if not p.symmetric_bundle:
        raise ValueError("The planform solver assumes symmetric_bundle = True.")
    N = p.target_n_tubes
    if p.solve_for == "lig_wall":
        if p.half_width is None:
            raise ValueError('solve_for = "lig_wall" needs half_width.')
        lo, hi = p.lig_wall_search
        # tube count falls as the clearance grows, so bisect on x = -clearance (count rises with x)
        val, n, plat = _plateau(lambda x: count_tubes(p, p.theta, p.half_width, -x), -hi, -lo,
                                N, 1e-4)                     # 1e-4 cm tolerance: model choice
        lw = round(-val, 4)                              # report to 1e-4 cm; model choice
        if plat:
            msg = (f"wall clearance solved: {lw} cm -> {count_tubes(p, p.theta, p.half_width, lw)} "
                   f"tubes in the drawn kidney (half-width {p.half_width} cm, theta {p.theta} deg; "
                   f"valid {-plat[1]:.4f}-{-plat[0]:.4f} cm)")
        else:
            msg = f"WARNING: exactly {N} tubes is not reachable (count jumps to {n}); lig_wall = {lw} cm."
        return float(p.theta), float(p.half_width), lw, msg
    if p.solve_for == "half_width":
        val, n, plat = _plateau(lambda hw: count_tubes(p, p.theta, hw, p.lig_wall),
                                *p.half_width_search, N, 1e-4)   # 1e-4 cm tolerance: model choice
        hw = round(val, 4)                               # report to 1e-4 cm; model choice
        msg = (f"half-width solved: {hw} cm -> {count_tubes(p, p.theta, hw, p.lig_wall)} tubes"
               if plat else f"WARNING: exactly {N} tubes is not reachable (count jumps to {n}); "
                            f"half-width = {hw} cm.")
        return float(p.theta), hw, float(p.lig_wall), msg
    if p.solve_for == "theta":
        if p.half_width is None:
            raise ValueError('solve_for = "theta" needs half_width.')
        val, n, plat = _plateau(lambda th: count_tubes(p, th, p.half_width, p.lig_wall),
                                *p.theta_search, N, 1e-3)        # 1e-3 deg tolerance: model choice
        th = round(val, 3)                               # report to 1e-3 deg; model choice
        msg = (f"theta solved: {th} deg -> {count_tubes(p, th, p.half_width, p.lig_wall)} tubes"
               if plat else f"WARNING: exactly {N} tubes is not reachable (count jumps to {n}); "
                            f"theta = {th} deg.")
        return th, float(p.half_width), float(p.lig_wall), msg
    raise ValueError(f"Unknown solve_for = {p.solve_for!r}.")


@dataclass
class BaffleSpec:
    index: int
    z: float          # mid-plane
    z0: float         # bottom face
    kind: str         # "disc" or "doughnut"
    hw_cav: float     # local cavity half-width
    w: float          # disc/doughnut boundary half-width
    n_tube: int
    n_flow: int
    win_gross: float
    win_net: float
    a_tot: float

    @property
    def key(self):
        return (self.kind, round(self.w, 6), round(self.hw_cav, 6))


# ---------------------------------------------------------------------------
# Design
# ---------------------------------------------------------------------------
class Design:
    """All derived quantities of the IHX (lengths in cm)."""

    def __init__(self, p=P):
        self.p = p
        self.theta, self.half_w, self.lig_wall, self.planform_msg = solve_planform(p)
        self._planform()
        self._vertical_stack()
        self._baffle_levels()
        self._enlarged_section()
        self._inlets()
        self._bowl()
        self._downcomer_outlet_exits()
        self._tubes()
        self._flow_holes()
        self._baffles()
        self._fit_checks()

    # ----------------------------------------------------------------- helpers
    def kidney_area(self, r_in, r_out):
        r_cap = 0.5 * (r_out - r_in)
        return math.radians(self.theta) * (r_out ** 2 - r_in ** 2) + math.pi * r_cap ** 2

    def kidney_perimeter(self, hw):
        return 4.0 * math.radians(self.theta) * self.r_mid + 2.0 * math.pi * hw

    def kidney_perimeter_point(self, s, hw):
        """Point (x, y) and outward unit normal (nx, ny) at arc length s along the
        kidney of half-width hw, starting at (0, r_mid + hw), clockwise."""
        t = math.radians(self.theta)
        r_o, r_i = self.r_mid + hw, self.r_mid - hw
        c_r, c_l = self.cap_a, self.cap_b
        lengths = [t * r_o, math.pi * hw, 2.0 * t * r_i, math.pi * hw, t * r_o]
        s = s % sum(lengths)
        if s <= lengths[0]:
            a = math.pi / 2.0 - s / r_o
            return r_o * math.cos(a), r_o * math.sin(a), math.cos(a), math.sin(a)
        s -= lengths[0]
        if s <= lengths[1]:
            q = math.radians(90.0 - self.theta) - s / hw
            return (c_r[0] + hw * math.cos(q), c_r[1] + hw * math.sin(q),
                    math.cos(q), math.sin(q))
        s -= lengths[1]
        if s <= lengths[2]:
            a = math.radians(90.0 - self.theta) + s / r_i
            return r_i * math.cos(a), r_i * math.sin(a), -math.cos(a), -math.sin(a)
        s -= lengths[2]
        if s <= lengths[3]:
            q = math.radians(270.0 + self.theta) - s / hw
            return (c_l[0] + hw * math.cos(q), c_l[1] + hw * math.sin(q),
                    math.cos(q), math.sin(q))
        s -= lengths[3]
        a = math.radians(90.0 + self.theta) - s / r_o
        return r_o * math.cos(a), r_o * math.sin(a), math.cos(a), math.sin(a)

    def dist_to_centerline(self, x, y):
        return _centerline_dist(x, y, self.theta, self.r_mid, self.cap_a, self.cap_b)

    def cavity_half_width(self, z_lo, z_hi):
        if z_hi <= self.cav_zt0 - 1e-6:
            return self.half_w + self.base_offset
        if z_lo >= self.cav_zt1 + 1e-6:
            return self.half_w
        raise ValueError(f"Baffle at z = {0.5 * (z_lo + z_hi):.2f} cm falls in the "
                         f"transition loft ({self.cav_zt0:.2f}-{self.cav_zt1:.2f} cm).")

    def dc_area_in_band(self, w):
        """Area of the downcomer (outer OD) inside the band |d| < w around the centre line."""
        R = self.dc_r_out
        if w >= R:
            return math.pi * R * R
        return 2.0 * (w * math.sqrt(R * R - w * w) + R * R * math.asin(w / R))

    def window_half_width(self):
        """Disc/doughnut boundary w, the same for every plate. With equalize_net_windows (default)
        each plate blocks half of the net flow area of the tube-bundle cavity (cavity minus
        downcomer); otherwise baffle_coverage of its gross area. p.75 "occlude 50 % of the vertical
        flow path". Plates inside the enlarged section use the same w: the extra ring there is not a
        vertical flow path (it is closed by the loft above the lowest plate), so it is not counted;
        their doughnuts still reach the enlarged wall.  [A5]"""
        p = self.p
        if p.equalize_net_windows and abs(p.baffle_coverage - 0.5) > 1e-9:
            print("WARNING: equalize_net_windows = True fixes a 50/50 net cut; baffle_coverage is ignored.")
        hw_cav = self.half_w
        a_tot = self.kidney_area(self.r_mid - hw_cav, self.r_mid + hw_cav)
        if p.equalize_net_windows:
            a_dc = math.pi * self.dc_r_out ** 2
            f = lambda w: (2.0 * self.kidney_area(self.r_mid - w, self.r_mid + w)
                           - (a_tot - a_dc) - 2.0 * self.dc_area_in_band(w))
        else:
            f = lambda w: (self.kidney_area(self.r_mid - w, self.r_mid + w)
                           - p.baffle_coverage * a_tot)
        lo, hi = 0.0, hw_cav
        for _ in range(80):                          # bisection iterations: model choice
            mid = 0.5 * (lo + hi)
            if f(mid) < 0.0:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def baffle_hole_sets(self, kind, w, hw_cav):
        """(tubes passing through the baffle, flow-hole centres) for one baffle."""
        tubes = []
        for (x, y) in self.tube_centers:
            dd = self.dist_to_centerline(x, y)
            if kind == "disc" and dd - self.tube_hole_r >= w:
                continue
            if kind == "doughnut" and dd + self.tube_hole_r <= w:
                continue
            tubes.append((x, y))
        flows = []
        m = self.flow_r + self.p.flow_lig_min
        cx, cy = self.dc_center
        for (x, y) in self.flow_candidates:
            if math.hypot(x - cx, y - cy) < self.dc_r_out + m:
                continue
            dd = self.dist_to_centerline(x, y)
            ok = (dd <= w - m) if kind == "disc" else (w + m <= dd <= hw_cav - m)
            if ok:
                flows.append((x, y))
        return tubes, flows

    # ------------------------------------------------------------ build steps
    def _planform(self):
        p = self.p
        self.r_mid = p.kidney_r_mid                      # F II.2-2.  [U2]
        self.r1 = self.r_mid - self.half_w               # cavity inner arc radius (from r_mid, solved half-width)
        self.r2 = self.r_mid + self.half_w               # cavity outer arc radius
        self.a_right = 90.0 - self.theta
        self.cap_a, self.cap_b = _cap_centres(self.r_mid, self.theta)   # right, left cap centres
        t = p.wall_thickness                             # T II.3-5
        self.base_offset = p.return_gap + p.bowl_thickness   # enlarged cavity offset per side: radial return
                                                             # gap (5 cm per side, p.73 "10 cm wide gap" read
                                                             # as summed across both sides) + bowl skirt
                                                             # (lower TS edge = skirt outer face).  [A16]
        o = self.base_offset
        self.outer_big = (self.r1 - o - t, self.r2 + o + t)   # enlarged section, outer surface
        self.outer_small = (self.r1 - t, self.r2 + t)         # upper (thin) section, outer surface
        self.cav_big = (self.r1 - o, self.r2 + o)             # enlarged section, inner surface
        self.cav_small = (self.r1, self.r2)                   # upper section, inner surface

    def _vertical_stack(self):
        """Floor -> lower plenum -> lower TS -> active length -> upper TS -> upper plenum -> cap.
        The two plenums take whatever shell_height (T II.3-5, 4.84 m) leaves after the floor, cap,
        tubesheets and active length; plenum_split divides it.  [A1, A2]"""
        p = self.p
        self.non_active = (p.shell_height - p.floor_thickness - p.cap_thickness
                           - 2.0 * p.plate_thickness - p.active_tube_length)
        if self.non_active <= 0.0:
            raise ValueError("shell_height too small for floor + cap + tubesheets + active length.")
        self.lower_plenum = p.plenum_split * self.non_active       # floor top -> lower TS underside
        self.upper_plenum = self.non_active - self.lower_plenum    # upper TS top -> cap underside
        self.lower_plate_z0 = p.floor_thickness + self.lower_plenum
        self.lower_plate_z1 = self.lower_plate_z0 + p.plate_thickness
        self.upper_plate_z0 = self.lower_plate_z1 + p.active_tube_length    # active length between TS faces.  [U1]
        self.upper_plate_z1 = self.upper_plate_z0 + p.plate_thickness
        self.cav_top = self.upper_plate_z1 + self.upper_plenum
        self.total_height = self.cav_top + p.cap_thickness                  # = shell_height by construction
        self.lower_plate_r = (self.r1 - p.bowl_thickness, self.r2 + p.bowl_thickness)  # floating lower TS,
                                                                            # flush with the bowl skirt.  [U11, A10]
        self.upper_plate_r = (self.r1 - p.plate_embed, self.r2 + p.plate_embed)        # welded upper TS.  [U11]
        self.tube_length_total = (p.active_tube_length + 2.0 * p.plate_thickness
                                  + 2.0 * p.tube_protrusion)                # derived total tube length

    def _baffle_levels(self):
        """Baffles divide the active length into equal spaces close to baffle_pitch_target (p.75,
        64 cm): 385 / 6 = 64.17 cm, 5 plates, doughnut first.  [U5]"""
        p = self.p
        if p.first_baffle not in ("doughnut", "disc"):
            raise ValueError('first_baffle must be "doughnut" or "disc".')
        self.baffle_span = self.upper_plate_z0 - self.lower_plate_z1
        n_spaces = max(2, round(self.baffle_span / p.baffle_pitch_target))
        self.baffle_pitch = self.baffle_span / n_spaces
        self.n_baffles = n_spaces - 1
        other = "disc" if p.first_baffle == "doughnut" else "doughnut"
        self.baffle_z = [self.lower_plate_z1 + k * self.baffle_pitch
                         for k in range(1, self.n_baffles + 1)]
        self.baffle_types = [p.first_baffle if k % 2 == 0 else other for k in range(self.n_baffles)]

    def _enlarged_section(self):
        """Enlarged lower section: straight up to step_above_lowest_baffle above the lowest baffle
        (as drawn in F II.3-8 / F II.2-1), then a ruled loft at transition_angle.  [A9]"""
        p = self.p
        self.z_trans0 = self.baffle_z[0] + p.step_above_lowest_baffle       # derived base height
        alpha = math.radians(p.transition_angle)
        self.transition_height = self.base_offset * math.tan(alpha)
        self.z_trans1 = self.z_trans0 + self.transition_height
        self.wall_height = self.total_height - p.cap_thickness - self.z_trans1
        # inner (cavity) loft shifted down so the sloped wall keeps the wall thickness normal to it
        self.k_shift = p.wall_thickness * (1.0 - math.sin(alpha)) / math.cos(alpha)
        self.cav_zt0 = self.z_trans0 - self.k_shift
        self.cav_zt1 = self.z_trans1 - self.k_shift
        if self.cav_zt0 - p.floor_thickness <= 1e-3:
            raise ValueError("Enlarged section too low: cavity loft starts below the floor.")
        if self.cav_top - self.cav_zt1 <= p.cap_fillet_radius:
            raise ValueError("Upper section too short for the cap fillet.")
        if self.lower_plate_z1 >= self.cav_zt0:
            raise ValueError("Lower tubesheet must lie inside the enlarged section (return gap, p.73).")
        if self.upper_plate_z0 <= self.cav_zt1:
            raise ValueError("Upper tubesheet would sit in the transition loft.")

    def _inlets(self):
        p = self.p
        self.inlet_r = 0.5 * p.inlet_hole_d                              # p.73
        self.inlet_z = self.upper_plate_z0 - p.inlet_depth_below_ts      # centreline 30 cm under the TS.  [U8]
        self.inlet_z_lo = self.inlet_z - self.inlet_r
        self.inlet_z_hi = self.inlet_z + self.inlet_r
        self.hw_mid = self.half_w + 0.5 * p.wall_thickness               # openings centred on the mid-wall

        if p.n_inlet_holes < 2 or p.n_inlet_holes % 2:
            raise ValueError("n_inlet_holes must be an even number >= 2 (mirror symmetry).")
        if self.inlet_r >= self.half_w:
            raise ValueError("Inlet opening larger than the end-cap radius.")
        if self.inlet_z_lo <= self.cav_zt1 + 1.0:                        # 1 cm margin: model choice
            raise ValueError("Inlet openings reach the transition loft.")
        if self.inlet_z_hi >= self.upper_plate_z0 - 1.0:                 # 1 cm margin: model choice
            raise ValueError("Inlet openings reach the upper tubesheet.")

        # equally spaced along the mid-wall perimeter, first one half a pitch from the top centre.  [A8]
        self.inlet_perimeter = self.kidney_perimeter(self.hw_mid)
        self.inlet_pitch = self.inlet_perimeter / p.n_inlet_holes
        self.inlet_frames = [self.kidney_perimeter_point((k + 0.5) * self.inlet_pitch, self.hw_mid)
                             for k in range(p.n_inlet_holes)]
        f = self.inlet_frames
        min_dist = min(math.hypot(f[k][0] - f[k - 1][0], f[k][1] - f[k - 1][1])
                       for k in range(p.n_inlet_holes))
        self.inlet_lig = min_dist - p.inlet_hole_d
        if self.inlet_lig < p.inlet_lig_min:
            raise ValueError(f"Inlet ligament {self.inlet_lig:.1f} cm < {p.inlet_lig_min:.1f} cm.")
        if self.inlet_lig < p.inlet_lig_recommended:
            print(f"WARNING: inlet ligament {self.inlet_lig:.1f} cm is below the "
                  f"recommended {p.inlet_lig_recommended:.1f} cm.")
        self.inlet_sag = self.half_w - math.sqrt(self.half_w ** 2 - self.inlet_r ** 2)
        self.inlet_cutter_len = 2.0 * (p.wall_thickness + self.inlet_sag + p.eps)

    def _bowl(self):
        """Lower header (bowl) under the floating lower tubesheet. Not dimensioned in the PDF
        ("header manifold", p.75).  [A10]"""
        p = self.p
        self.bowl_r_outer = (self.r1 - p.bowl_thickness, self.r2 + p.bowl_thickness)
        self.bowl_r_inner = (self.r1, self.r2)
        self.bowl_z0 = p.floor_thickness + p.bowl_floor_gap
        self.bowl_z1 = self.lower_plate_z0
        self.bowl_depth = self.bowl_z1 - self.bowl_z0
        self.header_depth = self.bowl_depth - p.bowl_thickness          # inner depth of the lower header
        self.bowl_inner_fillet = p.bowl_fillet_radius - p.bowl_thickness
        if self.bowl_depth <= p.bowl_fillet_radius + 0.1:               # 0.1 cm margin: model choice
            raise ValueError("Bowl too shallow for its fillet.")
        if self.bowl_r_outer[0] <= self.cav_big[0] or self.bowl_r_outer[1] >= self.cav_big[1]:
            raise ValueError("Bowl skirt would touch the enlarged shell wall.")

    def _downcomer_outlet_exits(self):
        p = self.p
        # Downcomer: 40.6 x 1.27 cm pipe (T II.3-5) with an inner liner and a sealed gas gap.  [A3]
        self.dc_center = (0.0, self.r_mid)
        self.dc_r_out = 0.5 * p.downcomer_od                                  # pipe outer radius
        self.dc_pipe_r_in = self.dc_r_out - p.downcomer_thickness            # pipe inner radius
        self.dc_liner_r_out = self.dc_pipe_r_in - p.downcomer_gas_gap        # liner outer radius
        self.dc_r_in = self.dc_liner_r_out - p.downcomer_liner_thickness     # liner inner radius = flow bore
        if not (0.0 < self.dc_r_in < self.dc_liner_r_out < self.dc_pipe_r_in < self.dc_r_out):
            raise ValueError("Downcomer pipe / gas gap / liner radii are not nested.")
        self.dc_z_top = self.total_height + p.downcomer_protrusion           # truncated CFD inlet.  [A11]
        self.dc_z_bottom = self.lower_plate_z0 - p.downcomer_below_ts        # outlet in the lower header.  [A11]
        self.dc_seal_z1 = self.dc_z_bottom + p.downcomer_seal_thickness      # gas gap closed at the bottom
        self.downcomer_height = self.dc_z_top - self.dc_z_bottom
        self.bowl_floor_top = self.bowl_z0 + p.bowl_thickness
        if self.dc_z_bottom <= self.bowl_floor_top + 1.0:                    # 1 cm margin: model choice
            raise ValueError("Downcomer outlet would hit the bowl floor.")
        dc_curtain = 2.0 * math.pi * self.dc_r_in * (self.dc_z_bottom - self.bowl_floor_top)
        if dc_curtain < math.pi * self.dc_r_in ** 2:
            print(f"WARNING: downcomer outlet curtain {dc_curtain:.0f} cm^2 is smaller than its bore "
                  f"{math.pi * self.dc_r_in ** 2:.0f} cm^2 (deepen the header or reduce downcomer_below_ts).")

        # Outlet riser (annular, concentric with the downcomer): 55.9 x 1.27 cm (T II.3-5).
        self.out_r_out = 0.5 * p.outlet_od
        self.out_r_in = self.out_r_out - p.outlet_thickness
        self.out_z0 = self.cav_top
        self.out_z1 = self.dc_z_top
        self.out_len = self.out_z1 - self.out_z0
        self.open_z0 = self.cav_top - p.cap_fillet_radius - p.eps
        self.open_z1 = self.out_z1 + p.eps
        if self.out_r_in <= self.dc_r_out:
            raise ValueError("Outlet ID must be larger than the downcomer OD.")
        if self.r_mid - self.out_r_in <= self.r1 or self.r_mid + self.out_r_in >= self.r2:
            raise ValueError("Outlet bore would breach the shell walls.")
        if self.open_z0 <= self.upper_plate_z1:
            raise ValueError("Top-plate opening would cut into the upper plate.")

        # Exit nozzles: 36 cm bore (p.73), under the end-cap centres (F II.3-8).  [A4, U10]
        self.exit_r_in = 0.5 * p.exit_id
        self.exit_r_out = self.exit_r_in + p.exit_thickness
        self.exit_centers = [(self.cap_a[0], self.cap_a[1]), (-self.cap_a[0], self.cap_a[1])]
        self.exit_z_bottom = -p.exit_protrusion
        if self.exit_r_out >= self.half_w + self.base_offset - p.fillet_radius:
            raise ValueError("Exit nozzle does not fit inside the enlarged end cap.")
        if 2.0 * math.pi * self.exit_r_in * p.bowl_floor_gap < math.pi * self.exit_r_in ** 2:
            print("WARNING: the curtain under the bowl is smaller than each exit-nozzle bore "
                  "(bowl_floor_gap < exit_id / 4), which throttles the nozzles.  [A10]")

    def _min_clearance(self, pts):
        if not pts:
            return -1.0
        cx, cy = self.dc_center
        return min(min(self.max_center_dist - self.dist_to_centerline(x, y),
                       math.hypot(x - cx, y - cy) - self.min_dc_dist)
                   for x, y in pts)

    def _tubes(self):
        p = self.p
        self.tube_ro = 0.5 * p.tube_od
        self.tube_ri = self.tube_ro - p.tube_thickness
        self.row_pitch = p.tube_pitch * SQRT3 / 2.0
        self.max_center_dist = self.half_w - self.tube_ro - self.lig_wall   # solved clearance [U3, A7]
        self.min_dc_dist = self.dc_r_out + self.tube_ro + p.lig_dc
        if self.lig_wall <= 0.0:                    # guards the manual modes (solver range starts > 0)
            raise ValueError("Tube-to-shell clearance must be positive.")
        if self.max_center_dist < 0:
            raise ValueError("Tube OD + ligament does not fit in the channel width.")

        rotations, x_offsets, y_offsets = lattice_offsets(p)
        best_pts, best_key, best_rot = [], (-1, -1e9), 0.0   # search sentinels; model choice
        for rot in rotations:
            for x0 in x_offsets:
                for y0 in y_offsets:
                    pts = lattice_points(p, self.theta, self.half_w, self.lig_wall, x0, y0, rot)
                    key = (len(pts), self._min_clearance(pts))
                    if key > best_key:
                        best_key, best_pts, best_rot = key, pts, rot
        if not best_pts:
            raise ValueError("No tube fits: reduce ligaments or tube OD.")
        self.tube_centers, self.best_key, self.best_rot = best_pts, best_key, best_rot
        if p.target_n_tubes is not None and len(best_pts) != p.target_n_tubes:
            print(f"WARNING: bundle has {len(best_pts)} tubes, target was {p.target_n_tubes}.")

        self.tube_z0 = self.lower_plate_z0 - p.tube_protrusion
        self.tube_z1 = self.upper_plate_z1 + p.tube_protrusion
        self.tube_len = self.tube_z1 - self.tube_z0

    def _flow_holes(self):
        """Flow holes at the triangle centroids, 2 per unit cell (F II.3-10).  [U6]"""
        p = self.p
        if p.tube_baffle_fit not in ("clearance", "contact"):
            raise ValueError('tube_baffle_fit must be "clearance" or "contact".')
        self.tube_hole_r = (0.5 * (p.tube_od + p.baffle_tube_clearance)
                            if p.tube_baffle_fit == "clearance" else self.tube_ro)
        self.drill_tube_holes = not (p.fuse_baffles and p.tube_baffle_fit == "contact")
        self.baffle_embed = 0.5 * p.wall_thickness if p.fuse_baffles else 0.0
        self.dc_cut_r = ((self.dc_r_out - 0.5 * p.downcomer_thickness)
                         if p.fuse_baffles else self.dc_r_out)

        self.cent_dist = p.tube_pitch / SQRT3              # tube centre -> triangle centroid
        self.flow_r = 0.5 * p.flow_hole_d
        self.lig_tube_flow = self.cent_dist - self.tube_hole_r - self.flow_r
        self.lig_flow_flow = self.cent_dist - 2.0 * self.flow_r
        if (self.lig_tube_flow < p.flow_lig_min - 1e-9
                or self.lig_flow_flow < p.flow_lig_min - 1e-9):
            d_max = 2.0 * (self.cent_dist - self.tube_hole_r - p.flow_lig_min)
            raise ValueError(f"Flow holes too large: ligament {self.lig_tube_flow * 10:.2f} mm "
                             f"(max diameter {d_max * 10:.2f} mm).")

        cand = {}
        for (x, y) in self.tube_centers:
            for k in range(6):
                a = math.radians(self.best_rot + 30.0 + 60.0 * k)
                cx, cy = x + self.cent_dist * math.cos(a), y + self.cent_dist * math.sin(a)
                cand[(round(cx * 1000), round(cy * 1000))] = (cx, cy)
        self.flow_candidates = list(cand.values())

        # porosity = open area / free axial area of a unit cell (cell minus tube); the definition of
        # the ABR-1000 table (OSTI 1349893) "open flow area / total axial flow area".  [U6]
        self.cell = p.tube_pitch ** 2 * SQRT3 / 2.0
        self.free = self.cell - math.pi * self.tube_ro ** 2
        self.annulus = math.pi * (self.tube_hole_r ** 2 - self.tube_ro ** 2)
        self.open_per_cell = 2.0 * math.pi * self.flow_r ** 2 + self.annulus
        self.porosity = self.open_per_cell / self.free

    def _baffles(self):
        p = self.p
        self.top_baffle_top = self.baffle_z[-1] + 0.5 * p.baffle_thickness
        if self.top_baffle_top >= self.inlet_z_lo:
            raise ValueError(f"Top baffle (top z = {self.top_baffle_top:.1f} cm) crosses "
                             f"the inlet openings.")
        if self.baffle_types[-1] != "doughnut":
            print("WARNING: the top baffle is a disc; F II.3-8 / F II.2-1 show a doughnut.")

        a_dc = math.pi * self.dc_r_out ** 2
        self.w_window = w = self.window_half_width()       # same for all plates [A5]
        self.baffles = []
        for idx, (zc, kind) in enumerate(zip(self.baffle_z, self.baffle_types), 1):
            z0 = zc - 0.5 * p.baffle_thickness
            hw_cav = self.cavity_half_width(z0, z0 + p.baffle_thickness)   # doughnut outer extent
            tubes, flows = self.baffle_hole_sets(kind, w, hw_cav)
            a_tot = self.kidney_area(self.r_mid - hw_cav, self.r_mid + hw_cav)
            a_in = self.kidney_area(self.r_mid - w, self.r_mid + w)
            a_dc_in = self.dc_area_in_band(w)
            if kind == "doughnut":
                wg, wn = a_in, a_in - a_dc_in
            else:
                wg, wn = a_tot - a_in, (a_tot - a_in) - (a_dc - a_dc_in)
            self.baffles.append(BaffleSpec(idx, zc, z0, kind, hw_cav, w,
                                           len(tubes), len(flows), wg, wn, a_tot))
        if self.baffles[0].hw_cav <= self.half_w:
            print("WARNING: the lowest baffle is not inside the enlarged section (F II.3-8 / F II.2-1).")

    def _fit_checks(self):
        """The shell must fit inside the reactor vessel (vessel radius 278.5 cm, p.277).  [U2]"""
        p = self.p
        self.r_outer_max = self.outer_big[1]       # outermost point of the enlarged section
        if self.r_outer_max >= p.vessel_inner_radius:
            raise ValueError(f"IHX (outer radius {self.r_outer_max:.1f} cm) does not fit inside "
                             f"the vessel (inner radius {p.vessel_inner_radius} cm).")

    # ------------------------------------------------------------------ report
    def report_lines(self):
        """Pure-number design report (no CAD)."""
        p = self.p
        n_t = len(self.tube_centers)
        A_ht = n_t * math.pi * p.tube_od * p.active_tube_length / 1e4
        L = [self.planform_msg,
             f"Kidney: r_mid {self.r_mid:.2f} cm, half-angle {self.theta} deg, cavity half-width "
             f"{self.half_w:.4f} cm -> cavity arcs r1/r2 = {self.r1:.2f}/{self.r2:.2f} cm; tube-to-shell "
             f"clearance {self.lig_wall:.4f} cm",
             f"  cavity area {self.kidney_area(self.r1, self.r2) / 1e4:.3f} m2 (minus downcomer "
             f"{(self.kidney_area(self.r1, self.r2) - math.pi * self.dc_r_out ** 2) / 1e4:.3f} m2), "
             f"outer area {self.kidney_area(*self.outer_small) / 1e4:.3f} m2, outer perimeter "
             f"{self.kidney_perimeter(self.half_w + p.wall_thickness) / 100:.2f} m",
             f"  vessel fit: outermost radius {self.r_outer_max:.1f} cm vs vessel inner radius "
             f"{p.vessel_inner_radius} cm (clearance {p.vessel_inner_radius - self.r_outer_max:.1f} cm)",
             f"Tube bundle: {n_t} tubes, OD {p.tube_od} cm, pitch {p.tube_pitch} cm, active length "
             f"{p.active_tube_length:.1f} cm, total {self.tube_len:.1f} cm, heat-transfer area "
             f"{A_ht:.1f} m2, min extra clearance {self.best_key[1]:.3f} cm",
             f"Vertical stack: shell height {self.total_height:.1f} cm = floor {p.floor_thickness} + "
             f"lower plenum {self.lower_plenum:.2f} + TS {p.plate_thickness} + active "
             f"{p.active_tube_length} + TS {p.plate_thickness} + upper plenum {self.upper_plenum:.2f} + "
             f"cap {p.cap_thickness}",
             f"Lower plate: z = {self.lower_plate_z0:.2f} -> {self.lower_plate_z1:.2f} cm, radii "
             f"{self.lower_plate_r[0]:.2f} -> {self.lower_plate_r[1]:.2f} cm",
             f"Upper plate: z = {self.upper_plate_z0:.2f} -> {self.upper_plate_z1:.2f} cm, radii "
             f"{self.upper_plate_r[0]:.2f} -> {self.upper_plate_r[1]:.2f} cm",
             f"Enlarged section: outer radii {self.outer_big[0]:.2f} -> {self.outer_big[1]:.2f} cm, "
             f"z = 0 -> {self.z_trans0:.2f} cm; loft ({p.transition_angle:.0f} deg) to "
             f"{self.z_trans1:.2f} cm (cavity {self.cav_zt0:.2f} -> {self.cav_zt1:.2f} cm)",
             f"Upper section: z = {self.z_trans1:.2f} -> {self.total_height:.2f} cm"]

        top = self.baffles[-1]
        A_inlet = p.n_inlet_holes * math.pi * self.inlet_r ** 2
        A_bundle_free = (self.kidney_area(self.r1, self.r2) - math.pi * self.dc_r_out ** 2
                         - n_t * math.pi * self.tube_ro ** 2)
        A_win_free = top.win_net - (n_t - top.n_tube) * math.pi * self.tube_ro ** 2
        L += [f"Primary inlet openings: {p.n_inlet_holes} x D{p.inlet_hole_d:.1f} cm, centreline "
              f"z = {self.inlet_z:.2f} cm ({p.inlet_depth_below_ts} cm below the upper TS), pitch "
              f"{self.inlet_pitch:.1f} cm along the mid-wall, min ligament {self.inlet_lig:.1f} cm, "
              f"clearance to top baffle {self.inlet_z_lo - self.top_baffle_top:.1f} cm",
              f"  total opening area {A_inlet:.0f} cm^2 = {A_inlet / A_win_free:.2f} x top-baffle "
              f"window free area ({A_win_free:.0f} cm^2), {A_inlet / A_bundle_free:.2f} x bundle "
              f"axial free area ({A_bundle_free:.0f} cm^2)"]
        if p.primary_m_dot is not None:
            q = p.primary_m_dot / p.rho_primary
            v_in, v_win, v_bun = (q / (A * 1e-4) for A in (A_inlet, A_win_free, A_bundle_free))
            dp_in = p.k_inlet * p.rho_primary * v_in ** 2 / 2.0
            L += [f"  m_dot {p.primary_m_dot:.0f} kg/s: v_openings {v_in:.2f} m/s (loss "
                  f"{dp_in / 1000:.2f} kPa at K = {p.k_inlet}), v_window {v_win:.2f} m/s, "
                  f"v_bundle {v_bun:.2f} m/s"]

        basis = ("50 % of the bundle-cavity net area (equal net windows), same w for all plates"
                 if p.equalize_net_windows else f"{p.baffle_coverage:.0%} of the bundle-cavity gross area")
        L += [f"Baffles: {self.n_baffles} plates, pitch {self.baffle_pitch:.2f} cm (target "
              f"{p.baffle_pitch_target:.1f}), thickness {p.baffle_thickness:.2f} cm, cut {basis}",
              f"  tube fit {p.tube_baffle_fit} (holes {2 * self.tube_hole_r:.3f} cm), flow holes "
              f"D{p.flow_hole_d * 10:.2f} mm, ligaments {self.lig_tube_flow * 10:.3f} mm "
              f"(tube-flow) / {self.lig_flow_flow * 10:.3f} mm (flow-flow)",
              f"  disc/doughnut boundary w = {self.w_window:.2f} cm vs downcomer radius "
              f"{self.dc_r_out:.2f} cm (difference {10 * (self.w_window - self.dc_r_out):.1f} mm: disc "
              f"crescents / doughnut slits next to the downcomer, [A14])",
              f"  porosity: {100 * self.porosity:.1f} % of free flow area "
              f"({100 * self.open_per_cell / self.cell:.1f} % of total cell area)"]
        for b in self.baffles:
            L.append(f"  #{b.index}: z = {b.z:7.2f} cm, {b.kind:8s}, w = {b.w:.2f} cm, window "
                     f"{b.win_gross:.0f} gross / {b.win_net:.0f} net of {b.a_tot:.0f} cm^2, "
                     f"{b.n_tube} tubes through, {b.n_flow} flow holes"
                     + (" (enlarged section)" if b.hw_cav > self.half_w else ""))

        side_gap = self.bowl_r_outer[0] - self.cav_big[0]
        side_gap_area = self.kidney_area(*self.cav_big) - self.kidney_area(*self.bowl_r_outer)
        dc_bore = math.pi * self.dc_r_in ** 2
        dc_curtain = 2.0 * math.pi * self.dc_r_in * (self.dc_z_bottom - self.bowl_floor_top)
        exit_curtain = 2.0 * math.pi * self.exit_r_in * p.bowl_floor_gap
        exit_bore = math.pi * self.exit_r_in ** 2
        out_area = math.pi * (self.out_r_in ** 2 - self.dc_r_out ** 2)
        tube_area = n_t * math.pi * self.tube_ri ** 2
        L += [f"Return gap: {side_gap:.2f} cm between lower TS / bowl skirt and enlarged shell "
              f"(area {side_gap_area:.0f} cm^2)",
              f"Lower header (bowl): z = {self.bowl_z0:.2f} -> {self.bowl_z1:.2f} cm, inner depth "
              f"{self.header_depth:.2f} cm, {p.bowl_floor_gap} cm above the floor",
              f"Downcomer: axis (0, {self.dc_center[1]:.2f}), pipe OD {2 * self.dc_r_out:.2f} x "
              f"{p.downcomer_thickness} cm, gas gap {p.downcomer_gas_gap} cm, liner "
              f"{p.downcomer_liner_thickness} cm, bore D {2 * self.dc_r_in:.2f} cm "
              f"({dc_bore:.0f} cm^2); z = {self.dc_z_bottom:.2f} -> {self.dc_z_top:.2f} cm "
              f"(outlet {p.downcomer_below_ts} cm below the lower TS), outlet curtain "
              f"{dc_curtain:.0f} cm^2",
              f"Outlet annulus: riser ID {2 * self.out_r_in:.2f} cm, flow area {out_area:.1f} cm^2",
              f"Exit nozzles at " + ", ".join(f"({x:.1f}, {y:.1f})" for x, y in self.exit_centers)
              + f" cm, bore D {2 * self.exit_r_in:.1f} cm ({exit_bore:.0f} cm^2 each), curtain under "
              f"the bowl {exit_curtain:.0f} cm^2 ({100 * exit_curtain / exit_bore:.0f} % of bore)"]
        if p.secondary_m_dot is not None and p.primary_m_dot is not None:
            qs, qp = p.secondary_m_dot / p.rho_secondary, p.primary_m_dot / p.rho_primary
            L += [f"Velocities: downcomer bore {qs / (dc_bore * 1e-4):.2f} m/s, tubes "
                  f"{qs / (tube_area * 1e-4):.2f} m/s, riser annulus {qs / (out_area * 1e-4):.2f} m/s, "
                  f"return gap {qp / (side_gap_area * 1e-4):.2f} m/s, exit nozzles "
                  f"{qp / (2 * exit_bore * 1e-4):.2f} m/s"]
        if p.print_tube_list:
            for k, (x, y) in enumerate(sorted(self.tube_centers, key=lambda t: (t[1], t[0]))):
                L.append(f"  tube {k:4d}: x = {x:8.2f}, y = {y:8.2f} cm")
        return L


@lru_cache(maxsize=1)
def get_design() -> Design:
    """Build (once per process) and return the design derived from parameters."""
    return Design(P)


if __name__ == "__main__":
    print("\n".join(get_design().report_lines()))
