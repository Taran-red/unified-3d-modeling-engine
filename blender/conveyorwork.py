"""A belt or roller conveyor as one IFC element made of exact solids. The numbers come from conveyors.py."""
import math

import numpy as np
import ifcopenshell.api as api
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.root

import conveyors
from elements import contain, material_named, model_units, num, world_si
from pipework import _flat, _push


def conveyor(ifc, res, body, f):
    """An IfcTransportElement on its legs: start_mm and end_mm are the middle of its ends on plan, top_mm and end_top_mm what the load stands on there."""
    want = conveyors.said(lambda v: num(res, v), f)
    try:
        r = conveyors.layout(**want)
    except ValueError as exc:
        raise ValueError(f"conveyor '{f['name']}': {exc}") from None
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    el = api.root.create_entity(ifc, ifc_class="IfcTransportElement", name=f["name"])
    el.ObjectType = "Belt conveyor" if want["kind"] == "belt" else "Roller conveyor"
    if ifc.schema != "IFC2X3":
        el.PredefinedType = "USERDEFINED"
    home = res.element(f["container"])
    contain(ifc, home, el)
    a, b = (np.array([num(res, c) for c in f[k]]) for k in ("start_mm", "end_mm"))
    turn, m = math.atan2(*(b - a)[::-1]), np.eye(4)
    m[:2, :2] = [[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]]
    m[:3, 3] = [a[0] / 1000, a[1] / 1000, float(world_si(ifc, home)[2, 3]) + num(res, f.get("base_mm", 0)) / 1000]
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)

    tilt, half, (thick, deep) = math.radians(r["angle"]), want["width"] / 2, conveyors.FRAME
    up, out = np.array([math.cos(tilt), 0, math.sin(tilt)]), np.array([-math.sin(tilt), 0, math.cos(tilt)])  # along the slope, away from it
    spot = lambda s, n, y=0.0: np.array([0, y, want["tops"][0]]) + up * s + out * n  # noqa: E731
    left = np.array([0, 1.0, 0])
    solids = []

    def bar(size, long, at, axis, ref):
        solids.append(_push(ifc, ifc.createIfcRectangleProfileDef("AREA", None, _flat(ifc), u(size[0]), u(size[1])), long, at=at, axis=axis, ref=ref))

    for side in (-1, 1):
        bar((thick, deep), r["long"], spot(0, -conveyors.PROUD - deep / 2, side * (half + thick / 2)), up, left)
    if want["kind"] == "roller":
        d = want.get("roller", 50.0)
        for s in r["rollers"]:
            solids.append(_push(ifc, ifc.createIfcCircleProfileDef("AREA", None, _flat(ifc), u(d / 2)), 2 * half, at=spot(s, -d / 2, -half), axis=left, ref=up))
    else:  # the belt runs round a drum at either end
        t, drum = conveyors.BELT, conveyors.DRUM
        wide = 2 * half - 20
        for s in (drum / 2 + t, r["long"] - drum / 2 - t):
            solids.append(_push(ifc, ifc.createIfcCircleProfileDef("AREA", None, _flat(ifc), u(drum / 2 - 0.5)), wide, at=spot(s, -drum / 2 - t, -wide / 2), axis=left, ref=up))
        rings = []
        for grow in (drum / 2 + t, drum / 2):  # round the outside, then the inside
            ends = [(r["long"] - drum / 2 - t, -math.pi / 2), (drum / 2 + t, math.pi / 2)]
            ring = [(s + grow * math.cos(w + math.pi * i / 16), grow * math.sin(w + math.pi * i / 16)) for s, w in ends for i in range(17)]
            points = [ifc.createIfcCartesianPoint((u(x), u(y))) for x, y in ring]
            rings.append(ifc.createIfcPolyline([*points, points[0]]))
        # its plane: x up the slope, y towards the floor, so that the push goes to the right
        solids.append(_push(ifc, ifc.createIfcArbitraryProfileDefWithVoids("AREA", None, rings[0], [rings[1]]), wide, at=spot(0, -drum / 2 - t, wide / 2), axis=-left, ref=up))
    across, (plate, flat) = half + thick / 2, conveyors.FOOT
    for leg in r["legs"]:
        high = leg["height"] - abs(math.tan(tilt)) * conveyors.LEG / 2
        for side in (-1, 1):
            foot = np.array([leg["x"], side * across, 0.0])
            bar((plate, plate), flat, foot, np.array([0, 0, 1.0]), np.array([1.0, 0, 0]))
            bar((conveyors.LEG, conveyors.LEG - 12), high - flat, foot + [0, 0, flat], np.array([0, 0, 1.0]), np.array([1.0, 0, 0]))
        if leg["height"] > 500:  # a tie between the two
            bar((30, 30), 2 * across - conveyors.LEG + 12, np.array([leg["x"], -across + (conveyors.LEG - 12) / 2, high * 0.4]), left, np.array([1.0, 0, 0]))
    if r["motor"]:
        long, wide, high = r["motor"]["size"]
        bar((long, wide), high, np.array([r["motor"]["x"], 0, r["motor"]["top"] - high]), np.array([0, 0, 1.0]), np.array([1.0, 0, 0]))
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids))
    if "material" in f:
        api.material.assign_material(ifc, products=[el], type="IfcMaterial", material=material_named(ifc, f["material"]))
    return el
