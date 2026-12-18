"""Inputs of the ABTR IHX model.

Every value the model uses is set here. Its comment says what it is and how the value is known:
a reference to the source document, an assumption (and why), or a derivation. Where a value
needed judgment, the discussion sits in a comment block directly above it. build_ihx.py reads
this file (as ``p``) and derives everything else. Lengths are in cm, angles in degrees.

Source document
  ANL-ABR-1 (ANL-AFCI-173): Y. I. Chang et al., "Advanced Burner Test Reactor Preconceptual
  Design Report", Argonne National Laboratory, 2006. OSTI 946035,
  https://www.osti.gov/biblio/946035. Main IHX sources: Table II.3-5 (p.73), Fig. II.3-8
  (p.72), Sec. II.3.3 text (pp.71-77), Fig. II.3-10 (p.75), Sec. III.2 (pp.220-222),
  Fig. II.2-1 (p.50), Fig. II.2-2 (p.51).

Citations used below
  p.N         PDF page N of ANL-ABR-1 (printed page = N - 7)
  T II.3-5    Table II.3-5 "Intermediate Heat Exchanger Design Parameters", p.73
  F II.3-8    Fig. II.3-8 "Intermediate Heat Exchanger Design", p.72 (schematic, labelled)
  F II.2-1    Fig. II.2-1 "Vertical View of Primary System", p.50 (to scale)
  F II.2-2    Fig. II.2-2 "Plan View of the Primary System", p.51 (to scale)
  F II.3-10   Fig. II.3-10 "Plan View of Orifice Baffle Plate Design", p.75
  Sec. III.2  "IHX and DRACS Sizing Calculations", pp.220-222
  OSTI nnnn   supporting report, https://www.osti.gov/biblio/nnnn

How values were measured on the drawings
  F II.2-2 and F II.2-1 are vector drawings drawn to scale; coordinates were extracted from the
  PDF vector paths.
  * F II.2-2 (plan view): 3.2096 cm/pt, set by the vessel INNER circle being 278.5 cm (p.277;
    Fig. III.5-1). Checks at that scale: core barrel 119.9 cm radius and 2.55 cm wall (p.277:
    120 cm and 2.54 cm); vessel wall 5.1 cm (p.51: ~2 in); IHX shell lines 1.89-1.94 cm apart
    (T II.3-5: 19 mm). Each kidney centre also has partial circles (a full 27.0 cm circle, a
    38.2 cm half arc and a ~245 deg arc of 46.1 cm); they are not used for scaling, and the
    38.2 cm arc matches the downcomer ID only weakly. The plug label "D 3.48 m (10')" contradicts
    itself and is not used; using it, as v0.2.0 did, makes every dimension ~2 % small.
  * F II.2-1 (vertical view): 4.377 cm/pt. Its 13.42 m, 10.16 m and 4.46 m dimensions agree
    within 0.1 %. It shows the vessel inner wall at 277.6 cm and the IHX axis 224.8 cm from the
    vessel axis.
  * F II.3-8 is schematic: its pipes are drawn 25-40 % undersized, so it is used for layout and
    proportions only.
"""

# =================================================================================================
# Kidney planform (top view)
# =================================================================================================
# Shape: a constant-width bent slot with semicircular end caps, its two arcs concentric with the
# reactor vessel axis (the model origin). The text gives no dimensions: it calls the IHX
# "kidney-shaped", with the redan "contoured (in plan view) to accommodate" it to minimise the
# vessel diameter (p.72). Measured on F II.2-2 (scale: see the top of this file):
#   * end-cap and downcomer centres at R = 225.3 cm, at 6.48 and 53.59 deg (47.11 deg apart;
#     angles do not depend on the scale);
#   * end-cap circles of the shell inner line r = 34.5-34.6 cm (the arcs give 34.3-34.9 cm);
#   * F II.2-1 independently puts the IHX axis 224.8 cm from the vessel axis.
# F II.3-8's top view agrees: concentric arcs, a 23.4 deg half-angle, and mid-radius / half-width
# = 5.8-6.6 (the model has 6.5). History: the v0.1.0 kidney (arc radii 240/305 cm) had no source
# and would lie outside the vessel; v0.2.0 used a 2 % small scale (220.9 cm). F II.2-2 labels
# "IHX (4)" but draws the two IHXs the text describes.
kidney_r_mid = 225.0       # mid-line radius about the vessel axis (= downcomer axis): the mean of
                           # 225.3 cm (F II.2-2) and 224.8 cm (F II.2-1)
theta = 23.555             # half-angle between the end-cap centres, deg (F II.2-2)
half_width = 34.55         # cavity (shell inner) half-width (F II.2-2); cavity arcs 190.45/259.55 cm

# Exact tube count. T II.3-5 "Number of tubes 3300"; Sec. III.2 p.222 "~3300 tubes"; Figs III.2-1
# to III.2-4 mark the 3300-tube "Current Design". Two other T II.3-5 entries agree within rounding:
# the heat-transfer area of 634 m2 corresponds to 3297 tubes at 3.85 m, and the tube-sheet area of
# 1.42 m2 to 3297 unit cells (3300 cells = 1.4212 m2). The count is held exactly and the
# tube-to-shell clearance adapts: the drawing fixes the envelope, the table fixes the count, and
# the PDF says nothing about the clearance. The drawn kidney holds exactly 3300 tubes when the gap
# from the outermost tube OD to the shell or bowl wall is 0.817 cm (valid 0.808-0.826 cm); a
# ~0.8 cm outer clearance is realistic, v0.2.0's 0.15 cm was not. The alternatives move away from
# the drawing: keeping 0.15 cm and solving the half-width gives 33.88 cm, outside the drawn
# 34.3-34.9 cm; keeping 0.15 cm in the drawn kidney gives 3389 tubes; or solve the angle instead.
target_n_tubes = 3300
solve_for = "lig_wall"     # what absorbs the exact count: "lig_wall" keeps the drawn envelope and
                           # solves the clearance; "half_width" / "theta" solve that dimension
                           # instead; None uses everything as given
lig_wall_search = (0.05, 2.0)      # bracket for the clearance solve, cm; model choice
half_width_search = (33.0, 35.5)   # bracket for the half-width solve, cm; model choice
theta_search = (21.0, 26.0)        # bracket for the half-angle solve, deg; model choice

# Table II.3-5 entries deliberately NOT used as model targets:
#   * "Tube sheet - area 1.42 m2" = N x unit-cell area (the Sec. III.2 p.221 definition), not the
#     plate area. The model gives 1.4212 m2. The modelled plates span the whole cavity.
#   * "Cross-sectional area 1.5 m2" and "Shell outside circumference 4.35 m" describe a CIRCULAR
#     shell. Any shape of 1.5 m2 has a perimeter of at least sqrt(4 pi x 1.5) = 4.342 m, and a
#     circle of OD 1.385 m has an inner area of 1.425 m2, i.e. the tube-sheet area, with no room
#     for the downcomer. The model's kidney has a perimeter of 5.99 m. ABR-1000's table shows the
#     same circle pattern (5.40 m / 2.32 m2).
#   * Sec. III.2 p.222 says "~1.6 m2 available per IHX" and "~1.5 m2" for the tube sheet. The
#     model's cavity minus downcomer is 1.524 m2, matching ~1.5 m2; its shell outer area is
#     1.77 m2. The downcomer alone is 0.13 m2, so the PDF's own 1.6 -> 1.5 m2 arithmetic does not
#     add up.

# Vessel: used only to check that the shell fits. The report's vessel size is itself inconsistent
# (5.8 m p.10; 18.3 ft = 5.58 m p.51; 4.6 m p.52; radius 278.5 cm p.277); the two to-scale
# drawings agree with 278.5 cm. With these inputs the outermost radius (the enlarged base) is
# 268.3 cm, a 10.2 cm clearance; the upper shell clears by 17.0 cm. The Sec. III.5 RZ shielding
# model puts a homogenised IHX ring at 239.0 cm (p.277); that is an approximate ring model and is
# not used.
vessel_inner_radius = 278.5        # Sec. III.5 p.277 "radius ... 278.5 cm"

# =================================================================================================
# Shell
# =================================================================================================
wall_thickness = 1.9       # T II.3-5 "Shell thickness 19 mm"

# Thicknesses and fillets the PDF does not give: the floor, cap, bowl and nozzle walls are all
# taken equal to the 1.9 cm shell wall. Fillets: floor/wall and bowl 5 cm; cap 12 cm (F II.3-8 and
# F II.2-1 show rounded top corners of ~15-20 cm).
floor_thickness = 1.9      # = wall_thickness (assumption)
cap_thickness = 1.9        # = wall_thickness (assumption)
fillet_radius = 5.0        # floor/wall and bowl fillets (assumption)
cap_fillet_radius = 12.0   # top-corner fillet (assumption)

# Shell height: 4.84 m from T II.3-5 ("Shell height 4.84 m", floor underside to cap top), not the
# "4.46m [14.7FT]" that the to-scale F II.2-1 dimensions (with ~20 cm plenums).
# For 4.84 m:
#   * ANL's successor designs leave the same ~0.84-0.91 m for heads, plenums and tubesheets: ABTR
#     4.84 - 3.85 - 0.15 = 0.84 m; FASTER 4.96 m with the same 3.85 m tubes (OSTI 1345032);
#     ABR-1000 5.88 m with 4.78 m tubes (OSTI 1349893).
#   * The same allowance on the un-margined 3.5 m bundle gives 4.49 m, i.e. the drawing's
#     4.46-4.48 m.
#   * The table's pipe lengths (10.8 m / 6.6 m) fit the drawing, but ABR-1000 repeats them as
#     "(est.)" for a 5.88 m shell, so they carry no weight.
#   * Deep headers distribute tube flow better: with ~20 cm headers the header velocity head would
#     be ~40 % of the tube-side dP.
# Against 4.84 m (from the adversarial review):
#   * F II.3-8's face view, independently of F II.2-1, gives shell height / tubesheet spacing =
#     239.16 / 205.56 pt = 1.163, i.e. 4.48 m (4.43 m after correcting its over-drawn tubesheets)
#     with ~19 cm plenums.
#   * F II.2-1 already contains the 3.83 m bundle, so "the drawing predates the margin" needs an
#     extra assumption.
#   * "4.84" is a digit transposition of 4.48 m = 14.7 ft, the drawing's own label.
# Variant: shell_height = 446.0 AND downcomer_below_ts = 0.0. The plenums become 21.1 cm and the
# lower header only ~9 cm deep. With downcomer_below_ts left at 4.5, the downcomer outlet curtain
# falls to 51 % of its bore and the build warns. bowl_floor_gap = 9.0 adds 1 cm of header without
# throttling the nozzles. A ~9-10 cm header gives a header velocity head of ~140-170 % of the
# tube-side dP (the head scales as 1/h^2 from the 18 % at 28.2 cm, see plenum_split). That is the
# hydraulic reason for preferring 4.84 m.
shell_height = 484.0

# Plenum split: no source for it; equal is neutral. Each plenum is
# (484 - 1.9 - 1.9 - 2 x 7.5 - 385) / 2 = 40.1 cm. The effective lower header (inside the bowl) is
# then 28.2 cm deep, and the header velocity head is ~18 % (lower) and ~10 % (upper) of the
# tube-side dP.
plenum_split = 0.5         # fraction of the non-active shell height given to the lower plenum

# =================================================================================================
# Tube bundle
# =================================================================================================
tube_pitch = 2.23          # T II.3-5 "Tube pitch 2.23 cm"; F II.3-8 "2.23 cm Triangular Pitch"
tube_od = 1.59             # T II.3-5 "Tube outer diameter 1.59cm"; F II.3-8
tube_thickness = 0.0889    # T II.3-5 "Tube wall thickness 0.889 mm"

# Active tube length = 385 cm between the tubesheet inner faces, so the total tube length is
# 385 + 2 x 7.5 = 400 cm (flush ends). T II.3-5 "Active Tube Length 3.85 m"; Sec. III.2 p.222: at
# least 3.5 m was needed, "increased to 3.85 m ... to provide a 10% design margin". The 634 m2
# heat-transfer area (T II.3-5) is the area wetted by primary sodium: 3300 x pi x 1.59 cm x 3.85 m
# = 634.6 m2, equal within rounding. Fig. III.5-1 (p.278) labels the IHX region 385 cm, and the
# to-scale F II.2-1 shows 3.83 m between the tubesheets. Read as the total tube length instead,
# "3.85 m" would give 3.70 m active, 610 m2 (-3.9 %) and a 61.67 cm baffle pitch.
active_tube_length = 385.0
tube_protrusion = 0.0      # tube ends flush with the outer tubesheet faces (assumption; the PDF
                           # gives no tube-end detail)

# Lattice layout, not in the PDF: a straight triangular lattice (F II.3-8 "Triangular Pitch"),
# mirror-symmetric about the YZ plane, anchored on the downcomer axis with rows along X. The
# tube-to-shell/bowl clearance is solved (see target_n_tubes); the tube-to-downcomer clearance is
# assumed. There is no tube-free entrance lane behind the inlet windows.
lig_wall = 0.15            # min gap tube OD -> shell/bowl inner wall; used only when solve_for is
                           # not "lig_wall" (by default it is solved, ~0.8 cm)
lig_dc = 0.3               # min gap tube OD -> downcomer OD (assumption)
symmetric_bundle = True    # lattice mirror-symmetric about the YZ plane (needed by the solve)
n_scan = 40                # lattice offsets tried per row pitch; model choice

# =================================================================================================
# Tubesheets
# =================================================================================================
plate_thickness = 7.5      # T II.3-5 "Tube sheet - thickness 75 mm"; F II.3-8 "7.5 cm Thick"

# Attachment, pp.75-76: "The upper tube sheet is welded to the shroud, while the lower tube sheet
# floats." The upper tubesheet overlaps half the wall (welded). The lower tubesheet and the bowl
# touch the shell nowhere: they are held by the tubes and the downcomer and surrounded by the
# return gap, and the lower tubesheet edge is flush with the bowl skirt. The plenum heights follow
# from shell_height, active_tube_length, plate_thickness, the floor and cap and plenum_split.
plate_embed = 0.95         # overlap of the upper tubesheet into the wall = wall_thickness / 2

# =================================================================================================
# Enlarged lower section (forms the return gap around the floating lower tubesheet)
# =================================================================================================
# Return gap: radial gap from the outer face of the floating lower tubesheet / bowl skirt to the
# inner wall of the enlarged shell. p.73 "vents through a 10 cm wide gap around the lower tube
# sheet"; F II.3-8 "Shell Side Annular Return Gap (10 cm)". The PDF does not say whether 10 cm is
# per side or in total. Read as 5 cm per side, because the evidence points that way; only the
# literal wording supports 10 cm radial:
#   1. ANL's own usage. FASTER (OSTI 1345032, p.123) keeps this sentence but EDITS it: "...through a
#      10 cm wide gap around the lower tube sheet that leads to a 32 cm diameter exit nozzle". The
#      nozzle details were updated and "10 cm" was kept. Its table (p.123) gives "Shell outside
#      diameter, main body/maximum 1.038/1.145 m", only 10.7 cm larger in total (~5.35 cm per
#      side), so in ANL's usage the 10 cm matches the total widening. The model applies 5 cm per
#      side to the gap itself; with the 1.9 cm bowl skirt its shell widens 6.9 cm per side
#      (13.8 cm in total), the upper end of what FASTER supports (a strict FASTER reading gives a
#      ~3.4 cm gap).
#   2. The ABTR drawings. F II.3-8 (at its plan-consistent scale), F II.2-1 and the enlargement
#      outline in F II.2-2 all show only ~2.4-2.6 cm of widening per side. A 10 cm radial gap needs
#      ~12 cm per side; 5 cm per side (6.9 cm widening) is much closer.
#   3. Fit in the plant. F II.2-2 draws a contour around the outer half of each kidney (arcs at
#      R = 270.4-273.0 cm, end radii 45.4-47.4 cm); it may be the redan or deck opening the IHX is
#      lowered through. At 5 cm per side the base (43.35 cm half-width, outer arc 268.35 cm) sits
#      ~2 cm inside that contour and 10.2 cm from the vessel wall. At 10 cm per side (48.35 cm) it
#      would be ~3 cm outside the contour's inner line (~1 cm outside its outer line) and 5.2 cm
#      from the vessel wall. The v0.2.2 review checked this on an overlay of that contour, both
#      bases and the vessel.
#   4. Cost. The flow is faster (2.40 instead of 1.17 m/s through 3074 cm2), adding ~1.9 kPa of
#      velocity head. That is modest beside the 12.6 kPa bundle and ~5.5 kPa nozzle discharge, but
#      it slightly worsens the over-budget flow path (see primary_m_dot).
# Owner's decision after review round 2 (2026-12-17); v0.2.0 and v0.2.1 used 10 cm per side.
# Alternative: 10.0, the literal reading (gap 6304 cm2 and 1.17 m/s, base half-width 48.35 cm,
# vessel clearance 5.2 cm).
return_gap = 5.0

# Enlargement step: a straight enlarged section up to step_above_lowest_baffle above the lowest
# baffle (z = 113.67 + 22 = 135.67 cm), then a ruled loft at transition_angle (to z = 147.62 cm).
# Both F II.2-1 and F II.3-8 draw the step ~20-25 cm above the lowest baffle, which sits inside the
# enlarged section, with a ~59-62 deg slope (= 30 deg half-apex). The drawings also put the step
# ~64 cm above the lower tubesheet; with uniformly spaced baffles that height coincides with the
# lowest baffle, so both drawn relations cannot hold, and the topology was kept. The ring between
# the lowest doughnut and the loft is a dead end (see equalize_net_windows).
step_above_lowest_baffle = 22.0    # height of the step above the lowest baffle mid-plane
transition_angle = 60.0            # slope of the step from horizontal, deg

# =================================================================================================
# Lower header ("bowl"): the secondary inlet header under the floating lower tubesheet
# =================================================================================================
# The PDF says only "header manifold" (p.75). Modelled as a kidney-shaped pocket under the lower
# tubesheet with a 1.9 cm skirt and floor and a 5 cm outer fillet, 10 cm above the shell floor
# (inner depth 28.2 cm). The 10 cm gap keeps the inflow curtain under the bowl (2 pi r h =
# 1131 cm2) larger than each nozzle bore (1018 cm2); it must be at least exit_id / 4 = 9 cm.
bowl_thickness = 1.9       # = wall_thickness (assumption)
bowl_floor_gap = 10.0      # bowl underside -> floor top (assumption, see above)
bowl_fillet_radius = 5.0   # outer fillet (inner = outer - thickness) = fillet_radius (assumption)

# =================================================================================================
# Downcomer (double walled), outlet riser, exit nozzles
# =================================================================================================
# Downcomer pipe: 40.6 cm OD x 12.7 mm. T II.3-5 "Downcomer piping - OD 40.6 cm" and "thickness
# 12.7 mm"; F II.3-8 "40.6 cm OD Downcomer"; p.83 IHTS piping "40.6 cm OD ... (16 inch Schedule
# 30)". The text (p.75) says "central 44.6 cm downcomer"; "44.6" is taken as a typo:
#   * FASTER's word-for-word copy of this sentence quotes its own table OD ("central 32.4 cm
#     downcomer", OSTI 1345032);
#   * the F II.3-8 label "40.6 cm OD" points at the downcomer inside the tube bank;
#   * a 44.6 cm outer sleeve would push the riser annulus to 11 m/s, against the report's "below
#     ~7 m/sec" rule (p.83);
#   * the meaning of the partial circles of 27.0, 38.2 and 46.1 cm at each kidney centre of
#     F II.2-2 is unclear; the 46 cm arc is the only drawing evidence for an outer diameter near
#     44.6 cm, and it is weak.
# (p.83 also calls the pipe "16 inch Schedule 30", whose wall is not 12.7 mm; the table's 12.7 mm
# is followed.) Alternative: an outer sleeve of OD 44.6 cm with a 7.9 mm wall and a 12.1 mm gap,
# which narrows the riser annulus to 674 cm2 (11 m/s) and shrinks the room for tubes. Even with
# the 40.6 cm downcomer the riser annulus (942 cm2) runs at 7.85 m/s, above the 7 m/s rule; that
# follows from the table's pipe sizes and is left as is.
#
# Double wall: p.75 "double walled with an annular gap for thermal insulation". Modelled as a
# 3.2 mm liner inside the pipe with a sealed 3.5 mm gas gap, giving a bore of 36.72 cm (1059 cm2,
# 6.98 m/s at 850 kg/m3). The gap is closed at the bottom by a 1.27 cm ring and open at the
# model's top cut (it continues to the head in the plant). Only the bore (36.72 instead of
# 38.06 cm) affects the fluid domains.
#   * Gas fill follows PRISM ("inert gas-filled annular section", NUREG-1368 p.177, OSTI 10133164)
#     and EBR-II (17.5 mm sealed argon gap, OSTI 5475203).
#   * With argon the regenerative heat leak is ~0.02-0.07 MW, against ~2.5 MW (2 % of duty) and
#     ~230 MPa thermal stress for a single wall. Argon insulates at any width >= ~3 mm; 3.5 mm
#     keeps the bore velocity below 7 m/s (p.83 rule, p.220 density).
downcomer_od = 40.6
downcomer_thickness = 1.27
downcomer_liner_thickness = 0.32   # inner liner wall, 1/8 in (assumption; the size is not given)
downcomer_gas_gap = 0.35           # sealed argon gap between liner and pipe (assumption, see above)
downcomer_seal_thickness = 1.27    # ring closing the gas gap at the downcomer outlet; model choice

# Downcomer ends: the outlet is 4.5 cm below the lower tubesheet underside (F II.3-8 ~4.5 cm,
# F II.2-1 ~4.2 cm), giving an outlet curtain of 2734 cm2. The downcomer and the riser are cut
# 20 cm above the cap; those faces are the inlet and outlet of the tube-side fluid. The real pipe
# runs to the vessel head (T II.3-5 "10.8 m").
downcomer_below_ts = 4.5
downcomer_protrusion = 20.0        # downcomer and riser length above the cap; model choice

outlet_od = 55.9                   # T II.3-5 "Outlet piping - OD 55.9 cm"; F II.3-8 "55.9 cm OD
                                   # Annular Riser"; p.75
outlet_thickness = 1.27            # T II.3-5 "Outlet piping - thickness 12.7 mm"

# Exit nozzles. Size: p.73 "two parallel 36 cm diameter exit nozzles"; F II.3-8 "Shell Side Exit
# Nozzles (36 cm)". Read as the bore, as the windows' "20 cm diameter" is a flow diameter: bore
# 36.0 cm, wall 1.9 cm (the shell thickness), OD 39.8 cm. With a 36 cm bore the discharge loss is
# 5.5 kPa; with a 36 cm OD (bore 32.2 cm) it is 8.6 kPa, against a tight head budget (see
# primary_m_dot). Alternative: 36 cm as the OD, consistent with how the table gives other pipes.
# Position: centred under the end-cap centres, at (+/-89.9, 206.3) cm. In F II.3-8's face view the
# nozzle centres are +/-48.30 pt from the centre line, against +/-48.39 pt for the cap centres in
# its top view. Length: the stubs are drawn ~20 cm (F II.3-8) and ~21 cm (F II.2-1) long.
exit_id = 36.0
exit_thickness = 1.9               # = wall_thickness (assumption)
exit_protrusion = 20.0             # nozzle length below the floor

# =================================================================================================
# Primary inlet windows (one row in the upper shell)
# =================================================================================================
# Count: the PDF says only "a series of" (p.73) and asks for "minimal head loss". 16 openings (an
# even number, for mirror symmetry), equally spaced along the mid-wall perimeter (593 cm) including
# the end caps, the first half a pitch from the top centre.
#   * 16 windows give 1.47 m/s and ~1.4 kPa (K = 1.5, borrowed, see k_inlet); 8 would give 3.0 m/s
#     and ~5.6 kPa.
#   * Minimum ligament 15.4 cm (>= D/2); 18 is the most that keeps D/2 ligaments.
#   * Lower jet velocity onto the outer tubes.
n_inlet_holes = 16
inlet_hole_d = 20.0                # p.73 "20 cm diameter circular openings"; F II.3-8 "(20 cm Diameter)"

# Elevation: p.73 "a series of 20 cm diameter circular openings in the shell approximately 30 cm
# below the upper tube sheet", taken from the tubesheet underside to the opening centreline: the
# to-scale F II.2-1 gives 29.7 cm. Measuring from the tubesheet top face would lower the windows
# by 7.5 cm.
inlet_depth_below_ts = 30.0
inlet_lig_min = 5.0                # smallest ligament between openings the build accepts; model choice
inlet_lig_recommended = 10.0       # the build warns below this, half the opening diameter; model choice

# =================================================================================================
# Values used only by the design report's flow checks (no effect on the geometry)
# =================================================================================================
# Head budget, a spec-level problem that is not resolved here: F II.2-1 shows the hot pool 2.04 m
# above the cold pool, about 17 kPa. The path through the IHX needs roughly 22 kPa: bundle 12.6 kPa
# (Sec. III.2) + nozzle discharge ~5.5 kPa (see exit_id) + windows ~1.4 kPa (see n_inlet_holes) +
# return gap ~2.5 kPa velocity head at 2.4 m/s (see return_gap) + turns. The PDF's values are
# kept; this is noted for CFD interpretation.
primary_m_dot = 628.0              # kg/s, T II.3-5 "Primary sodium mass flowrate 628 kg/s"
secondary_m_dot = 628.0            # kg/s, T II.3-5 "Secondary side sodium mass flowrate 628 kg/s"
rho_primary = 850.0                # kg/m3, Sec. III.2 p.220 "sodium density ~ 850 kg/m3"
rho_secondary = 850.0              # kg/m3, same source, used for both streams
k_inlet = 1.5                      # loss coefficient of one inlet window. The PDF gives no window
                                   # coefficient; 1.5 is BORROWED from the baffle-hole value
                                   # (Sec. III.2 p.221 "orifice hole form loss coefficient ~ 1.5")

# =================================================================================================
# Disc-and-doughnut baffles
# =================================================================================================
# Count, pitch and sequence. p.75 "disk and donut-type baffle plates uniformly spaced at 64 cm
# intervals along the length of the tube bank". The active length is divided into
# round(385 / 64) = 6 equal spaces of 64.17 cm, giving 5 plates, doughnut-disc-doughnut-disc-
# doughnut, at mid-planes z = 113.67, 177.83, 242.00, 306.17, 370.33 cm. (Nb+1) x B = 6 x 64 =
# 384 cm, about the 385 cm active length; the Sec. III.2 dP correlation (p.221) uses Nb and B. Both
# drawings show 5 plates with a doughnut at the top (under the windows) and at the bottom. They
# draw the end spaces ~0.57 x the interior pitch, which contradicts "uniformly spaced"; the text is
# followed. An exact 64.0 cm pitch with 64.5 cm end spaces would differ by 0.17 cm.
baffle_pitch_target = 64.0
baffle_thickness = 0.64            # p.75 "made from 6.4 mm steel plate"
first_baffle = "doughnut"          # lowest plate (with 5 plates the top one is a doughnut too)

# Cut: p.75 "occlude 50 % of the vertical flow path at each plate location"; F II.3-8 "50 % Cut".
# The PDF does not say how disc and doughnut are shaped in a kidney. The disc is the band within w
# of the kidney centre line and the doughnut the ring outside it. Each plate blocks half of the
# bundle cavity area minus the downcomer, which gives the same w = 20.52 cm for all plates. The
# lowest doughnut sits in the enlarged section and reaches the enlarged wall, but its window is
# sized on the bundle area: the extra ring above it is closed by the loft, so it is not a vertical
# flow path. Alternatives:
#   * gross area including the downcomer (w 19.21 cm): the disc would block only 45.9 % of the
#     flow area and the doughnut 54.1 %;
#   * free area also excluding the tube cross-sections: w 21.18 cm;
#   * ABR-1000 defines the cut as "transverse dist. across IHX not occluded by plates" 50 %, a
#     width; that gives w = half-width / 2 = 17.27 cm.
# Consequence: w (20.52 cm) exceeds the downcomer radius (20.30 cm) by only 2.2 mm, so the two
# halves of each disc are joined by 2.2 mm crescents around the downcomer, and each doughnut
# leaves a fluid slit up to 2.2 mm wide between its inner edge and the downcomer. Physically the
# discs would be welded to the downcomer; in the model the baffles are separate bodies held by tube
# contact. For CFD meshing these are small local features. Moving w by about 1 cm would remove them
# but shift the split to about 53/47 (+/-3.3 points); 0.75 cm costs about 2.5 points.
equalize_net_windows = True        # True: the 50 % applies to the net area (cavity minus downcomer)
baffle_coverage = 0.5              # p.75 "50 %"; used only if equalize_net_windows = False

# Tube-to-baffle fit: contact, i.e. tube holes equal to the tube OD, so there is no leakage path.
# The PDF is silent. A TEMA clearance (0.4 mm diametral) would add ~4 points of open area and
# 3300 x 5 thin annular gaps to the CFD domain.
tube_baffle_fit = "contact"        # "contact" or "clearance"
baffle_tube_clearance = 0.04       # diametral clearance for "clearance": TEMA 1/64 in (OSTI 5535022)

# Perforation: round flow holes of 8.12 mm at every triangle centroid of the lattice (2 per unit
# cell), only where tubes are (none in tube-free areas). Ligament to the tube hole 0.865 mm;
# between holes 4.755 mm. Porosity = open area / (unit-cell area - tube area) = 44.6 % (24.0 % of
# the cell). PDF: p.75 "orificed (45 % equivalent porosity)"; F II.3-8 "45 % Perforation";
# F II.3-10 shows this exact centroid pattern, 2 holes per cell. (The text says "As shown Table
# II.3-5", but the table does not list porosity.) ANL's ABR-1000 design (ANL-AFCI-202, OSTI
# 1349893, IHX table, PDF p.103) uses the same lattice and 6.4 mm plates and lists "Baffle plate
# perforation (open flow area / total axial flow area) 45%", "Perforation hole diameter 8.12 mm"
# and "Number of perforation holes per IHX tube 2". 45 % of the TOTAL cell area would be
# impossible: zero ligament gives at most 35 %.
# Caveats: (a) 44.6 % rather than 45.0 %; 8.12 mm is ANL's own number. (b) The ligament is thinner
# than documented practice: Foster Wheeler capped perforation at 33 % at the same P/D 1.4 "to
# maintain an acceptable ligament" (OSTI 6864979), with 1.14 mm minimum ligaments (CRBRP, OSTI
# 5263338). A manufacturable plate would be ~33 %, but the PDF's 12.6 kPa shell-side dP assumes
# 45 %. (c) The 6.4 mm plate is thinner than TEMA-R guidance (~9.5 mm); it is kept as specified.
flow_hole_d = 0.812
flow_lig_min = 0.08                # smallest ligament the build accepts; model choice

# =================================================================================================
# CAD options (no physical meaning)
# =================================================================================================
make_baffle_holes = True           # False: plain baffles in the solid model (much faster)
fluid_include_flow_holes = True    # False: plain baffles in the primary fluid (~1 min instead of ~11)
fuse_baffles = False               # False: the baffles are separate bodies in the solid model
fluid_baffle_overlap = 0.95        # how far the doughnut cutting tools reach into the wall, for
                                   # robust booleans (= wall_thickness / 2)
eps = 0.5                          # how far cutting tools overlap the faces they cut, so that no
                                   # boolean meets coplanar faces
