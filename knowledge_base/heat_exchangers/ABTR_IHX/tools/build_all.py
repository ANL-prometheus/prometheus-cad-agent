"""Build the full-detail models into output/."""
import time, sys
from pathlib import Path
import ihx.parameters as P
P.output_dir = str(Path(__file__).resolve().parent.parent / "output")   # <model folder>/output
from ihx.__main__ import main
t = time.time(); main(sys.argv[1:]); print(f"TOTAL {time.time()-t:.0f} s")
