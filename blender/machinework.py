"""Pumps, exchangers and equipment from simple shapes as one IFC element each: exact solids, and flanged nozzles that pipes start from. The numbers come from
machines.py."""
import math

import numpy as np
import ifcopenshell.api as api
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.pset
import ifcopenshell.api.root

import machines
from elements import contain, material_named, model_units, num, world_si
from pipework import _axes, _flat, _outline, _push, _turn
from vesselwork import MADE, bolt_way, flange_on

KINDS = {  # (IFC4 class, its PredefinedType, IFC2X3 class)
    "pump": ("IfcPump", "ENDSUCTION", "IfcFlowMovingDevice"), "exchanger": ("IfcHeatExchanger", "SHELLANDTUBE", "IfcEnergyConversionDevice"),
    "relief": ("IfcValve", "PRESSURERELIEF", "IfcFlowController"),
    "compressor": ("IfcCompressor", None, "IfcFlowMovingDevice"), "filter": ("IfcFilter", None, "IfcFlowTreatmentDevice"), "machine": ("IfcBuildingElementProxy", None, "IfcBuildingElementProxy")}


def kind_of(f):
    return next((k for k in ("pump", "exchanger", "relief") if k in f), f.get("kind", "machine"))


def side_of(ifc, guid, at):
    """Which side of an exchanger made here a pipe's end (world, mm) meets: its channel, behind the tubesheet, or its shell. None for anything else."""
    if MADE.get(guid) != "exchanger":
        return None
    m = world_si(ifc, ifc.by_guid(guid))
    return "tube" if float((np.asarray(at, float) / 1000 - m[:3, 3]) @ m[:3, 0]) < 0 else "shell"


def _solid(ifc, s):
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    if s["kind"] == "box":
        size, middle = s["hi"] - s["lo"], (s["lo"] + s["hi"]) / 2
        return _push(ifc, ifc.createIfcRectangleProfileDef("AREA", None, _flat(ifc), u(size[0]), u(size[1])), size[2], at=(middle[0], middle[1], s["lo"][2]))
    long = float(np.linalg.norm(s["end"] - s["start"]))
    way = (s["end"] - s["start"]) / long
    side = np.array([0, 0, 1.0]) if abs(way[2]) < 0.9 else np.array([1.0, 0, 0])
    a, b = s["ends"]
    if a == b:
        return _push(ifc, ifc.createIfcCircleProfileDef("AREA", None, _flat(ifc), u(a / 2)), long, at=s["start"], axis=way, ref=side)
    return _turn(ifc, _outline(ifc, [(0, 0), (a / 2, 0), (b / 2, long), (0, long)]), 2 * math.pi, at=s["start"], axis=np.cross(side, way), ref=side)


def _nozzle(ifc, n):
    size, way = n["size"], n["facing"]
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    tube = ifc.createIfcCircleHollowProfileDef("AREA", size["name"], _flat(ifc), u(size["od"] / 2), u(size["wall"]))
    return [_push(ifc, tube, float((n["face"] - n["start"]) @ way) - n["neck"], at=n["start"], axis=way, ref=bolt_way(n)), *flange_on(ifc, n)]


def equipment(ifc, res, body, f):
    """One pump, exchanger or other machine with its nozzles, standing at a place on a storey."""
    r, kind = machines.layout(lambda v: num(res, v), f), kind_of(f)
    cls, sort, old = KINDS[kind]
    el = api.root.create_entity(ifc, ifc_class=old if ifc.schema == "IFC2X3" else cls, name=f["name"])
    if sort and ifc.schema != "IFC2X3":
        el.PredefinedType = sort
    home = res.element(f["container"])
    contain(ifc, home, el)
    turn = math.radians(num(res, f.get("direction_deg", 0)))
    m = np.eye(4)
    m[:2, :2] = [[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]]
    x, y = (num(res, c) for c in f["at_mm"])
    m[:3, 3] = [x / 1000, y / 1000, float(world_si(ifc, home)[2, 3]) + num(res, f.get("base_mm", 0)) / 1000]
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    solids = [*(_solid(ifc, s) for s in r["solids"]), *(q for n in r["nozzles"] for q in _nozzle(ifc, n))]
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids))
    if "material" in f:
        api.material.assign_material(ifc, products=[el], type="IfcMaterial", material=material_named(ifc, f["material"]))
    MADE[el.GlobalId] = "box" if kind == "machine" else kind  # what a P&ID draws it as
    pset = api.pset.add_pset(ifc, product=el, name="BlenderMCP_Equipment")
    api.pset.edit_pset(ifc, pset=pset, properties={"Kind": "relief valve" if kind == "relief" else kind, **{k: v for k, v in (("Orifice", f.get("relief", {}).get("orifice")), ("SetPressureBarg", num(res, f["relief"]["set_barg"]) if "set_barg" in f.get("relief", {}) else None)) if v is not None}, **({"Nozzles": "; ".join(f"{n['name']} {n['size']['name']} {n['standard']}" for n in r["nozzles"])} if r["nozzles"] else {})})
    return el
