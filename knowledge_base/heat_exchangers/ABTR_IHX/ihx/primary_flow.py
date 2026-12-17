"""Primary (shell-side) fluid domain.

Path: inlet openings in the upper shell -> shell side between the tubesheets (around tubes,
downcomer and baffles, through windows and flow holes) -> return gap between the lower
tubesheet/bowl and the enlarged shell -> under the bowl -> two bottom exit nozzles (outlet faces at
the nozzle bottoms).

No physical inputs here: all dimensions come from the Design and parameters (annotated with their
sources in parameters.py / design.py).

Run:  python -m ihx.primary_flow
"""
import math
import time

from . import geometry as g
from .design import get_design


def build(d=None):
    d = d or get_design()
    p = d.p
    eps = p.eps                                   # boolean overlap; model choice

    # Shell interior from the floor up to the upper tubesheet underside
    cavity = g.mirrored(g.shell_cavity_half(d, z_top=d.upper_plate_z0, top_fillet=0.0))

    # Inlet plugs: inlet cutters clipped to the outer shell envelope, so each inlet ends exactly
    # on the curved outer wall surface. The slab is 1 cm taller than the openings on each side
    # (construction margin; model choice).
    slab_z0, slab_h = d.inlet_z_lo - 1.0, p.inlet_hole_d + 2.0
    if slab_z0 <= d.z_trans1:
        raise ValueError("Inlet slab reaches the transition loft.")
    wall_slab = g.kidney_prism(d, d.outer_small, slab_z0, slab_h)
    inlet_plugs = [wall_slab & c for c in g.inlet_cutters(d)]

    exit_bores = g.exit_pipe_bores(d)
    fluid = cavity.fuse(*inlet_plugs, *exit_bores).clean()

    # Remove everything solid or secondary inside the shell side
    tools = [g.lower_plate(d),
             g.bowl_envelope(d),                                   # bowl + its pocket
             g.downcomer_od(d, d.dc_z_bottom, d.upper_plate_z0 + eps)]
    tools += g.tube_cylinders(d, d.tube_ro, d.lower_plate_z0, d.upper_plate_z0 + eps)
    baffles, masters = g.fluid_baffle_tools(d)
    print(f"Baffle tools: {len(masters)} unique master(s), {len(baffles)} instances")
    fluid = fluid.cut(*tools, *baffles).clean()
    fluid.label = "ihx_primary_fluid"
    return fluid


def main(d=None):
    t0 = time.time()
    d = d or get_design()
    p = d.p
    fluid = build(d)
    path = g.export(fluid, p.primary_step, d)

    n_t = len(d.tube_centers)
    a_in = p.n_inlet_holes * math.pi * d.inlet_r ** 2
    a_out = len(d.exit_centers) * math.pi * d.exit_r_in ** 2
    a_bundle = (d.kidney_area(d.r1, d.r2) - math.pi * d.dc_r_out ** 2
                - n_t * math.pi * d.tube_ro ** 2)
    print(f"Primary fluid: volume {fluid.volume / 1000:.1f} L, "
          f"solids {len(fluid.solids())} (should be 1)")
    print(f"  inlets : {p.n_inlet_holes} x D{p.inlet_hole_d:.0f} cm at z = "
          f"{d.inlet_z:.1f} cm, area {a_in:.0f} cm^2")
    print(f"  bundle : axial free area {a_bundle:.0f} cm^2, baffle porosity "
          f"{100 * d.porosity:.1f} %")
    print(f"  outlets: {len(d.exit_centers)} exit nozzles at z = {d.exit_z_bottom:.1f} cm, "
          f"area {a_out:.0f} cm^2")
    print(f"Primary fluid written to {path} ({time.time() - t0:.0f} s)")
    return fluid


if __name__ == "__main__":
    main()
