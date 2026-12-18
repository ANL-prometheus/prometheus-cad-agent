"""Build light 'viz' copies of the three models: plain baffles (no flow holes), same geometry otherwise.
Used only for rendering (the full-detail models are too heavy to mesh for images)."""
import time, sys
from pathlib import Path
import ihx.parameters as P
P.output_dir = str(Path(__file__).resolve().parent.parent / "output" / "viz")   # <model folder>/output/viz
P.make_baffle_holes = False; P.fluid_include_flow_holes = False
from ihx.__main__ import main
t = time.time(); main(sys.argv[1:]); print(f"TOTAL {time.time()-t:.0f} s")
