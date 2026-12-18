"""Parametric ABTR intermediate heat exchanger (build123d).

Modules
-------
parameters      : all input values, each annotated with its source in ANL-ABR-1 (pure Python)
design          : derived quantities (planform solver, vertical stack, lattice, baffles), pure Python
geometry        : shared build123d builders (no physical inputs of their own)
solid_model     : full solid CAD model
secondary_flow  : tube-side fluid domain (downcomer bore -> tubes -> outlet annulus)
primary_flow    : shell-side fluid domain (inlet openings -> shell -> exit nozzles)

Unclear parameters and assumptions are explained in review/ihx_parameters_and_assumptions.txt.
Importing the package (or ihx.parameters) never builds geometry.
"""
__version__ = "0.2.2"

from .design import Design, get_design  # pure Python, no CAD kernel needed

__all__ = ["Design", "get_design", "__version__"]
