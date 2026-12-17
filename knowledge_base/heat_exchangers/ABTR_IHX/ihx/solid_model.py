"""Full solid CAD model of the IHX.

Shell with enlarged lower section, tubesheets, inlet openings, lower header (bowl), double-walled
downcomer (pipe + gas gap + liner), outlet riser stub, exit nozzles, tube bundle and
disc-and-doughnut baffles. No physical inputs here: all dimensions come from the Design and
parameters (annotated with their sources in parameters.py / design.py).

Run:  python -m ihx.solid_model
"""
import time

from build123d import Compound

from . import geometry as g
from .design import get_design


def build(d=None):
    """Return (model, body, baffle_instances, baffle_masters)."""
    d = d or get_design()
    p = d.p
    eps = p.eps

    part = g.shell(d)
    part = part + g.lower_plate(d)
    part = (part + g.upper_plate(d)).clean()
    part = part.cut(*g.inlet_cutters(d)).clean()
    part = (part + g.bowl(d)).clean()

    part = part + g.downcomer_od(d)
    part = (part - g.downcomer_bore(d)).clean()
    part = (part - g.downcomer_gas_gap(d)).clean()        # double wall: pipe + gas gap + liner [A3]

    part = part + g.outlet_wall(d)
    part = (part - g.outlet_gap(d)).clean()

    for wall in g.exit_pipe_walls(d):
        part = part + wall
    for bore in g.exit_pipe_bores(d):
        part = part - bore
    part = part.clean()

    baffles, masters = g.solid_baffles(d)
    print(f"Baffles: {len(masters)} unique master(s), {len(baffles)} instances")

    tubes = g.tube_cylinders(d, d.tube_ro, d.tube_z0, d.tube_z1)
    bores = g.tube_cylinders(d, d.tube_ri, d.tube_z0 - eps, d.tube_z1 + eps)
    if p.fuse_baffles:
        part = part.fuse(*tubes, *baffles).clean()
    else:
        part = part.fuse(*tubes).clean()
    part = part.cut(*bores).clean()

    if p.fuse_baffles:
        model = part
        model.label = "ihx_solid"
    else:
        part.label = "ihx_shell_plates_tubes"
        model = Compound(label="ihx_solid", children=[part, *baffles])
    return model, part, baffles, masters


def main(d=None):
    t0 = time.time()
    d = d or get_design()
    model, part, baffles, masters = build(d)
    path = g.export(model, d.p.solid_step, d)

    print("\n".join(d.report_lines()))
    bb = model.bounding_box()
    vol = part.volume if d.p.fuse_baffles else part.volume + sum(b.volume for b in baffles)
    print(f"Bounding box: X {bb.min.X:.1f}..{bb.max.X:.1f}, Y {bb.min.Y:.1f}.."
          f"{bb.max.Y:.1f}, Z {bb.min.Z:.1f}..{bb.max.Z:.1f} cm")
    print(f"Metal volume: {vol:.3f} cm^3")
    print(f"Shell/tube body solids: {len(part.solids())} (should be 1)")
    print(f"Solid model written to {path} ({time.time() - t0:.0f} s)")
    return model


if __name__ == "__main__":
    main()
