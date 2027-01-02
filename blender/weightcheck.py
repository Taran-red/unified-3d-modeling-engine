"""The verifier's own weights: groups, metal, contents and centres of gravity found again in the finished model and held against weights.csv.

What a pipe piece holds follows from its open ends (a cone between two, a piece of a ring round a corner, a cross of two bores in a tee), what a vessel holds from the body its shell
is hollowed with in the model. Shares no code with weights.py, its table of densities included."""
import csv
import math

import numpy as np

import pipecheck

LIGHT = {"Valve", "Pump", "HeatExchanger", "FlowInstrument", "Sensor", "Actuator"}  # only their outline is modelled
RUSTLESS = {"1.4301": 7.9, "1.4307": 7.9, "1.4541": 7.9, "1.4401": 8.0, "1.4404": 8.0, "1.4571": 8.0, "1.4462": 7.8}
KG, KG_LEAST, OFF, OFF_SHARE = 0.01, 0.2, 5.0, 0.003


def tonnes_per_m3(name):
    if not name:
        return None
    if name in RUSTLESS:
        return RUSTLESS[name]
    if name[0] == "C" and name.count("/") == 1 and name[1:].replace("/", "").isdigit():
        return 2.5
    if name.lower() == "steel" or (name[0] in "SP" and name[1:4].isdigit() and name.upper() == name):
        return 7.85
    return None


def _all_meshes(ifc, els, kernel, settings):
    """{element id: (verts mm in the model's axes, faces)}, several at a time."""
    import os
    found, it = {}, kernel.iterator(settings, ifc, os.cpu_count() or 1, include=els) if els else None
    more = it is not None and it.initialize()
    while more:
        shape = it.get()
        f = np.array(shape.geometry.faces).reshape(-1, 3)
        if len(f):
            found[shape.id] = (np.array(shape.geometry.verts).reshape(-1, 3) * 1000, f)
        more = it.next()
    return found


def bulk(v, f):
    """(mm3, middle), cut into tetrahedra from one corner of the mesh."""
    o = v[0]
    p, q, r = v[f[:, 0]] - o, v[f[:, 1]] - o, v[f[:, 2]] - o
    six = (p * np.cross(q, r)).sum(1)
    return abs(six.sum()) / 6, o + ((p + q + r) * six[:, None]).sum(0) / (4 * six.sum())


def bore_of(ends):
    """(mm3, middle) between the open ends of one pipe piece; None when they don't tell."""
    if len(ends) == 2:
        a, b = ends
        r, s, gap = a["bore"] / 2, b["bore"] / 2, b["at"] - a["at"]
        turn = math.acos(max(-1.0, min(1.0, float(-a["facing"] @ b["facing"]))))
        long = float(np.linalg.norm(gap))
        if turn < 1e-3:
            whole = r * r + r * s + s * s
            return math.pi * abs(float(gap @ b["facing"])) * whole / 3, a["at"] + gap * (r * r + 2 * r * s + 3 * s * s) / (4 * whole)
        radius = long / (2 * math.sin(turn / 2))
        inwards = (a["facing"] + b["facing"]) / np.linalg.norm(a["facing"] + b["facing"])
        centre = (a["at"] + b["at"]) / 2 + inwards * radius * math.cos(turn / 2)
        out = 2 * radius * math.sin(turn / 2) / turn * (1 + r * r / (4 * radius * radius))
        return math.pi * r * r * radius * turn, centre - inwards * out
    if len(ends) == 3:
        i, j = min(((i, j) for i in range(3) for j in range(i)), key=lambda p: float(ends[p[0]]["facing"] @ ends[p[1]]["facing"]))
        side = ends[3 - i - j]
        a, b, r, s = ends[i], ends[j], ends[i]["bore"] / 2, side["bore"] / 2
        long, way = float(np.linalg.norm(b["at"] - a["at"])), side["facing"]
        meet = float((side["at"] - a["at"]) @ way)  # from the middle line of the run to the end of the branch
        x = (np.arange(4000) + 0.5) / 4000 * 2 * s - s
        strip, low = 2 * np.sqrt(np.maximum(s * s - x * x, 0)) * (2 * s / 4000), np.sqrt(np.maximum(r * r - x * x, 0))
        branch, lift = float((strip * (meet - low)).sum()), float((strip * (meet * meet - low * low) / 2).sum())
        run, foot = math.pi * r * r * long, side["at"] - way * meet
        return run + branch, (run * (a["at"] + b["at"]) / 2 + branch * foot + way * lift) / (run + branch)
    return None


def _hollowed_with(el):
    """The body a vessel's shell is hollowed out with: the second half of the innermost cut of its first solid."""
    for rep in el.Representation.Representations:
        for item in rep.Items:
            cut = item.TreeRootExpression if item.is_a("IfcCsgSolid") else item
            while cut.is_a("IfcBooleanResult") and cut.FirstOperand.is_a("IfcBooleanResult"):
                cut = cut.FirstOperand
            if cut.is_a("IfcBooleanResult") and cut.Operator == "DIFFERENCE" and cut.SecondOperand.is_a("IfcRevolvedAreaSolid"):
                return cut.SecondOperand
    return None


def _named(el, words):
    return any(el.is_a("Ifc" + w) for w in words)


def _dry(el):
    """Is it a piece of duct or cable carrier, which nothing fills? IFC2X3 says so only in its type."""
    kinds = [r.RelatingType for r in el.IsDefinedBy if r.is_a("IfcRelDefinesByType")] if not hasattr(el, "IsTypedBy") else [r.RelatingType for r in el.IsTypedBy]
    words = {"DuctSegment", "DuctFitting", "CableCarrierSegment", "CableCarrierFitting", "CableSegment"}
    return _named(el, words) or any(_named(k, {w + "Type" for w in words}) for k in kinds)


def _home(el, line_of):
    """(group, kind) of an element."""
    if el.id() in line_of:
        return line_of[el.id()]
    top = None
    up = next((r.RelatingObject for r in el.Decomposes or []), None)
    while up is not None and up.is_a("IfcElementAssembly"):
        top, up = up, next((r.RelatingObject for r in up.Decomposes or []), None)
    if _named(el, {"DistributionElement", "TransportElement"}) or (top is None and _named(el, {"BuildingElementProxy"})):
        return el.Name or el.GlobalId, "equipment"
    return (top.Name or top.GlobalId, "structure") if top is not None else ("Loose parts", "structure")


def _made_of(el):
    import ifcopenshell.util.element as ue
    m = ue.get_material(el, should_skip_usage=True)
    if m is None:
        return None
    if m.is_a("IfcMaterial"):
        return m.Name
    return " + ".join(dict.fromkeys(x.Name for x in ue.get_materials(el) if x is not None))


def expected(ifc, asked, mesh_of=None):
    """{(group, material): {"kind", "parts", "kg", "full", "at", "full_at", "without"}}, and problems on the way."""
    import ifcopenshell.geom as kernel
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu
    from common import solids_only
    problems, table, line_of = [], {}, {}
    fine, loose = solids_only(kernel.settings(), ifc), kernel.settings()
    fine.set("use-world-coords", True)
    for s in (fine, loose):
        s.set("mesher-angular-deflection", 0.08)
    for rel in ifc.by_type("IfcRelAssignsToGroup"):
        mine = [o for o in rel.RelatedObjects if o.is_a("IfcElement")] if rel.RelatingGroup.is_a("IfcSystem") else []
        dry = [_dry(o) for o in mine]
        if any(_named(o, {"PipeSegment", "FlowSegment"}) and not d for o, d in zip(mine, dry)):
            line_of.update({o.id(): (rel.RelatingGroup.Name, "line") for o in mine})
        elif any(dry):
            line_of.update({o.id(): (rel.RelatingGroup.Name, "duct") for o in mine})
    dense, given = asked.get("materials", {}), asked.get("items", {})
    els = [e for e in ifc.by_type("IfcElement") if e.Representation and not e.is_a("IfcFeatureElement")]
    meshes = _all_meshes(ifc, els, kernel, fine)
    for el in els:
        if el.id() not in meshes:
            continue
        v, f = meshes[el.id()]
        group, kind = _home(el, line_of)
        said, outline = given.get(el.Name, {}), _named(el, LIGHT) or el.is_a("IfcTransportElement") and "crane" in (el.ObjectType or "").lower()
        said = said if isinstance(said, dict) else {"empty_kg": said}
        name, pipe = _made_of(el), kind == "line" and not outline
        key = (group, "line") if kind == "line" and outline else (group, name or ("Steel (assumed)" if pipe else ""))
        row = table.setdefault(key, {"kind": kind, "parts": 0, "empty": [], "held": [], "without": []})
        row["parts"] += 1
        volume, middle = bulk(v, f)
        weight = dense[name] / 1000 if name in dense else tonnes_per_m3(name) if name else 7.85 if pipe else None
        if "empty_kg" in said:
            empty = said["empty_kg"]
        elif weight is None or outline:
            row["without"].append(el.Name or el.GlobalId)
            continue
        else:
            empty = volume * weight / 1e6
        row["empty"].append((empty, middle))
        fill = said.get("contents_kg_m3", asked.get("contents_kg_m3", 1000)) / 1e9
        if "full_kg" in said:
            row["held"].append((said["full_kg"] - empty, middle))
        elif pipe:
            got = bore_of(pipecheck.mouths(*(mesh_of(el) if mesh_of else (v, f))))
            if got is None:
                problems.append(f"{el.Name}: what it holds can't be told from its open ends")
            else:
                row["held"].append((got[0] * fill, got[1]))
        elif (body := _hollowed_with(el)) is not None and "Unified3D_Vessel" in {r.RelatingPropertyDefinition.Name for r in el.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")}:
            g = kernel.create_shape(loose, body)
            iv, iff = np.array(g.verts).reshape(-1, 3) * 1000, np.array(g.faces).reshape(-1, 3)
            m = np.array(up.get_local_placement(el.ObjectPlacement), float)
            room, at = bulk(iv, iff)
            row["held"].append((room * fill, m[:3, :3] @ at + m[:3, 3] * uu.calculate_unit_scale(ifc) * 1000))
    for (group, name) in [k for k in table if k[1] == "line"]:  # valves and gauges go with the first pipe material of their line
        row = table.pop((group, name))
        home = next((k for k in sorted(table) if k[0] == group), (group, "Steel (assumed)"))
        to = table.setdefault(home, {"kind": "line", "parts": 0, "empty": [], "held": [], "without": []})
        for k in ("parts", "empty", "held", "without"):
            to[k] += row[k]
    return table, problems


def _sum(parts):
    kg = sum(p[0] for p in parts)
    return kg, (sum(p[0] * np.asarray(p[1]) for p in parts) / kg if kg > 0 else None)


def compare(row, want, size):
    """What is wrong in one row of the list."""
    out, who = [], f"{row['Group']} {row['Material']}".strip()
    if row["Kind"] != want["kind"]:
        out.append(f"{who}: listed as {row['Kind']}, it is {want['kind']}")
    if row["Parts"] != str(want["parts"]):
        out.append(f"{who}: {row['Parts']} parts listed, {want['parts']} found")
    left = sorted(x for x in row["Not_weighed"].split("; ") if x)
    if row["Group"] != "Total" and left != sorted(want["without"]):
        out.append(f"{who}: listed as not weighed {left}, it is {sorted(want['without'])}")
    for word, key, parts in (("empty", "", want["empty"]), ("full", "Full_", want["empty"] + want["held"])):
        kg, at = _sum(parts)
        cell = row["Full_kg" if key else "Empty_kg"]
        if at is None or not cell:
            if (at is None) != (not cell):
                out.append(f"{who}: {word} {cell or 'nothing'} listed, {kg:.1f} kg found")
            continue
        if abs(float(cell) - kg) > max(KG_LEAST, KG * kg):
            out.append(f"{who}: {word} {cell} kg listed, {kg:.1f} found")
        try:
            off = np.abs(np.array([float(row[f"{key}{c}_mm"]) for c in "XYZ"]) - at).max()
        except ValueError:
            off = math.inf
        if off > max(OFF, OFF_SHARE * size):
            out.append(f"{who}: the centre of gravity {word} is {off:.0f} mm off")
    return out


def check(ifc, file, asked, mesh_of=None):
    """(problems, warnings, what to report). mesh_of: (verts mm, faces) of an element that is already measured, for its open ends."""
    want, problems = expected(ifc, asked, mesh_of)
    with open(file, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    everything = {"kind": "total", "without": [], **{k: [p for w in want.values() for p in w[k]] for k in ("empty", "held")}, "parts": sum(w["parts"] for w in want.values())}
    seen = set()
    for row in rows:
        key = (row["Group"], row["Material"])
        w = everything if row["Kind"] == "total" else want.get(key)
        if w is None or key in seen:
            problems.append(f"{' '.join(key).strip()}: {'listed twice' if key in seen else 'nothing like it in the model'}")
            continue
        seen.add(key)
        points = np.array([p[1] for p in w["empty"] + w["held"]]).reshape(-1, 3)
        problems += compare(row, w, float(np.ptp(points, axis=0).max()) if len(points) else 0.0)
    problems += [f"{' '.join(k).strip()}: not in the list" for k in want if k not in seen]
    if not rows or rows[-1]["Kind"] != "total":
        problems.append("there is no total")
    left = sorted(x for w in want.values() for x in w["without"])
    empty, full = _sum(everything["empty"])[0], _sum(everything["empty"] + everything["held"])[0]
    warnings = [f"not weighed, give their weight in outputs.weights.items: {', '.join(left[:12])}{f' and {len(left) - 12} more' if len(left) > 12 else ''}"] if left else []
    return problems, warnings, {"empty_kg": round(float(empty), 1), "full_kg": round(float(full), 1), "groups": len(want), "not_weighed": len(left)}
