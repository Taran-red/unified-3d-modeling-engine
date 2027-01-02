"""An overhead crane as IFC: its runway as an assembly of beams, rails, stops and brackets, and the bridge with its hoist as one transport element. The numbers come from cranes.py."""
import numpy as np
import ifcopenshell.api as api
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.root

import cranes
import framing
from elements import _member, contain, extrusion, material_named, matrix_mm, model_units, num, part_of, set_kind, world_si
from pipework import _flat, _push


def crane(ifc, res, body, f):
    """start_mm and end_mm: the ends of the line in the middle between the rails; rail_top_mm above the storey. Returns the bridge, the runway lies beside it as "NAME runway"."""
    try:
        r = cranes.layout(**cranes.said(lambda v: num(res, v), f, framing.section))
    except ValueError as exc:
        raise ValueError(f"overhead crane '{f['name']}': {exc}") from None
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    home, called = res.element(f["container"]), f["name"]
    a, b = (np.array([num(res, c) for c in f[k]]) for k in ("start_mm", "end_mm"))
    m = matrix_mm([*a, world_si(ifc, home)[2, 3] * 1000], np.degrees(np.arctan2(*(b - a)[::-1])))
    steel = {"material": f["material"]} if "material" in f else {}

    way = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=f"{called} runway", predefined_type="NOTDEFINED")
    way.ObjectType = "Crane runway"
    contain(ifc, home, way)
    api.geometry.edit_object_placement(ifc, product=way, is_si=True, matrix=m)
    plain = []

    def along(name, profile, start, end, top, ifc_class, sort):
        t = np.eye(4)
        t[:3, :3], length, lean = framing.slope(start, end, 0, False)
        t[:3, 3] = np.array([*start, top]) / 1000
        _member(ifc, res, body, {"name": name, "profile": profile, **steel}, ifc_class, way, m @ t, length, sort, lean)

    for p in r["parts"]:
        if p["kind"] == "runway":
            along(f"{called} runway beam {p['bay']} {p['side']}", f["runway"], (p["start"], p["y"]), (p["end"], p["y"]), p["top"], "IfcBeam", "BEAM")
        elif p["kind"] == "bracket":
            along(f"{called} bracket {p['number']} {p['side']}", f["bracket"]["profile"], p["start"], p["end"], p["top"], "IfcBeam", "BEAM")
        elif p["kind"] in ("rail", "stop"):
            (x0, y0, z0), (x1, y1, z1) = p["lo"], p["hi"]
            name = f"{called} rail {p['side']}" if p["kind"] == "rail" else f"{called} stop {p['end']} {p['side']}"
            el = part_of(ifc, way, "IfcMember" if p["kind"] == "rail" else "IfcDiscreteAccessory", name, m @ matrix_mm([0, 0, z0]),
                         extrusion(ifc, body, [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], z1 - z0))
            el.ObjectType = "Crane rail" if p["kind"] == "rail" else "Crane stop"
            plain.append(el)

    el = api.root.create_entity(ifc, ifc_class="IfcTransportElement", name=called)
    el.ObjectType = "Overhead crane" + (f", {num(res, f['capacity_t']):g} t" if "capacity_t" in f else "")
    if ifc.schema != "IFC2X3":
        set_kind(el, "CRANEWAY")
    contain(ifc, home, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    solids = []
    for p in r["parts"]:
        if p["kind"] == "wheel":
            x, y, z = p["at"]
            disc = ifc.createIfcCircleProfileDef("AREA", None, _flat(ifc), u(p["diameter"] / 2))
            solids.append(_push(ifc, disc, p["wide"], at=np.array([x, y - p["wide"] / 2, z]), axis=np.array([0, 1.0, 0]), ref=np.array([1.0, 0, 0])))
        elif p["kind"] in ("carriage", "girder", "hoist", "rope", "hook"):
            lo, hi = np.array(p["lo"]), np.array(p["hi"])
            box = ifc.createIfcRectangleProfileDef("AREA", None, _flat(ifc), *(u(v) for v in (hi - lo)[:2]))
            solids.append(_push(ifc, box, float(hi[2] - lo[2]), at=np.array([*(lo + hi)[:2] / 2, lo[2]]), axis=np.array([0, 0, 1.0]), ref=np.array([1.0, 0, 0])))
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids))
    if steel:
        api.material.assign_material(ifc, products=[el, *plain], type="IfcMaterial", material=material_named(ifc, f["material"]))
    return el
