"""Tanks, vessels and silos as one IFC element each: shell, nozzles with their flanges, and legs, skirt or saddles, as exact solids. The numbers come from vessels.py."""
import math

import numpy as np
import ifcopenshell.api as api
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.pset
import ifcopenshell.api.root

import piping
import vessels
from elements import contain, material_named, model_units, num, set_kind, world_si
from pipework import _axes, _disc, _flat, _outline, _push, _turn

KINDS = {"tank": "STORAGE", "vessel": "PRESSUREVESSEL", "silo": "STORAGE", "column": "PRESSUREVESSEL"}


def _curve(ifc, r, inside):
    """Half the vessel's section as a closed profile, x from the middle line and y along it: its whole body, or its hollow."""
    less, long = r["wall"] if inside else 0.0, r["shell"]["long"]
    side = r["diameter"] / 2 - less

    def end(e, zero, way):
        """One end from the shell to the middle line: [(from, to, the arc's middle and radius or None)]."""
        put = lambda p: (p[0], zero + way * p[1])  # noqa: E731
        if e["arcs"]:
            near = lambda arc, p: put(np.array(arc["middle"]) + (np.array(p) - arc["middle"]) * (1 - less / arc["radius"]))  # noqa: E731
            return [(near(arc, arc["start"]), near(arc, arc["end"]), (put(arc["middle"]), arc["radius"] - less)) for arc in e["arcs"]]
        points = [put(p) for p in e["inner" if inside else "outer"]]
        if points[-1][0] > 0:
            points.append((0.0, points[-1][1]))
        return [(a, b, None) for a, b in zip(points, points[1:])]
    low = [(b, a, arc) for a, b, arc in end(r["ends"][0], 0.0, -1.0)[::-1]]
    high = end(r["ends"][1], long, 1.0)
    path = [*low, (low[-1][1], high[0][0], None), *high, (high[-1][1], low[0][0], None)]  # out, up the side, in, and back down the middle line
    assert abs(low[-1][1][0] - side) < 1e-6
    point = lambda p: ifc.createIfcCartesianPoint([float(model_units(ifc, c)) for c in p])  # noqa: E731
    pieces = []
    for a, b, arc in path:
        if math.dist(a, b) < 1e-6:
            continue
        if arc:
            circle = ifc.createIfcCircle(_flat(ifc, *arc[0]), float(model_units(ifc, arc[1])))
            piece = ifc.createIfcTrimmedCurve(circle, [point(a)], [point(b)], True, "CARTESIAN")
        else:
            piece = ifc.createIfcPolyline([point(a), point(b)])
        pieces.append(ifc.createIfcCompositeCurveSegment("CONTINUOUS", True, piece))
    return ifc.createIfcArbitraryClosedProfileDef("AREA", None, ifc.createIfcCompositeCurve(pieces, False))


def bolt_way(n):
    """The way from a nozzle's middle to one of its bolt holes: holes on both sides of the middle line, as pipes expect."""
    way, count = n["facing"], piping.FLANGES[n["standard"]][n["size"]["dn"]][3]
    up = np.array([0, 0, 1.0]) if abs(way[2]) < 0.9 else np.array([1.0, 0, 0])
    return up * math.cos(math.pi / count) + np.cross(way, up) * math.sin(math.pi / count)


def flange_on(ifc, n):
    """A nozzle's flange with its neck."""
    size, way, hole = n["size"], n["facing"], bolt_way(n)
    bore = size["od"] - 2 * size["wall"]
    _, thick, _, _, _, reach, wide = piping.FLANGES[n["standard"]][size["dn"]]
    end = 0.15 * reach
    outline = [(bore / 2, thick), (wide / 2, thick), (size["od"] / 2, reach - end), (size["od"] / 2, reach), (bore / 2, reach)]
    return [_disc(ifc, {"standard": n["standard"]}, size, at=n["face"], axis=-way, ref=hole),
            _turn(ifc, _outline(ifc, outline), 2 * math.pi, at=n["face"], axis=np.cross(hole, -way), ref=hole)]


def _solids(ifc, r):
    """Every solid of the vessel, in the job's axes."""
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    rod = lambda d: ifc.createIfcCircleProfileDef("AREA", None, _flat(ifc), u(d / 2))  # noqa: E731
    tube = lambda d, wall: ifc.createIfcCircleHollowProfileDef("AREA", None, _flat(ifc), u(d / 2), u(wall))  # noqa: E731
    less = lambda a, b: ifc.createIfcBooleanResult("DIFFERENCE", a, b)  # noqa: E731
    whole = lambda a: ifc.createIfcCsgSolid(a)  # noqa: E731
    upright = {"at": (0, 0, r["middle"]), "axis": (0, 0, -1), "ref": (0, 1, 0)} if r["lying"] else {"at": (0, 0, r["shell"]["low"]), "axis": (0, -1, 0), "ref": (1, 0, 0)}
    body = lambda inside: _turn(ifc, _curve(ifc, r, inside), 2 * math.pi, **upright)  # noqa: E731
    shell, items = less(body(False), body(True)), []
    d = r["diameter"]
    for n in r["nozzles"]:
        size, way, neck = n["size"], n["facing"], n["neck"]
        bore, long = size["od"] - 2 * size["wall"], float(np.linalg.norm(n["face"] - n["start"]))
        hole = bolt_way(n)
        items.append(whole(less(_push(ifc, tube(size["od"], size["wall"]), long - neck, at=n["start"], axis=way, ref=hole), body(False))))
        shell = less(shell, _push(ifc, rod(bore), long, at=n["start"], axis=way, ref=hole))
        items += flange_on(ifc, n)
    s = r["support"]
    box = lambda a, b: ifc.createIfcRectangleProfileDef("AREA", None, _flat(ifc), u(a), u(b))  # noqa: E731
    if s and s["kind"] == "legs":
        plate, thick = s["plate"]
        for leg in s["legs"]:
            t = math.radians(leg["angle"])
            ref = (math.cos(t), math.sin(t), 0)
            items += [_push(ifc, box(plate, plate), thick, at=(*leg["at"], 0), ref=ref),
                      _push(ifc, ifc.createIfcRectangleHollowProfileDef("AREA", None, _flat(ifc), u(s["wide"]), u(s["wide"]), u(max(4.0, s["wide"] / 20)), None, None), s["up"] - thick,
                            at=(*leg["at"], thick), ref=ref)]
    elif s and s["kind"] == "skirt":
        wide, thick = s["ring"]
        items += [_push(ifc, tube(wide, (wide - d) / 2 + 80), thick), _push(ifc, tube(d, s["wall"]), s["up"] - thick, at=(0, 0, thick))]
    elif s:
        top = r["middle"] - d / 4 - s["plate"]  # where 120 degrees of the shell rest on it
        for q in s["saddles"]:
            items += [_push(ifc, box(s["wide"] + 60, s["across"] + 100), s["plate"], at=(q["at"], 0, 0)),
                      whole(less(_push(ifc, box(s["wide"], s["across"]), top, at=(q["at"], 0, s["plate"])), body(False)))]
    return [whole(shell), *items]


MADE = {}  # GlobalId of a vessel made in this job -> what a P&ID draws it as


def vessel(ifc, res, body, f):
    """One tank, vessel or silo with its nozzles, standing at a place on a storey."""
    r = vessels.layout(**vessels.read(lambda v: num(res, v), f))
    old, kind = ifc.schema == "IFC2X3", f.get("kind", "tank")
    el = api.root.create_entity(ifc, ifc_class="IfcFlowStorageDevice" if old else "IfcTank", name=f["name"])
    if not old:
        set_kind(el, KINDS[kind])
    home = res.element(f["container"])
    contain(ifc, home, el)
    turn = math.radians(num(res, f.get("direction_deg", 0)))
    m = np.eye(4)
    m[:2, :2] = [[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]]
    x, y = (num(res, c) for c in f["at_mm"])
    m[:3, 3] = [x / 1000, y / 1000, float(world_si(ifc, home)[2, 3]) + num(res, f.get("base_mm", 0)) / 1000]
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SolidModel", _solids(ifc, r)))
    if "material" in f:
        api.material.assign_material(ifc, products=[el], type="IfcMaterial", material=material_named(ifc, f["material"]))
    MADE[el.GlobalId] = "silo" if kind == "silo" else "drum" if r["lying"] else kind
    pset = api.pset.add_pset(ifc, product=el, name="BlenderMCP_Vessel")
    api.pset.edit_pset(ifc, pset=pset, properties={"Kind": kind, "OutsideDiameterMm": r["diameter"], "ShellMm": r["shell"]["long"], "WallMm": r["wall"], "HoldsM3": round(r["holds_m3"], 3),
                                                   **({"Nozzles": "; ".join(f"{n['name']} {n['size']['name']} {n['standard']}" for n in r["nozzles"])} if r["nozzles"] else {})})
    return el
