"""strength.csv and support_loads.csv: what the job's loads do to its steel columns, beams and braces. This takes the members out of the model (their
sections, ends and what meets what) and frames.py works them out."""
import csv
import fnmatch

import ifcopenshell.util.element as ue
import ifcopenshell.util.placement as up
import ifcopenshell.util.representation as ur
import ifcopenshell.util.unit as uu
import numpy as np

import frames
import framing

GAP = 25.0  # mm: an end this close to another member is fastened to it (an end plate fits in between)
HEAD = ["Case", "Member", "Section", "Length_mm", "Pull_kN", "Push_kN", "Shear_kN", "Moment_strong_kNm", "Moment_weak_kNm", "Twist_kNm", "Stress_MPa", "Use", "Governed_by", "Deflection_mm",
        "Length_over_deflection", "Moves_mm"]
SUPPORTS = ["Case", "Member", "End", "Force_x_kN", "Force_y_kN", "Force_z_kN", "Moment_x_kNm", "Moment_y_kNm", "Moment_z_kNm"]


def _section(p, mm):
    size = lambda k: float(getattr(p, k)) * mm  # noqa: E731
    if p.is_a("IfcIShapeProfileDef"):
        return {"shape": "i", "width": size("OverallWidth"), "depth": size("OverallDepth"), "web": size("WebThickness"), "flange": size("FlangeThickness"), "radius": size("FilletRadius") if p.FilletRadius else 0.0}
    if p.is_a("IfcRectangleHollowProfileDef"):
        return {"shape": "box", "width": size("XDim"), "depth": size("YDim"), "wall": size("WallThickness")}
    if p.is_a("IfcCircleHollowProfileDef"):
        return {"shape": "pipe", "width": 2 * size("Radius"), "depth": 2 * size("Radius"), "wall": size("WallThickness")}
    if p.is_a("IfcCircleProfileDef"):
        return {"shape": "circle", "width": 2 * size("Radius"), "depth": 2 * size("Radius")}
    if p.is_a() == "IfcRectangleProfileDef":
        return {"shape": "rectangle", "width": size("XDim"), "depth": size("YDim")}
    raise ValueError(f"its section ({p.is_a()}) isn't one that can be worked out")


def member(ifc, el):
    """A column or beam as frames.solve wants it."""
    mm = uu.calculate_unit_scale(ifc) * 1000
    rep = ur.get_representation(el, "Model", "Body", "MODEL_VIEW")
    items = [i for r in [ur.resolve_representation(rep)] for i in r.Items] if rep else []
    if len(items) != 1:
        raise ValueError(f"{el.Name}: isn't one straight bar, so its strength can't be worked out")
    item, cuts = items[0], []
    while item.is_a("IfcBooleanResult"):
        cuts.append(item.SecondOperand)
        item = item.FirstOperand
    if not item.is_a("IfcExtrudedAreaSolid"):
        raise ValueError(f"{el.Name}: isn't a bar of one section, so its strength can't be worked out")
    m = up.get_local_placement(el.ObjectPlacement).copy()
    m[:3, 3] *= mm
    if item.Position:
        t = up.get_axis2placement(item.Position)
        t[:3, 3] *= mm
        m = m @ t
    back = np.linalg.inv(t) if item.Position else np.eye(4)  # from the member's axes to its solid's
    ends = [0.0, float(item.Depth) * mm]
    for c in cuts:  # an end cut off upright: where it passes the middle of the section
        if not c.is_a("IfcHalfSpaceSolid"):
            raise ValueError(f"{el.Name}: has a cut-out, so its strength can't be worked out")
        at = up.get_axis2placement(c.BaseSurface.Position)
        point, way = (back @ [*(at[:3, 3] * mm), 1.0])[:3], back[:3, :3] @ at[:3, 2]
        if abs(way[2]) > 1e-6:
            z = float(point @ way / way[2])
            ends[int(abs(z - ends[1]) < abs(z - ends[0]))] = z
    try:
        section = _section(item.SweptArea, mm)
    except ValueError as exc:
        raise ValueError(f"{el.Name}: {exc}") from None
    section["name"] = item.SweptArea.ProfileName or section["shape"]
    turn = m[:3, :3] / np.linalg.norm(m[:3, :3], axis=0)
    return {"name": el.Name, "id": el.GlobalId, "start": m[:3, 3] + turn[:, 2] * ends[0], "length": ends[1] - ends[0], "axes": turn, "section": section, "supports": {}, "loads": [],
            "column": el.is_a("IfcColumn"), "brace": ue.get_predefined_type(el) == "BRACE", "pinned": False}


def _touch(a, b):
    """Does an end of a stop at b (or right beside it)? Bars side by side aren't fastened: one of the same direction has to go on where a ends."""
    along_it = abs(a["axes"][:, 2] @ b["axes"][:, 2]) > 0.999
    w, d = a["section"]["width"] / 2, a["section"]["depth"] / 2
    grid = np.array([(x, y) for x in np.linspace(-w, w, 7) for y in np.linspace(-d, d, 7)])
    for z in (0.0, a["length"]):
        points = a["start"] + a["axes"] @ np.array([0, 0, z]) + grid @ a["axes"][:, :2].T
        seen = (points - b["start"]) @ b["axes"]
        room = np.maximum(np.abs(seen[:, :2]) - (b["section"]["width"] / 2, b["section"]["depth"] / 2), 0)
        if along_it and not (np.abs(seen[:, :2]) < (b["section"]["width"] / 2 - 1, b["section"]["depth"] / 2 - 1)).all(1).any():  # a shared face is still beside it
            continue
        along = np.maximum(np.maximum(-seen[:, 2], seen[:, 2] - b["length"]), 0)
        if np.sqrt((room**2).sum(1) + along**2).min() <= GAP:
            return True
    return False


def meeting(members):
    """Pairs of members of which one ends at the other."""
    boxes = []
    for m in members:
        ends = np.array([m["start"], m["start"] + m["axes"][:, 2] * m["length"]])
        reach = np.hypot(m["section"]["width"], m["section"]["depth"]) / 2 + GAP
        boxes.append((ends.min(0) - reach, ends.max(0) + reach))
    return [(a["id"], b["id"]) for i, a in enumerate(members) for j, b in enumerate(members[:i])
            if (boxes[i][0] <= boxes[j][1]).all() and (boxes[j][0] <= boxes[i][1]).all() and (_touch(a, b) or _touch(b, a))]


def _called(e):
    """Its own name and those of all it is part of: a rafter is in a frame, and that in a hall."""
    while e is not None:
        yield e.Name or ""
        e = ue.get_aggregate(e)


def chosen(ifc, wanted, of=None):
    """The columns, beams and braces a list of names picks; a name may have * in it, or be that of an assembly."""
    every = of if of is not None else [e for kind in ("IfcColumn", "IfcBeam", "IfcMember") for e in ifc.by_type(kind) if e.ObjectType != "HAUNCH"]  # those only make a frame stiffer
    if wanted is None:
        return every
    out = []
    for name in wanted:
        hit = [e for e in every if any(fnmatch.fnmatchcase(n, name) for n in _called(e))]
        if not hit:
            raise ValueError(f"no column, beam or brace is called {name!r}")
        out += [e for e in hit if e not in out]
    return out


def frame(ifc, case):
    """One case of the job as members and joints."""
    try:
        elements = chosen(ifc, case.get("members"))
        members = [member(ifc, e) for e in elements]
        by = {m["id"]: m for m in members}
        for m in members:
            m["pinned"] = not m["column"] and (case["joints"] == "pinned" or m["brace"])
        for name in case.get("pinned", []):
            for e in chosen(ifc, [name], elements):
                by[e.GlobalId]["pinned"] = True
        for name in case.get("held_sideways", []):
            for e in chosen(ifc, [name], elements):
                by[e.GlobalId]["sideways"] = True
        for load in case["loads"]:
            for e in chosen(ifc, load["on"], elements):
                m = by[e.GlobalId]
                if "kn_m" in load:
                    m["loads"].append({"per_mm": tuple(load["kn_m"])})  # 1 kN/m is 1 N/mm
                else:
                    at = load.get("at_mm", m["length"] / 2)
                    if not 0 <= at <= m["length"]:
                        raise ValueError(f"a load at {at:g} mm of {m['name']}, which is {m['length']:.0f} mm long")
                    m["loads"].append({"force": tuple(v * 1000 for v in load["kn"]), "at": float(at)})
        pairs = meeting(members)
        for s in case.get("supports", []):
            for e in chosen(ifc, s["on"], elements):
                for end in ("start", "end") if s["end"] == "both" else (s["end"],):
                    by[e.GlobalId]["supports"][end] = s["kind"]
        if case.get("feet", "pinned") != "none":
            for m in members:
                if m["column"] and "start" not in m["supports"] and not any(_foot(m, by[b if a == m["id"] else a]) for a, b in pairs if m["id"] in (a, b)):
                    m["supports"]["start"] = case.get("feet", "pinned")
    except ValueError as exc:
        raise ValueError(f"strength '{case['name']}': {exc}") from None
    return members, pairs


def _foot(column, other):
    """Does a column stand on another member?"""
    low = {**column, "length": 0.0}
    return _touch(low, other)


def about(case):
    return {"e_mpa": case.get("e_gpa", 210) * 1000, "yield_mpa": case["yield_mpa"], "density": case.get("density_kg_m3", 7850), "factor": case.get("load_factor", 1.5), "buckling": case.get("buckling_factor", 1.0)}


def write(ifc, cases, folder):
    """Both lists for all cases of the job; returns what the verifier needs to prove them."""
    state = []
    with open(folder / "strength.csv", "w", encoding="utf-8", newline="") as one, open(folder / "support_loads.csv", "w", encoding="utf-8", newline="") as two:
        rows, held = csv.writer(one), csv.writer(two)
        rows.writerow(HEAD)
        held.writerow(SUPPORTS)
        for case in cases:
            members, pairs = frame(ifc, case)
            names = {m["id"]: m["name"] for m in members}
            for m in members:
                m["name"] = m["id"]  # names needn't differ, ids do
            try:
                got = frames.solve(members, pairs, about(case))
            except ValueError as exc:
                text = str(exc)
                for i, n in names.items():
                    text = text.replace(i, n)
                raise ValueError(f"strength '{case['name']}': {text}") from None
            for r in got["members"]:
                ratio = r["length"] / r["deflection"] if r["deflection"] > r["length"] / 1e5 else None
                rows.writerow([case["name"], names[r["name"]], r["section"], f"{r['length']:.0f}", *(f"{r[k] / 1000:.3f}" for k in ("pull", "push", "shear")),
                               *(f"{r[k] / 1e6:.3f}" for k in ("moment_strong", "moment_weak", "twist")), f"{r['stress']:.2f}", f"{r['use']:.4f}", r["governs"], f"{r['deflection']:.3f}",
                               f"{ratio:.0f}" if ratio else "", f"{r['moves']:.3f}"])
            for r in got["reactions"]:
                held.writerow([case["name"], names[r["member"]], r["end"], *(f"{v / 1000:.3f}" for v in r["force"]), *(f"{v / 1e6:.3f}" for v in r["moment"])])
            state.append({"case": case["name"], "members": got["state"], "meets": got["meets"], "worst": max(((r["use"], names[r["name"]]) for r in got["members"]), default=None)})
    return state
