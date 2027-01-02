"""weights.csv: what every pipe line, piece of equipment and structure weighs, empty and full, and where its centre of gravity is.

The metal is measured on the solids; what a pipe, fitting or vessel holds is the room behind its inward skins. Valves, pumps, exchangers, gauges and cranes are modelled by their
outlines only, so their weight has to come from the job; what nobody gave is named in the list and left out of the sums. Not in it: bolts, gaskets, insulation.
Densities: steel 7850 (EN 1991-1-1, EN 10025), stainless by EN 10088-1, reinforced concrete 2500 kg/m3. The verifier finds all of it again with weightcheck.py."""
import csv
import math
import re

import numpy as np

HEAD = ["Group", "Kind", "Material", "Parts", "Empty_kg", "Full_kg", "X_mm", "Y_mm", "Z_mm", "Full_X_mm", "Full_Y_mm", "Full_Z_mm", "Not_weighed"]
WATER = 1000.0
STEEL = 7850.0
ASSUMED = "Steel (assumed)"
STAINLESS = {"1.4301": 7900.0, "1.4307": 7900.0, "1.4541": 7900.0, "1.4401": 8000.0, "1.4404": 8000.0, "1.4571": 8000.0, "1.4462": 7800.0}
SOLID = [(re.compile(r"^(S|P)\d{3}[A-Z0-9+ ]*$"), STEEL), (re.compile(r"^C\d+/\d+$"), 2500.0), (re.compile(r"^steel$", re.I), STEEL)]
OUTLINES = ("IfcValve", "IfcPump", "IfcHeatExchanger", "IfcFlowInstrument", "IfcSensor", "IfcActuator")
SHARP = math.cos(math.radians(25))


def _outline(el):
    return any(el.is_a(c) for c in OUTLINES) or el.is_a("IfcTransportElement") and (el.ObjectType or "").startswith("Overhead crane")


def density(name, own):
    """kg/m3 of a material by its name: the job's own first; None when the name doesn't say."""
    if name in own:
        return float(own[name])
    if name in STAINLESS:
        return STAINLESS[name]
    return next((d for like, d in SOLID if like.match(name or "")), None)


def _six(v, f):
    a, b, c = (v[f[:, i]] for i in range(3))
    return np.einsum("ij,ij->i", a, np.cross(b, c)), a + b + c


def solid(verts, faces):
    """(volume mm3, its middle) of a closed mesh."""
    verts, faces = np.asarray(verts, float), np.asarray(faces, int)
    near = verts.mean(0)
    each, corners = _six(verts - near, faces)
    if abs(each.sum()) < 1e-6:
        return 0.0, near
    return abs(each.sum()) / 6, (corners / 4 * each[:, None]).sum(0) / each.sum() + near


class _Sets:
    def __init__(self, n):
        self.up = list(range(n))

    def find(self, i):
        while self.up[i] != i:
            self.up[i] = self.up[self.up[i]]
            i = self.up[i]
        return i

    def join(self, a, b):
        self.up[self.find(a)] = self.find(b)


def inside(verts, faces, one=False):
    """(volume, middle) of the room inside hollow bodies: the smooth skins that face inwards, closed with flat lids. In each body the largest room counts, with what opens into it:
    bolt holes have skins of their own. one: only the largest of all bodies (the shell of a vessel, not its skirt)."""
    verts, faces = np.asarray(verts, float), np.asarray(faces, int)
    near = verts.mean(0)
    _, first, back = np.unique(np.round((verts - near) * 100).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    v, f = (verts - near)[first], back.reshape(-1)[faces]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    normal = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    size = np.linalg.norm(normal, axis=1)
    f, normal = f[size > 1e-9], normal[size > 1e-9] / size[size > 1e-9][:, None]
    bodies, skins, edges = _Sets(len(v)), _Sets(len(f)), {}
    for i, (a, b, c) in enumerate(f.tolist()):
        bodies.join(a, b)
        bodies.join(b, c)
        for e in ((a, b), (b, c), (c, a)):
            edges.setdefault((min(e), max(e)), []).append(i)
    for near_by in edges.values():
        if len(near_by) == 2 and normal[near_by[0]] @ normal[near_by[1]] > SHARP:
            skins.join(*near_by)
    skin = np.array([skins.find(i) for i in range(len(f))])
    body = np.array([bodies.find(a) for a in f[:, 0].tolist()])
    whole = {b: _six(v, f[body == b])[0].sum() for b in set(body.tolist())}
    rooms = {}
    for s in set(skin.tolist()):
        mine = f[skin == s]
        if np.abs(normal[skin == s] @ normal[skin == s][0]).min() > 0.9999:
            continue  # flat
        way = 1 if whole[int(body[skin == s][0])] > 0 else -1
        got = _closed(v, mine, way)
        if got[0] < -1:
            rooms.setdefault(int(body[skin == s][0]), []).append((-got[0], got[1], set(mine.reshape(-1).tolist())))
    best = []
    for found in rooms.values():
        found.sort(key=lambda r: -r[0])
        volume, moment, touched = found[0][0], found[0][0] * found[0][1], set(found[0][2])
        for r in found[1:]:
            if touched & r[2]:
                volume, moment, touched = volume + r[0], moment + r[0] * r[1], touched | r[2]
        best.append((volume, moment))
    if one and best:
        best = [max(best, key=lambda r: r[0])]
    if not best:
        return 0.0, near
    volume = sum(b[0] for b in best)
    return volume, sum(b[1] for b in best) / volume + near


def _shell(verts, faces, of):
    """The middle of what a vessel holds: the largest room in any one of its solids, so not the one inside a skirt."""
    size = {i: float(np.prod(np.ptp(verts[faces[of == i].reshape(-1)], axis=0))) for i in dict.fromkeys(of.tolist())}
    return max((inside(verts, faces[of == i], one=True) for i, s in size.items() if s > 0.3 * max(size.values())), key=lambda r: r[0])[1]


def _closed(v, f, way):
    """(volume, middle) of a skin with a flat lid on each of its openings; negative where it faces inwards."""
    there = {(a, b) for t in f.tolist() for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}
    rim = [(a, b) for a, b in there if (b, a) not in there]
    points, lids = v, []
    if rim:
        names = {p: i for i, p in enumerate(sorted({p for e in rim for p in e}))}
        rings = _Sets(len(names))
        for a, b in rim:
            rings.join(names[a], names[b])
        for ring in {rings.find(i) for i in names.values()}:
            on = [p for p, i in names.items() if rings.find(i) == ring]
            points = np.vstack([points, v[on].mean(0)])
            lids += [(b, a, len(points) - 1) for a, b in rim if rings.find(names[a]) == ring]
    each, corners = _six(points, np.vstack([f, np.array(lids, int).reshape(-1, 3)]))
    total = each.sum()
    return way * total / 6, (corners / 4 * each[:, None]).sum(0) / total if abs(total) > 1e-9 else np.zeros(3)


def together(parts):
    """(kg, centre) of [(kg, centre)]."""
    total = sum(kg for kg, _ in parts)
    return (total, sum(kg * np.asarray(at, float) for kg, at in parts) / total) if total > 0 else (0, None)


def _material(el):
    import ifcopenshell.util.element as ue
    names = [m.Name for m in ue.get_materials(el) if m] if ue.get_material(el) else []  # a profile without a material lists None
    return names[0] if len(set(names)) == 1 else " + ".join(dict.fromkeys(names)) or None


def _runs(el):
    """"line" for a piece of pipe, "duct" for one of a duct or of a cable carrier, which holds nothing; else None."""
    import ifcopenshell.util.element as ue
    of = ue.get_type(el)
    if any(x is not None and x.is_a().startswith(("IfcDuct", "IfcCable")) for x in (el, of)):
        return "duct"
    return "line" if el.is_a("IfcFlowSegment") else None


def _groups(ifc):
    """{element id: (group, kind)}: the pipe line or the duct it is in, else itself if it is equipment, else the outermost assembly it is part of."""
    import ifcopenshell.util.element as ue
    out = {}
    for system in ifc.by_type("IfcSystem"):
        members = [e for rel in system.IsGroupedBy or [] for e in rel.RelatedObjects if e.is_a("IfcElement")] if hasattr(system, "IsGroupedBy") else []
        kinds = {_runs(e) for e in members}
        if "line" in kinds or "duct" in kinds:
            out.update({e.id(): (system.Name, "line" if "line" in kinds else "duct") for e in members})
    for el in ifc.by_type("IfcElement"):
        if el.id() in out or el.is_a("IfcFeatureElement") or not el.Representation:
            continue
        top = el
        while (up := ue.get_aggregate(top)) is not None and up.is_a("IfcElementAssembly"):
            top = up
        if el.is_a("IfcDistributionElement") or el.is_a("IfcTransportElement") or (el.is_a("IfcBuildingElementProxy") and top is el):
            out[el.id()] = (el.Name or el.GlobalId, "equipment")
        else:
            out[el.id()] = (top.Name or top.GlobalId, "structure") if top is not el else ("Loose parts", "structure")
    return out


def _meshes(ifc, els):
    """{element id: (verts mm in the model's axes, faces, the solid each face belongs to)}, finely divided: a pipe of 20 flats would be 2% too light."""
    import multiprocessing

    import ifcopenshell.geom
    from common import solids_only
    settings, out = solids_only(ifcopenshell.geom.settings(), ifc), {}
    settings.set("mesher-angular-deflection", 0.1)
    if els:
        it = ifcopenshell.geom.iterator(settings, ifc, multiprocessing.cpu_count(), include=els)
        if it.initialize():
            while True:
                sh = it.get()
                m, v = np.array(sh.transformation.matrix).reshape(4, 4).T, np.array(sh.geometry.verts).reshape(-1, 3)
                if len(v):
                    out[sh.id] = ((v @ m[:3, :3].T + m[:3, 3]) * 1000, np.array(sh.geometry.faces).reshape(-1, 3), np.array(sh.geometry.item_ids))
                if not it.next():
                    break
    return out


def rows(ifc, asked):
    """The rows of the list. asked: {"contents_kg_m3", "materials": {name: kg/m3}, "items": {name: kg or {"empty_kg", "full_kg", "contents_kg_m3"}}}."""
    import ifcopenshell.util.element as ue
    from common import our_data
    own, given, fill = asked.get("materials", {}), dict(asked.get("items", {})), asked.get("contents_kg_m3", WATER)
    groups = _groups(ifc)
    els = [ifc.by_id(i) for i in groups if ifc.by_id(i).Representation]
    names = [e.Name for e in els]
    for name in given:
        if names.count(name) != 1:
            raise ValueError(f"outputs.weights: {'nothing' if name not in names else 'more than one thing'} in the model is called {name!r}")
    meshes, table = _meshes(ifc, els), {}
    for el in els:
        if el.id() not in meshes:
            continue
        group, kind = groups[el.id()]
        said, material = given.get(el.Name, {}), _material(el)
        said = said if isinstance(said, dict) else {"empty_kg": said}
        pipe = kind == "line" and not _outline(el)
        known = density(material, own) if material else STEEL if pipe else None
        under = material or ASSUMED if pipe else None if kind == "line" else material or ""
        row = table.setdefault((group, under), {"kind": kind, "empty": [], "held": [], "without": [], "parts": 0})
        row["parts"] += 1
        verts, faces, of = meshes[el.id()]
        volume, middle = solid(verts, faces)
        if "empty_kg" in said:
            row["empty"].append((said["empty_kg"], middle))
        elif known is None or (not pipe and _outline(el)):
            row["without"].append(el.Name or el.GlobalId)
            continue
        else:
            row["empty"].append((volume * known * 1e-9, middle))
        if "full_kg" in said:
            row["held"].append((said["full_kg"] - row["empty"][-1][0], middle))
        elif pipe:
            held, at = inside(verts, faces)
            row["held"].append((held * said.get("contents_kg_m3", fill) * 1e-9, at))
        elif holds := our_data(el, "Vessel").get("HoldsM3"):
            row["held"].append((holds * said.get("contents_kg_m3", fill), _shell(verts, faces, of)))
    return _said(_merged(table))


def _merged(table):
    """Valves and gauges have no material: they go with the pipe of their line."""
    out = {}
    for (group, material), row in sorted(table.items(), key=lambda t: t[0][1] is None):
        if material is None:
            home = next((k for k in out if k[0] == group), (group, ASSUMED))
            to = out.setdefault(home, {**row, "empty": [], "held": [], "without": [], "parts": 0})
            for k in ("empty", "held", "without", "parts"):
                to[k] += row[k]
        else:
            out[group, material] = row
    return out


def _said(table):
    order = {"line": 0, "duct": 1, "equipment": 2, "structure": 3}
    out, all_ = [], {"kind": "total", "empty": [], "held": [], "without": [], "parts": 0}
    for (group, material), row in sorted(table.items(), key=lambda t: (order[t[1]["kind"]], t[0])):
        out.append(_row(group, material, row))
        for k in ("empty", "held", "parts"):
            all_[k] += row[k]
    return [*out, _row("Total", "", all_)]


def _row(group, material, row):
    empty, at = together(row["empty"])
    full, full_at = together(row["empty"] + row["held"])
    said = {"Group": group, "Kind": row["kind"], "Material": material, "Parts": row["parts"], "Not_weighed": "; ".join(sorted(row["without"]))}
    said.update({k: "" for k in HEAD if k not in said})
    if at is not None:
        said.update(Empty_kg=f"{empty:.1f}", Full_kg=f"{full:.1f}", **{f"{c}_mm": str(round(float(x))) for c, x in zip("XYZ", at)}, **{f"Full_{c}_mm": str(round(float(x))) for c, x in zip("XYZ", full_at)})
    return said


def write(ifc, file, asked):
    found = rows(ifc, asked)
    with open(file, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, HEAD)
        w.writeheader()
        w.writerows(found)
    return len(found)
