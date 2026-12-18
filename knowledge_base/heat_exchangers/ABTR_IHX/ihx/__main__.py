"""Command line entry point (no physical inputs here; see parameters.py).

    python -m ihx                     # build everything
    python -m ihx design              # numbers only, no CAD
    python -m ihx solid secondary     # selected models
"""
import argparse

TARGETS = ("design", "solid", "secondary", "primary", "all")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m ihx",
                                 description="IHX solid model and fluid domains")
    ap.add_argument("targets", nargs="*", default=["all"],
                    help=f"any of {', '.join(TARGETS)} (default: all)")
    args = ap.parse_args(argv)
    targets = set(args.targets) or {"all"}
    unknown = targets - set(TARGETS)
    if unknown:
        ap.error(f"unknown target(s): {', '.join(sorted(unknown))}")
    if "all" in targets:
        targets = {"solid", "secondary", "primary"}

    from .design import get_design
    d = get_design()                     # planform solved once, shared by all models

    if "design" in targets:
        print("\n".join(d.report_lines()))
    if "solid" in targets:
        from . import solid_model
        solid_model.main(d)
    if "secondary" in targets:
        from . import secondary_flow
        secondary_flow.main(d)
    if "primary" in targets:
        from . import primary_flow
        primary_flow.main(d)


if __name__ == "__main__":
    main()
