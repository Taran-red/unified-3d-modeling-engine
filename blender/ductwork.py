"""Ducts and cable ladders as IFC: one system per run, whose members are its straights and bends, each a solid of its own, joined
through ports. Its hangers are accessories beside it, named after it (IFC keeps them out of the system). The numbers come from ducting.py; the verifier measures with ductcheck.py."""
import csv
import math

import numpy as np
import ifcopenshell.api as api
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.root
import ifcopenshell.api.system
import ifcopenshell.api.type
import ifcopenshell.util.element as ue
import ifcopenshell.util.placement as up
import ifcopenshell.util.system as us

import ducting
from elements import contain, declare_radians, material_named, model_units, num, set_kind, world_si
from pipework import _flat, _push, _turn

RUNG = (41.0, 21.0)  # along, high
RUNG_UP = 5.0  # from the underside of the rails to the rungs
STRUT, ROD, BESIDE = 41.0, 10.0, 20.0  # a hanger: the bar under the run, its rods, and how far they stand off its sides
SHEET, LADDER_SHEET = 1.0, 1.5
RADIUS = {"duct": 150.0, "tray": 300.0}
SPACING = {"duct": 2500.0, "tray": 1500.0}

LISTED = []  # the rows of ducts.csv, as the runs are made


def _matrix(at, way, across):
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = across, np.cross(way, across), way, np.asarray(at) / 1000
    m[np.abs(m) < 1e-12] = 0
    return m


def _solids(ifc, p, s):
    """One piece in its own axes: X across, Y up, Z along."""
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    rect = lambda x, y, at=(0, 0): ifc.createIfcRectangleProfileDef("AREA", None, _flat(ifc, *at), u(x), u(y))  # noqa: E731
    w, h, t = s["width"], s["height"], s["sheet"]
    if s["tray"]:
        profiles = [rect(t, h, (side * (w - t) / 2, 0)) for side in (-1, 1)]
    elif s["round"]:
        profiles = [ifc.createIfcCircleHollowProfileDef("AREA", None, _flat(ifc), u(w / 2), u(t))]
    else:
        profiles = [ifc.createIfcRectangleHollowProfileDef("AREA", None, _flat(ifc), u(w), u(h), u(t), None, None)]
    axes = np.array([p["across"], p["up"], p["way"]])
    if p["kind"] == "straight":
        long = float(np.linalg.norm(p["end"] - p["start"]))
        solids, spot = [_push(ifc, x, long) for x in profiles], lambda k: (np.array([0, 0, long * k]), np.eye(3))
    else:
        centre, axis, angle = axes @ (p["centre"] - p["start"]), axes @ p["axis"], math.radians(p["angle"])
        long = angle * p["radius"]
        solids = [_turn(ifc, x, angle, centre=centre, way=axis) for x in profiles]

        def spot(k):
            turn = np.array([ducting._turned(v, axis, angle * k) for v in np.eye(3)])
            return centre + ducting._turned(-centre, axis, angle * k), turn
    if s["tray"]:
        n = math.ceil(long / s["rungs"] - 1e-9)
        for i in range(n):
            at, (x, y, z) = spot((i + 0.5) / n)
            solids.append(_push(ifc, rect(w - 2 * t, RUNG[1]), RUNG[0], at=at + y * (RUNG_UP + RUNG[1] / 2 - h / 2) - z * RUNG[0] / 2, axis=z, ref=x))
    return solids


def _type(ifc, kind, name, tray, material):
    """The type that pieces of one size share."""
    cls = f"Ifc{'CableCarrier' if tray else 'Duct'}{'Segment' if kind == 'straight' else 'Fitting'}Type"
    what = "BEND" if kind == "bend" else "CABLELADDERSEGMENT" if tray else "RIGIDSEGMENT"
    for t in ifc.by_type(cls):
        if t.Name == name and [m.Name for m in ue.get_materials(t)] == ([material] if material else []):
            return t
    made = api.root.create_entity(ifc, ifc_class=cls, name=name, predefined_type=what)
    if material:
        api.material.assign_material(ifc, products=[made], type="IfcMaterial", material=material_named(ifc, material))
    return made


def _put(ifc, body, home, el, m, solids):
    contain(ifc, home, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids))


def _run(ifc, res, body, f, tray):
    n = lambda k, usual=None: num(res, f[k]) if k in f else usual  # noqa: E731
    what, word = ("cable_tray", "tray") if tray else ("duct", "duct")
    home = res.element(f["container"])
    floor = world_si(ifc, home)[2, 3] * 1000
    points = [np.array([num(res, c) for c in p]) + [0, 0, floor] for p in f["path_mm"]]
    around = n("diameter_mm")
    s = {"tray": tray, "round": around is not None, "width": around or n("width_mm"), "height": around or n("height_mm", 100.0),
         "sheet": LADDER_SHEET if tray else n("sheet_mm", SHEET), "rungs": n("rungs_mm", 300.0)}
    top = n("hang_from_mm")
    try:
        r = ducting.layout(points, s["width"], s["height"], n("radius_mm", RADIUS[word]), n("support_mm", SPACING[word]), None if top is None else top + floor, round_=s["round"])
    except ValueError as exc:
        raise ValueError(f"{what} '{f['name']}': {exc}") from None
    declare_radians(ifc)
    size = f"{s['width']:g} dia" if s["round"] else f"{s['width']:g} x {s['height']:g}"
    system = api.system.add_system(ifc)
    system.Name = f["name"]
    if ifc.schema != "IFC2X3" and system.is_a("IfcDistributionSystem"):
        system.PredefinedType = "ELECTRICAL" if tray else "VENTILATION"
    els, ports, count = [], [], {"straight": 0, "bend": 0}
    for p in r["pieces"]:
        count[p["kind"]] += 1
        part = "Segment" if p["kind"] == "straight" else "Fitting"
        el = api.root.create_entity(ifc, ifc_class=f"IfcFlow{part}" if ifc.schema == "IFC2X3" else f"Ifc{'CableCarrier' if tray else 'Duct'}{part}",
                                    name=f"{f['name']} {word if p['kind'] == 'straight' else 'bend'} {count[p['kind']]}")
        if ifc.schema != "IFC2X3":
            set_kind(el, "BEND" if p["kind"] == "bend" else "CABLELADDERSEGMENT" if tray else "RIGIDSEGMENT")
        name = f"Cable ladder {size}" if tray else f"Duct {size} x {s['sheet']:g}"
        if p["kind"] == "bend":
            name += f", bend {p['angle']:.0f} deg{'' if abs(p['axis'][2]) > 0.7 else ' up or down'}"
        api.type.assign_type(ifc, related_objects=[el], relating_type=_type(ifc, p["kind"], name, tray, f.get("material")))
        _put(ifc, body, home, el, _matrix(p["start"], p["way"], p["across"]), _solids(ifc, p, s))
        mine = []
        for at, way, across, _ in ducting.ends(p):
            port = api.system.add_port(ifc)
            port.Name = f"{el.Name} port {len(mine) + 1}"
            api.system.assign_port(ifc, element=el, port=port)
            api.geometry.edit_object_placement(ifc, product=port, matrix=_matrix(at, way, across), is_si=True)
            mine.append(port)
        els.append(el)
        ports.append(mine)
    for (_, out), (into, _) in zip(ports, ports[1:]):
        api.system.connect_port(ifc, out, into, direction="SOURCE")
    ports[0][0].FlowDirection, ports[-1][1].FlowDirection = "SINK", "SOURCE"
    api.system.assign_system(ifc, products=els, system=system)
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    for i, hung in enumerate(r["hangers"], 1):
        el = api.root.create_entity(ifc, ifc_class="IfcDiscreteAccessory", name=f"{f['name']} hanger {i}", predefined_type="HANGER")
        half = s["width"] / 2 + BESIDE
        under = -s["height"] / 2  # its own axes: X across, Y up, Z along
        bar = ifc.createIfcRectangleProfileDef("AREA", None, _flat(ifc), u(STRUT), u(STRUT))
        rod = ifc.createIfcCircleProfileDef("AREA", None, _flat(ifc), u(ROD / 2))
        solids = [_push(ifc, bar, 2 * (half + BESIDE), at=(-half - BESIDE, under - STRUT / 2, 0), axis=(1, 0, 0), ref=(0, 1, 0)),
                  *(_push(ifc, rod, hung["rod"], at=(side * half, under, 0), axis=(0, 1, 0), ref=(1, 0, 0)) for side in (-1, 1))]
        _put(ifc, body, home, el, _matrix(hung["at"], hung["way"], hung["across"]), solids)
    LISTED.extend(_rows(f["name"], "Cable ladder" if tray else "Duct", size, r))
    return system


def _rows(name, kind, size, r):
    long = sorted((float(np.linalg.norm(np.subtract(p["end"], p["start"]))) for p in r["pieces"] if p["kind"] == "straight"), reverse=True)
    row = lambda item, n, unit="pcs", cuts="": {"Run": name, "Kind": kind, "Size": size, "Item": item, "Quantity": n, "Unit": unit, "Cut lengths (mm)": cuts}  # noqa: E731
    bends = [f"Bend {p['angle']:.0f} deg{'' if abs(p['axis'][2]) > 0.7 else ' up or down'}" for p in r["pieces"] if p["kind"] == "bend"]
    return [row("Straight", f"{sum(long) / 1000:.3f}", "m", "; ".join(f"{v:.0f}" for v in long)), *(row(b, bends.count(b)) for b in sorted(set(bends))),
            *([row("Hanger", len(r["hangers"]))] if r["hangers"] else [])]


def write_list(path):
    """ducts.csv: for every run that this job made its metres with the cut lengths, its bends and its hangers."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["Run", "Kind", "Size", "Item", "Quantity", "Unit", "Cut lengths (mm)"])
        w.writeheader()
        w.writerows(LISTED)
    return len(LISTED)


def length(ifc, el):
    """How long a straight piece is, between its ports, in the model's units (the quantity rules leave a cable carrier's empty)."""
    a, b = (up.get_local_placement(p.ObjectPlacement)[:3, 3] for p in us.get_ports(el))
    return float(np.linalg.norm(b - a))


def duct(ifc, res, body, f):
    """A rectangular (width_mm, height_mm) or round (diameter_mm) duct along path_mm, the middle of its section, heights above its storey."""
    return _run(ifc, res, body, f, False)


def cable_tray(ifc, res, body, f):
    """A cable ladder along path_mm: two side rails and rungs between them."""
    return _run(ifc, res, body, f, True)
