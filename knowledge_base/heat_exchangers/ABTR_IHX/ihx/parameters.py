"""Single source of truth for all IHX input parameters (lengths in cm, angles in degrees).

Pure Python: importing this module never builds geometry and never runs a solver. Derived
quantities are computed in ``ihx.design``.

SOURCE ANNOTATIONS
------------------
Every value below carries a comment saying where it comes from.
  p.N        = PDF page N of ref/ANL-ABR-1.pdf (Chang et al., "Advanced Burner Test Reactor
               Preconceptual Design Report", ANL-ABR-1, OSTI 946035). Printed page = N - 7.
  T II.3-5   = Table II.3-5 "Intermediate Heat Exchanger Design Parameters", p.73.
  F II.3-8   = Fig. II.3-8 "Intermediate Heat Exchanger Design", p.72 (schematic, labelled).
  F II.2-1   = Fig. II.2-1 "Vertical View of Primary System", p.50 (to scale, 4.377 cm/pt).
  F II.2-2   = Fig. II.2-2 "Plan View of the Primary System", p.51 (to scale, 3.2096 cm/pt).
               The scale is set by the vessel inner radius 278.5 cm and checked by the core barrel
               (radius 120 cm, wall 2.54 cm), both p.277 / Fig. III.5-1. The 1.9 cm shell lines
               agree. The plug label "D 3.48 m (10')" is self-contradictory and is not used. The
               partial circles at each kidney centre (27.0 / 38.2 / 46.1 cm) are not used.
  F II.3-10  = Fig. II.3-10 "Plan View of Orifice Baffle Plate Design", p.75.
  Sec. III.2 = "IHX and DRACS Sizing Calculations", pp.220-222.
  OSTI nnnn  = supporting report, copy in review/refs/OSTI_nnnn.pdf.
  [Un] / [An] = item n under "Unclear parameters" / "Assumptions" in
               review/ihx_parameters_and_assumptions.txt, which explains the choice in full.
  "model choice" = numerical or CAD setting that has no physical counterpart in the PDF.
"""

# ---------------------------------------------------------------------------
# Kidney planform (top view). The shell is a constant-width bent slot: two arcs concentric
# with the reactor vessel axis (= model origin), closed by semicircular end caps.  [U2]
# ---------------------------------------------------------------------------
kidney_r_mid = 225.0       # mid-line radius of the kidney about the vessel axis = downcomer axis.
                           # F II.2-2 (p.51): end-cap / downcomer centres at R = 225.3 cm;
                           # F II.2-1 (p.50): IHX axis 224.8 cm from the vessel axis; mean 225.0.  [U2]
theta = 23.555             # half-angle between the end-cap centres [deg]. F II.2-2: cap centres
                           # at 6.48 and 53.59 deg (47.11 deg apart). F II.3-8 top view: 23.4 deg.  [U2]
half_width = 34.55         # cavity (shell inner) half-width. F II.2-2: end-cap circles of the shell
                           # inner line, r = 10.74-10.79 pt = 34.5-34.6 cm.  [U2, U3]
solve_for = "lig_wall"     # what absorbs the exact tube count: "lig_wall" keeps the whole drawn
                           # envelope and solves the tube-to-shell clearance; "half_width" / "theta"
                           # solve that dimension instead; None uses everything as given.  [U3]
lig_wall_search = (0.05, 2.0)      # bracket for the clearance solver [cm]; model choice
half_width_search = (33.0, 35.5)   # bracket for the half-width solver [cm]; model choice
theta_search = (21.0, 26.0)        # bracket for the theta solver [deg]; model choice
target_n_tubes = 3300      # T II.3-5 "Number of tubes 3300"; Sec. III.2 p.222 "~3300 tubes". The
                           # 634 m2 heat-transfer area and 1.42 m2 tube-sheet area (T II.3-5) match it
                           # within rounding (3297 and 3297 tubes).  [U4]
vessel_inner_radius = 278.5  # Sec. III.5 p.277 "radius ... 278.5 cm" (p.51: ID 18.3 ft). Used
                             # only to check that the shell fits inside the vessel.  [U2]

# ---------------------------------------------------------------------------
# Shell
# ---------------------------------------------------------------------------
wall_thickness = 1.9       # T II.3-5 "Shell thickness 19 mm"
floor_thickness = 1.9      # = shell thickness; not given separately.  [A12]
cap_thickness = 1.9        # = shell thickness; not given separately.  [A12]
fillet_radius = 5.0        # floor/wall and bowl fillets; not in the PDF.  [A12]
cap_fillet_radius = 12.0   # top-corner fillet; F II.3-8 / F II.2-1 show rounded top corners
                           # (~15-20 cm); not dimensioned.  [A12]
shell_height = 484.0       # T II.3-5 "Shell height 4.84 m" (floor underside to cap top). F II.2-1
                           # dimensions 4.46 m instead; why 4.84 m was chosen: [A1]
plenum_split = 0.5         # fraction of the non-active height given to the lower plenum
                           # (equal split -> 40.1 cm each with 4.84 m).  [A2]

# ---------------------------------------------------------------------------
# Tube bundle
# ---------------------------------------------------------------------------
tube_pitch = 2.23          # T II.3-5 "Tube pitch 2.23 cm"; F II.3-8 "2.23 cm Triangular Pitch"
tube_od = 1.59             # T II.3-5 "Tube outer diameter 1.59cm"; F II.3-8
tube_thickness = 0.0889    # T II.3-5 "Tube wall thickness 0.889 mm"
active_tube_length = 385.0 # T II.3-5 "Active Tube Length 3.85 m" = distance between the tubesheet
                           # inner faces (Sec. III.2 p.222). Check: 3300 x pi x 1.59 cm x 3.85 m =
                           # 634.6 m2, the T II.3-5 heat-transfer area (634 m2) within rounding.
                           # Total tube length is derived.  [U1]
tube_protrusion = 0.0      # tube ends flush with the outer tubesheet faces; not in PDF.  [A13]
lig_wall = 0.15            # min gap tube OD -> shell/bowl inner wall; not in PDF. Used only when
                           # solve_for != "lig_wall" (by default it is solved, ~0.8 cm).  [A7, U3]
lig_dc = 0.3               # min gap tube OD -> downcomer OD; not in PDF.  [A7]
symmetric_bundle = True    # lattice mirror-symmetric about the YZ plane.  [A7]
n_scan = 40                # lattice offset scan resolution; model choice
print_tube_list = False    # print every tube centre in the design report; model choice

# ---------------------------------------------------------------------------
# Tubesheets
# ---------------------------------------------------------------------------
plate_thickness = 7.5              # T II.3-5 "Tube sheet - thickness 75 mm"; F II.3-8 "7.5 cm Thick"
plate_embed = 0.5 * wall_thickness # upper tubesheet overlaps half the wall: "upper tube sheet is
                                   # welded to the shroud" (pp.75-76); CAD overlap.  [U11]
# The plenum heights (floor top -> lower tubesheet, upper tubesheet -> cap underside) are derived
# in design.py from shell_height, active_tube_length, plate_thickness, floor/cap thickness and
# plenum_split.  [A1, A2]

# ---------------------------------------------------------------------------
# Enlarged lower section (forms the return gap around the floating lower tubesheet)
# ---------------------------------------------------------------------------
return_gap = 5.0                   # radial gap per side between the floating lower tubesheet / bowl skirt
                                   # and the enlarged shell. p.73 "vents through a 10 cm wide gap around
                                   # the lower tube sheet"; F II.3-8 "Shell Side Annular Return Gap
                                   # (10 cm)". The 10 cm is read as the width summed across both sides
                                   # (5 cm per side), not 10 cm radial:
                                   #  - FASTER (ANL, OSTI 1345032) keeps this sentence but edits its nozzle
                                   #    details; its table gives shell OD main/max 1.038/1.145 m, i.e. only
                                   #    10.7 cm wider in total (~5.35 cm per side). The model's widening is
                                   #    5 + 1.9 (bowl skirt) = 6.9 cm per side, the upper end of what FASTER
                                   #    supports (a strict reading gives a ~3.4 cm gap);
                                   #  - all three ABTR drawings show only a small enlargement (~2.5 cm per
                                   #    side), far from the ~12 cm a 10 cm radial gap needs;
                                   #  - fit: the base (half-width 43.35 cm) stays ~2 cm inside the contour
                                   #    drawn around the kidney in F II.2-2 (inner line 45.4 cm, outer line
                                   #    47.4 cm) and ~10 cm from the vessel wall. 10 cm radial (48.35 cm)
                                   #    would sit ~3 cm outside its inner line (~1 cm outside its outer line)
                                   #    and 5.2 cm from the vessel.
                                   # Cost: ~2.4 m/s through the gap (+~1.9 kPa vs 10 cm). Owner decision
                                   # after review round 2 (2026-12-17). Alternative: 10.0.  [A16]
step_above_lowest_baffle = 22.0    # height of the enlargement step above the lowest baffle
                                   # mid-plane. F II.2-1 and F II.3-8 both draw it ~22 cm above
                                   # the lowest baffle. base_height is derived from it.  [A9]
transition_angle = 60.0            # slope of the enlargement step from horizontal [deg]. F II.3-8 /
                                   # F II.2-1 draw ~59-62 deg (= 30 deg half-apex).  [A9]

# ---------------------------------------------------------------------------
# Lower header ("bowl"): secondary inlet header under the floating lower tubesheet
# ---------------------------------------------------------------------------
bowl_thickness = wall_thickness    # = shell thickness; not given.  [A10]
bowl_floor_gap = 10.0              # bowl underside -> floor top. Not in PDF; >= exit_id/4 = 9 cm
                                   # so the inflow curtain under the bowl (2 pi r h) is not
                                   # smaller than the nozzle bore.  [A10]
bowl_fillet_radius = fillet_radius # outer fillet (inner = outer - thickness).  [A12]

# ---------------------------------------------------------------------------
# Downcomer (double walled), outlet riser, exit nozzles
# ---------------------------------------------------------------------------
downcomer_od = 40.6                # T II.3-5 "Downcomer piping - OD 40.6 cm"; F II.3-8 "40.6 cm OD
                                   # Downcomer"; p.83 IHTS piping "40.6 cm OD ... (16 inch Schedule
                                   # 30)". Text p.75 says "44.6 cm"; why 40.6 was chosen: [A3]
downcomer_thickness = 1.27         # T II.3-5 "Downcomer piping - thickness 12.7 mm"; p.83
downcomer_liner_thickness = 0.32   # inner liner wall (1/8 in). p.75: "double walled with an annular
                                   # gap for thermal insulation"; liner size not given.  [A3]
downcomer_gas_gap = 0.35           # sealed argon gap between liner and pipe. PRISM gas-filled annulus
                                   # (OSTI 10133164 p.177); EBR-II 17.5 mm argon gap (OSTI 5475203).
                                   # 3.5 mm keeps the bore velocity below 7 m/s at 850 kg/m3 (p.83
                                   # rule, p.220 density); argon insulates at any width >= ~3 mm.  [A3]
downcomer_seal_thickness = 1.27    # ring closing the gas gap at the downcomer outlet; model choice.  [A3]
downcomer_below_ts = 4.5           # downcomer end below the lower-tubesheet underside: F II.3-8
                                   # ~4.5 cm, F II.2-1 ~4.2 cm.  [A11]
downcomer_protrusion = 20.0        # downcomer length above the cap (CFD inlet stub). The real pipe
                                   # runs to the vessel head: T II.3-5 "10.8 m".  [A11]

outlet_od = 55.9                   # T II.3-5 "Outlet piping - OD 55.9 cm"; F II.3-8 "55.9 cm OD
                                   # Annular Riser"; p.75
outlet_thickness = 1.27            # T II.3-5 "Outlet piping - thickness 12.7 mm"

exit_id = 36.0                     # p.73 "two parallel 36 cm diameter exit nozzles"; F II.3-8 "Shell
                                   # Side Exit Nozzles (36 cm)". Read as the flow diameter.  [A4]
exit_thickness = 1.9               # nozzle wall = shell thickness; not given.  [A12]
exit_protrusion = 20.0             # nozzle length below the floor: F II.3-8 ~20 cm, F II.2-1
                                   # ~21 cm. Positions (under the end-cap centres): [U10]

# ---------------------------------------------------------------------------
# Primary inlet openings (single row in the upper shell)
# ---------------------------------------------------------------------------
n_inlet_holes = 16                 # count not in the PDF ("a series of", p.73). 16 keeps the inlet
                                   # loss ~1.4 kPa with >= D/2 ligaments. Must be even.  [A8]
inlet_hole_d = 20.0                # p.73 "20 cm diameter circular openings"; F II.3-8 "(20 cm Diameter)"
inlet_depth_below_ts = 30.0        # p.73 "approximately 30 cm below the upper tube sheet", taken
                                   # from the tubesheet underside to the opening centreline.  [U8]
inlet_lig_min = 5.0                # hard minimum ligament between openings (error below); model choice
inlet_lig_recommended = 0.5 * inlet_hole_d   # warning below D/2; model choice.  [A8]
primary_m_dot = 628.0              # T II.3-5 "Primary sodium mass flowrate 628 kg/s" (report checks)
secondary_m_dot = 628.0            # T II.3-5 "Secondary side sodium mass flowrate 628 kg/s" (report checks)
rho_primary = 850.0                # Sec. III.2 p.220 "sodium density ~ 850 kg/m3" (report checks).  [U12]
rho_secondary = 850.0              # same source, used for both streams (report checks).  [U12]
k_inlet = 1.5                      # loss coefficient of one inlet opening (report checks). The PDF gives
                                   # none; 1.5 is BORROWED from Sec. III.2 p.221 "orifice hole form loss
                                   # coefficient ~ 1.5", which is for the baffle holes.  [U12]

# ---------------------------------------------------------------------------
# Disc-and-doughnut baffles
# ---------------------------------------------------------------------------
baffle_pitch_target = 64.0         # p.75 "uniformly spaced at 64 cm intervals"; the model divides the
                                   # active length evenly -> 6 spaces of 64.17 cm, 5 baffles.  [U5]
baffle_thickness = 0.64            # p.75 "made from 6.4 mm steel plate"
baffle_coverage = 0.5              # p.75 "occlude 50 % of the vertical flow path"; F II.3-8 "50 % Cut".
                                   # Used only if equalize_net_windows = False (net mode is 50/50).
equalize_net_windows = True        # True: the 50 % applies to the net flow area (cavity minus
                                   # downcomer), so each plate blocks half the vertical flow path.  [A5]
first_baffle = "doughnut"          # lowest plate. With 5 plates the top one is a doughnut too, as drawn
                                   # in F II.3-8 (end view) and F II.2-1.  [U5]
fuse_baffles = False               # solid model: False = baffles as separate bodies; model choice
baffle_tube_clearance = 0.04       # diametral tube-hole clearance if tube_baffle_fit = "clearance" (TEMA
                                   # 1/64 in, OSTI 5535022); unused with "contact".  [A6]
tube_baffle_fit = "contact"        # tube holes = tube OD (no leakage path); PDF silent.  [A6]
flow_hole_d = 0.812                # 8.12 mm flow holes, 2 per tube at the triangle centroids (F II.3-10).
                                   # 8.12 mm is ANL's own value for this lattice: ABR-1000 IHX table
                                   # (OSTI 1349893, PDF p.103) "8.12 mm", "2 per tube", "45%". Gives
                                   # 44.6 % open area vs p.75 "45 % equivalent porosity".  [U6]
flow_lig_min = 0.08                # minimum ligament allowed by the design check (8.12 mm holes leave
                                   # 0.865 mm to the tube hole); model choice.  [U6]
make_baffle_holes = True           # solid model: False = plain baffles (fast); model choice

# ---------------------------------------------------------------------------
# Fluid domains
# ---------------------------------------------------------------------------
fluid_baffle_overlap = 0.5 * wall_thickness   # doughnut cutting tools reach into the wall for robust
                                              # booleans; model choice
fluid_include_flow_holes = True               # False = plain baffles in the primary fluid (faster);
                                              # model choice

# ---------------------------------------------------------------------------
# CAD numerics and output (no physical meaning)
# ---------------------------------------------------------------------------
step_unit = "CM"               # unit written in the STEP files; must match the modelling unit
eps = 0.5                      # overlap used for robust booleans; model choice
output_dir = "."               # model choice
solid_step = "ihx_solid.step"                   # output file name; model choice
secondary_step = "ihx_secondary_fluid.step"     # output file name; model choice
primary_step = "ihx_primary_fluid.step"         # output file name; model choice
