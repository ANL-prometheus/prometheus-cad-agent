"""Secondary (tube-side) fluid domain.

Path: downcomer bore inside the liner (inlet face at the downcomer top) -> lower header inside
the bowl -> tube bores -> upper plenum under the cap -> annulus between the downcomer OD and the
riser ID (outlet face at the riser top). The downcomer's gas gap and walls are not fluid.

No physical inputs here: all dimensions come from the Design and parameters (annotated with their
sources in parameters.py / design.py).

Run:  python -m ihx.secondary_flow
"""
import math
import time

from . import geometry as g
from .design import get_design


def build(d=None):
    d = d or get_design()
    p = d.p
    eps = p.eps                                   # boolean overlap; model choice

    # Lower header: bowl pocket, from the bowl inner floor to the lower tubesheet underside  [A10]
    plenum_lo = g.kidney_prism(d, d.bowl_r_inner, d.bowl_z0 + p.bowl_thickness,
                               d.bowl_depth - p.bowl_thickness,
                               bottom_fillet=d.bowl_inner_fillet)
    # Upper plenum: shell cavity between the upper tubesheet top face and the cap underside  [A2]
    plenum_hi = g.kidney_prism(d, d.cav_small, d.upper_plate_z1,
                               d.cav_top - d.upper_plate_z1,
                               top_fillet=p.cap_fillet_radius)

    # Downcomer flow bore (inside the liner), exactly from the outlet to the inlet face  [A3]
    dc_bore = g.cylinder_at(*d.dc_center, d.dc_z_bottom, d.dc_r_in, d.downcomer_height)
    annulus = g.outlet_annulus_fluid(d)
    tube_bores = g.tube_cylinders(d, d.tube_ri, d.tube_z0 - eps, d.tube_z1 + eps)

    fluid = plenum_lo.fuse(plenum_hi, dc_bore, annulus, *tube_bores).clean()

    # Remove the solid downcomer (liner + gas gap + pipe) lying inside the plenums
    tools = [g.downcomer_wall(d)]
    if p.tube_protrusion > 0.0:          # tube ends sticking into the plenums
        for z0, z1 in ((d.tube_z0, d.lower_plate_z0), (d.upper_plate_z1, d.tube_z1)):
            tools += [g.annulus_at(x, y, z0, d.tube_ri, d.tube_ro, z1 - z0)
                      for x, y in d.tube_centers]
    fluid = fluid.cut(*tools).clean()
    fluid.label = "ihx_secondary_fluid"
    return fluid


def main(d=None):
    t0 = time.time()
    d = d or get_design()
    fluid = build(d)
    path = g.export(fluid, d.p.secondary_step, d)

    n_t = len(d.tube_centers)
    a_in = math.pi * d.dc_r_in ** 2
    a_out = math.pi * (d.out_r_in ** 2 - d.dc_r_out ** 2)
    a_tubes = n_t * math.pi * d.tube_ri ** 2
    print(f"Secondary fluid: volume {fluid.volume / 1000:.1f} L, "
          f"solids {len(fluid.solids())} (should be 1)")
    print(f"  inlet : downcomer bore top z = {d.dc_z_top:.1f} cm, area {a_in:.0f} cm^2")
    print(f"  tubes : {n_t} x ID {2 * d.tube_ri * 10:.2f} mm, total {a_tubes:.0f} cm^2")
    print(f"  outlet: annulus top z = {d.out_z1:.1f} cm, area {a_out:.0f} cm^2")
    print(f"Secondary fluid written to {path} ({time.time() - t0:.0f} s)")
    return fluid


if __name__ == "__main__":
    main()
