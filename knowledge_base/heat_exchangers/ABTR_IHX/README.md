# IHX: Parametric CAD Model of the ABTR Intermediate Heat Exchanger

This is a Python script, built on build123d, that generates CAD models of one intermediate heat
exchanger (IHX) of the **Advanced Burner Test Reactor (ABTR)**. The ABTR is a 250 MWt pool-type
sodium-cooled fast reactor preconceptual design from Argonne National Laboratory. The source
document is ANL-ABR-1 (see [Reference](#reference)).

## Files

| File | What it is |
|---|---|
| `parameters.py` | Every input, each with a comment saying what it is and how the value is known: a reference, an assumption and why, or a derivation. Open it to see or change any value. |
| `build_ihx.py` | The script. It derives every other dimension from `parameters.py`, checks them, prints the design report and writes the STEP files. |

## Running it

Requires Python 3.10 or newer and build123d 0.14 (`pip install build123d==0.14.0`).

```bash
python build_ihx.py                  # all three models (same as: python build_ihx.py all)
python build_ihx.py solid primary    # only some of them: solid, secondary, primary
```

The design report is printed first. If a value in `parameters.py` makes the design inconsistent
(for example, the shell no longer fits inside the vessel), the script stops with an error before
building anything. The models are written to `output/`:

| Model | File | Contents |
|---|---|---|
| `solid` | `ihx_solid.step` | Shell with the enlarged lower section, tubesheets (upper welded, lower floating), inlet windows, lower header (bowl), double-walled downcomer, outlet riser and exit nozzle stubs, tube bundle, and baffles as separate bodies |
| `secondary` | `ihx_secondary_fluid.step` | Tube-side sodium: downcomer bore (inlet face at the top) -> lower header -> tube bores -> upper plenum -> riser annulus (outlet face at the top) |
| `primary` | `ihx_primary_fluid.step` | Shell-side sodium: inlet windows -> around the tubes and through the baffles -> return gap -> under the bowl -> exit nozzles (outlet faces at the bottom) |

A full build takes about 15 minutes, most of it for the primary fluid and its baffle flow holes.
For light models, set `make_baffle_holes` and `fluid_include_flow_holes` to `False` in
`parameters.py` (about 3 minutes).

## Units and coordinates

The model is built in cm. The STEP files are in mm (OpenCascade's unit), scaled from it, so they
import at the right size in any CAD tool. The origin is on the reactor vessel axis at the shell
floor underside, Z points up, and the kidney is centred on +Y and symmetric about the YZ plane.
Inlet and outlet faces are not named in the STEP files; select them by position in the mesher.

## Limitations

- Only the IHX is modelled: no vessel, pools, redan seal, support pipes, bellows, or piping beyond
  short stubs.
- Nominal cold geometry: no thermal expansion, welds or tube joint details.
- The tube-to-baffle contact is idealised (no leakage paths).

## Status

Version 0.3.0 (2026-12-18): one commented `parameters.py` and one `build_ihx.py` replace the
earlier package. The model is identical to v0.2.2, which was reviewed against ANL-ABR-1, including
three rounds of independent adversarial review.

## Reference

Y. I. Chang et al., *Advanced Burner Test Reactor Preconceptual Design Report*, ANL-ABR-1
(ANL-AFCI-173), Argonne National Laboratory, 2006 (OSTI 946035,
<https://www.osti.gov/biblio/946035>). Supporting reports cited as `OSTI nnnn` in
`parameters.py` are at `https://www.osti.gov/biblio/nnnn`.
