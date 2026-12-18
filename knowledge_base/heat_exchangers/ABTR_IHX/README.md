# IHX: Parametric CAD Model of the ABTR Intermediate Heat Exchanger

This is a Python package, built on build123d, that generates CAD models of one intermediate heat
exchanger (IHX) of the **Advanced Burner Test Reactor (ABTR)**. The ABTR is a 250 MWt pool-type
sodium-cooled fast reactor preconceptual design from Argonne National Laboratory. The source
document is ANL-ABR-1 (see [Reference](#reference)).

From a single parameter file, the package builds three STEP models:

| Model | Script | Output |
|---|---|---|
| Solid structure | `ihx/solid_model.py` | `ihx_solid.step` |
| Intermediate sodium (tube side) | `ihx/secondary_flow.py` | `ihx_secondary_fluid.step` |
| Primary sodium (shell side) | `ihx/primary_flow.py` | `ihx_primary_fluid.step` |

**Traceability.** Every input value in `ihx/parameters.py` has an inline comment giving its source:
PDF page, table or figure, or how it is derived. Every derived quantity in `ihx/design.py` states
what it is computed from. Values the PDF leaves unclear, and the assumptions the model makes, are
explained in `review/ihx_parameters_and_assumptions.txt`. The code refers to them as `[Un]` and
`[An]`.

**Status:** version 0.2.2. Reviewed against ANL-ABR-1, including an independent adversarial review. This is a modelling
representation of a preconceptual design, not an official ABTR drawing.

---

## Installation

Requires Python 3.10-3.12 and build123d.

```bash
cd knowledge_base/heat_exchangers/ABTR_IHX
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e .
```

## Quick start

```bash
python -m ihx design         # design report only, no CAD (~10 s, includes the planform solve)
python -m ihx                # build all three models
python -m ihx solid          # one model (also: secondary, primary)
```

STEP files are written to `output_dir`, which is the current directory by default.
`tools/build_all.py` writes them to `output/`.

---

## Package layout

```
ABTR_IHX/
├── pyproject.toml, README.md
├── ihx/
│   ├── parameters.py      # ALL input values, each with its source (single source of truth)
│   ├── design.py          # derived values, planform solver, tube lattice, baffles (no CAD)
│   ├── geometry.py        # shared build123d builders and STEP export
│   ├── solid_model.py     # solid model
│   ├── secondary_flow.py  # tube-side fluid domain
│   └── primary_flow.py    # shell-side fluid domain
├── review/
│   └── ihx_parameters_and_assumptions.txt   # unclear parameters [Un] and assumptions [An]
└── tools/                 # build helpers: build_all.py (full detail), build_viz.py (plain baffles)
```

How the files work together:

1. **`parameters.py`** holds plain values only. Importing it does nothing else.
2. **`design.py`** computes all derived quantities without CAD:
   - the tube-to-shell clearance, solved so the drawn kidney holds exactly 3300 tubes;
   - the vertical stack, derived from the 4.84 m shell height;
   - the enlarged lower section;
   - the tube positions, baffle layout and flow holes.

   `get_design()` caches the result. All consistency checks run here, including the check that the
   IHX fits inside the vessel, before any slow CAD work.
3. **The model scripts** build geometry only inside `build()` / `main()`.

---

## Units and coordinates

- **Lengths:** centimetres. **Angles:** degrees. STEP files are labelled in centimetres.
- **Origin:** the reactor vessel axis, at the shell floor underside. The kidney arcs are concentric
  with the vessel axis, and the kidney is centred on +Y. Z points up. The model is symmetric about
  the YZ plane.

---

## Models and flow paths

**Solid model.** It contains:
- the shell with an enlarged lower section, two tubesheets (upper welded, lower floating), and 16
  primary inlet windows;
- the lower header (bowl) and a double-walled downcomer (pipe, sealed gas gap, liner);
- outlet riser and exit nozzle stubs;
- the tube bundle and the disc-and-doughnut baffles.

`fuse_baffles = False` (default) gives an assembly with separate baffle bodies.

**Intermediate sodium (tube side, `secondary_flow.py`):**

```
downcomer bore (inlet face at the top) -> lower header inside the bowl
-> tube bores (upward) -> upper plenum -> annulus around the downcomer -> annulus top (outlet)
```

**Primary sodium (shell side, `primary_flow.py`):**

```
16 inlet windows (from the hot pool) -> across the bundle and baffles (downward)
-> 5 cm return gap around the lower tubesheet / bowl -> under the bowl -> 2 exit nozzles (cold pool)
```

The inlet and outlet faces are not named in the STEP files. Select them by position in your mesher.

---

## Key parameters

All are in `ihx/parameters.py`. The sources there are short; this table is a summary.

| Parameter | Value | Source (ANL-ABR-1 PDF page) |
|---|---|---|
| `kidney_r_mid`, `theta`, `half_width` | 225.0 cm, 23.555 deg, 34.55 cm | measured from the to-scale drawings, Figs II.2-2 / II.2-1 (pp.50-51) |
| `lig_wall` | solved, 0.817 cm | gives `target_n_tubes` = 3300 (Table II.3-5, p.73) in the drawn kidney |
| `tube_od`, `tube_thickness`, `tube_pitch` | 1.59, 0.0889, 2.23 cm | Table II.3-5 |
| `active_tube_length` | 385 cm between tubesheets | Table II.3-5; Sec. III.2 (p.222) |
| `plate_thickness` | 7.5 cm | Table II.3-5 |
| `shell_height`, `wall_thickness` | 484 cm, 1.9 cm | Table II.3-5 |
| `return_gap` | 5 cm per side | text p.73 "10 cm wide gap" read as summed across both sides (see A16) |
| `n_inlet_holes`, `inlet_hole_d`, `inlet_depth_below_ts` | 16, 20 cm, 30 cm | count assumed; D and depth from p.73 |
| `baffle_pitch_target`, `baffle_thickness` | 64 cm, 0.64 cm | p.75 |
| `baffle_coverage`, `equalize_net_windows` | 50 % of net flow area | p.75 |
| `flow_hole_d` | 8.12 mm, 2 per tube, 44.6 % porosity | Fig. II.3-10; ABR-1000 table (OSTI 1349893) |
| `downcomer_od`, `downcomer_thickness` | 40.6 cm, 1.27 cm, plus liner and gas gap | Table II.3-5; double wall p.75 |
| `outlet_od`, `outlet_thickness` | 55.9 cm, 1.27 cm | Table II.3-5 |
| `exit_id` | 36 cm (two nozzles) | p.73 |

Porosity is defined as the open area divided by the free axial flow area (cell area minus tube
area), as in ANL's ABR-1000 table. With 8.12 mm holes at the triangle centroids it is 44.6 %, with
0.865 mm ligaments to the tubes.

---

## Using the package from Python

```python
from ihx import parameters as P   # raw inputs
from ihx import get_design        # derived values, no CAD

d = get_design()
print(d.half_w, d.lig_wall, len(d.tube_centers), d.porosity, d.total_height)
```

To change parameters, set them **before** the first `get_design()` call.
`get_design()` is cached, so after changing parameters again in the same session call
`get_design.cache_clear()`.

---

## Performance tips

- **Skip the clearance solve** (~10 s): set `solve_for = None` and `lig_wall = 0.8173`.
- **Build all models in one run** (`python -m ihx`), so the planform is solved once.
- **Use plain baffles while iterating:** `make_baffle_holes = False` and
  `fluid_include_flow_holes = False` (`tools/build_viz.py`). The full-detail models have ~16,000
  flow holes. Meshing them for images needs more than 23 GB of RAM.

---

## Verification

`python -m ihx design` should report:

- `wall clearance solved: 0.8173 cm -> 3300 tubes in the drawn kidney`
- heat-transfer area 634.6 m2
- shell height 484.0 cm with plenums of 40.10 cm
- 5 baffles at 64.17 cm, the lowest one "(enlarged section)"
- porosity 44.6 %
- return gap 5.00 cm, vessel clearance 10.2 cm
- every plate with w = 20.52 cm

Each model build prints `solids 1 (should be 1)`.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `Target ... not bracketed` | Widen `lig_wall_search` (or `half_width_search` / `theta_search`) |
| `exactly N tubes is not reachable` | Accept the nearest count, or change the target by 1 or 2 |
| `Flow holes too large` | Reduce `flow_hole_d` or `flow_lig_min` |
| `Baffle ... falls in the transition loft` | Change `step_above_lowest_baffle` or `transition_angle` |
| `IHX ... does not fit inside the vessel` | Check the kidney radii, `return_gap`, `wall_thickness` |
| More than 1 solid in a model | Retry with plain baffles; check `eps` |
| `Unknown step_unit` | Use MM, CM, M, IN or FT |

---

## Limitations

- Only the IHX is modelled: no vessel, pools, redan seal, support pipes, bellows, or piping beyond
  20 cm stubs.
- Nominal cold geometry: no thermal expansion, welds or tube joint details.
- The tube/baffle contact is idealised ("contact" fit, no leakage).

## Reference

Y. I. Chang et al., *Advanced Burner Test Reactor Preconceptual Design Report*, ANL-ABR-1
(ANL-AFCI-173), Argonne National Laboratory, 2006 (OSTI 946035,
<https://www.osti.gov/biblio/946035>). The page citations `p.N` in the code are PDF page numbers
of this report.

Supporting reports are cited as `OSTI nnnn` and are at `https://www.osti.gov/biblio/nnnn`.

The reference PDFs are not stored in this repository. Code comments refer to local copies at
`ref/ANL-ABR-1.pdf` and `review/refs/OSTI_nnnn.pdf`; git ignores both locations.
