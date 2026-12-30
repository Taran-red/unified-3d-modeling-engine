"""Solids of standard parts from their sizes (unified_3d_modeling_engine/standardparts.py). Threads are plain cylinders of the nominal size, nuts have their drilled hole.

Bolts and screws: the middle line is z, the head's underside at z = 0, the shank below it. Nuts, washers and bearings stand on z = 0 with the middle line z.
"""
import math

from build123d import Compound, Face, Solid, Vector, Wire

RINGS = (0.315, 0.745, 0.35)  # of a bearing: where the inner ring ends and the outer one starts between bore and outside, and how deep the groove between them is; its mass comes out near the makers' figures


def tube(z0, z1, wide, bore=0.0):
    out = Solid.extrude(Face(Wire.make_circle(wide / 2)), Vector(0, 0, z1 - z0)).translate(Vector(0, 0, z0))
    return out - tube(z0 - 1, z1 + 1, bore) if bore else out


def hexagon(z0, z1, flats):
    r = flats / math.sqrt(3)
    ring = Wire.make_polygon([Vector(r * math.cos(math.radians(60 * i)), r * math.sin(math.radians(60 * i)), z0) for i in range(6)], close=True)
    return Solid.extrude(Face(ring), Vector(0, 0, z1 - z0))


def screw(p):
    d, long, high = int(p["thread"][1:]), p["length_mm"], p["high_mm"]
    tip = (d - p["drill_mm"]) / 2
    shank = tube(-long + tip, 0.01, d) + Solid.make_cone(d / 2 - tip, d / 2, tip).translate(Vector(0, 0, -long))
    head = hexagon(0, high, p["flats_mm"]) if "flats_mm" in p else tube(0, high, p["round_mm"]) - hexagon(high / 2, high + 1, p["key_mm"])
    return shank + head


def bearing(p):
    bore, wide, high, (a, b, deep) = p["bore_mm"], p["outside_mm"], p["wide_mm"], RINGS
    body = tube(0, high, wide, bore)
    body = body.chamfer(p["edge_mm"], None, [e for e in body.edges() if abs(e.length - math.pi * wide) < 1e-6 or abs(e.length - math.pi * bore) < 1e-6])
    groove = tube(high * (1 - deep), high + 1, bore + b * (wide - bore), bore + a * (wide - bore))
    return body - groove - groove.translate(Vector(0, 0, -high - 1 + high * deep))


def solid(p):
    kind = p["kind"]
    out = screw(p) if kind == "screw" else bearing(p) if kind == "bearing" else hexagon(0, p["high_mm"], p["flats_mm"]) - tube(-1, p["high_mm"] + 1, p["drill_mm"]) if kind == "nut" \
        else tube(0, p["high_mm"], p["outside_mm"], p["inside_mm"])
    out = out.clean() if isinstance(out, (Solid, Compound)) else out
    return out.solids()[0]
