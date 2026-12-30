"""Put machine parts together: every item is placed by its mates against the items before it (mates.py), then all go into one STEP file, each with its name.

Usage: python -I make_assembly.py <folder>   reads job.json (unified_3d_modeling_engine.asmjob.prepare) and inputs/*.step; writes the STEP file, parts/*.step and native.json.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path

from build123d import Compound, GeomType, import_step  # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # noqa: E402
from OCP.gp import gp_Trsf  # noqa: E402
from OCP.IFSelect import IFSelect_RetDone  # noqa: E402
from OCP.Message import Message, Message_Gravity  # noqa: E402
from OCP.STEPCAFControl import STEPCAFControl_Writer  # noqa: E402
from OCP.STEPControl import STEPControl_AsIs  # noqa: E402
from OCP.TCollection import TCollection_ExtendedString  # noqa: E402
from OCP.TDataStd import TDataStd_Name  # noqa: E402
from OCP.TDocStd import TDocStd_Document  # noqa: E402
from OCP.TopLoc import TopLoc_Location  # noqa: E402
from OCP.XCAFDoc import XCAFDoc_DocumentTool  # noqa: E402

import make_part  # noqa: E402
import mates  # noqa: E402
import standardsolids  # noqa: E402

SAME = 1e-3
STEEL = 7850  # kg/m3, for standard parts
E = dict(zip("xyz", np.eye(3)))


def _way(word):
    return E[word[0]] * (1 if word[1] == "+" else -1)


class Part:
    """A solid with its flat faces and round middle lines, found by where they are."""

    def __init__(self, name, shape):
        self.name, self.shape, self.flat, self.round = name, shape, [], []
        for f in shape.faces():
            if f.geom_type == GeomType.PLANE:
                n, p = f.normal_at(), f.center()
                self.flat.append((np.array(tuple(n)), np.array(tuple(p))))
            elif f.geom_type == GeomType.CYLINDER:
                c = BRepAdaptor_Surface(f.wrapped).Cylinder()
                at, d, mid = c.Axis().Location(), c.Axis().Direction(), f.position_at(0.5, 0.5)
                at, d = np.array([at.X(), at.Y(), at.Z()]), np.array([d.X(), d.Y(), d.Z()])
                out = np.array(tuple(mid)) - at
                hollow = (out - (out @ d) * d) @ np.array(tuple(f.normal_at(mid))) < 0
                self.round.append((d, at, c.Radius(), hollow))
            elif f.geom_type == GeomType.CONE:
                c = BRepAdaptor_Surface(f.wrapped).Cone()
                at, d = c.Axis().Location(), c.Axis().Direction()
                self.round.append((np.array([d.X(), d.Y(), d.Z()]), np.array([at.X(), at.Y(), at.Z()]), None, None))

    def face(self, ref):
        """(the way out of the part, a point) of the flat face that a job means."""
        k = next(k for k in "xyz" if k in ref)
        there = {round(float(n @ E[k])): p for n, p in self.flat if abs(abs(n @ E[k]) - 1) < 1e-9 and abs(p @ E[k] - ref[k]) < SAME}
        if "side" in ref:
            there = {s: p for s, p in there.items() if s == (1 if ref["side"] == "+" else -1)}
        if len(there) == 1:
            (side, p), = there.items()
            return E[k] * side, E[k] * ref[k] + p * (1 - E[k])
        if there:
            raise ValueError(f"{self.name} has faces looking both ways at {k} = {ref[k]:g}: say which with side")
        others = sorted({round(float(p @ E[k]), 3) + 0.0 for n, p in self.flat if abs(abs(n @ E[k]) - 1) < 1e-9})
        raise ValueError(f"{self.name} has no flat face at {k} = {ref[k]:g}{' looking ' + ref['side'] if 'side' in ref else ''}; it has them at {', '.join(f'{v:g}' for v in others) or 'none'}")

    def axis(self, ref):
        k, at = ref["along"], np.zeros(3)
        rest = ["xyz".index(j) for j in "xyz" if j != k]
        at[rest] = ref.get("at_mm", (0, 0))
        lines = [p for d, p, *_ in self.round if abs(abs(d @ E[k]) - 1) < 1e-9]
        if not any(np.linalg.norm((p - at)[rest]) < SAME for p in lines):
            there = sorted({tuple(np.round(p[rest], 3) + 0.0) for p in lines})
            raise ValueError(f"{self.name} has nothing round along {k} at {at[rest[0]]:g}, {at[rest[1]]:g}; it has at {'; '.join(f'{a:g}, {b:g}' for a, b in there[:12]) or 'none'}")
        return E[k], at

    def holes(self, along, wide):
        """The middles of the round holes of a size along an axis."""
        rest = ["xyz".index(j) for j in "xyz" if j != along]
        there = {tuple(np.round(p[rest], 3) + 0.0) for d, p, r, hollow in self.round if hollow and abs(abs(d @ E[along]) - 1) < 1e-9 and abs(2 * r - wide) < SAME}
        out = []
        for at in sorted(there):
            p = np.zeros(3)
            p[rest] = at
            out.append(p)
        return out


class Item:
    def __init__(self, name, of, part, turn, move, free=None, off=None):
        self.name, self.of, self.part, self.turn, self.move, self.free, self.off = name, of, part, turn, move, free, off  # off: (the item it sits on, the way it comes off)

    def out(self, face):
        """A face or line of the part, as it is in the assembly."""
        d, p = face
        return self.turn @ d, self.turn @ p + self.move

    def place(self):
        t = gp_Trsf()
        t.SetValues(*[float(v) for row, m in zip(self.turn, self.move) for v in (*row, m)])
        return TopLoc_Location(t)


def write(whole, items, file):
    """One STEP file in which every part is held once and every item is a named copy of it at its place."""
    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Gravity.Message_Fail)
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    tool, held = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()), {}

    def named(label, text):
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(text, True))
        return label
    for i in items:
        if i.of not in held:
            shape = i.part.shape.wrapped
            here = shape.Location()
            if not here.IsIdentity():  # a part with a place of its own would lose its name
                shape = BRepBuilderAPI_Transform(shape.Located(TopLoc_Location()), here.Transformation(), True).Shape()
            held[i.of] = named(tool.AddShape(shape, False), i.of)
    root = named(tool.NewShape(), whole)
    for i in items:
        named(tool.AddComponent(root, held[i.of], i.place()), i.name)
    tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    if not writer.Transfer(doc, STEPControl_AsIs) or writer.Write(str(file)) != IFSelect_RetDone:
        raise ValueError("the STEP file could not be written")


def turned(axis, deg):
    a, k = math.radians(deg), np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * k @ k


def asked(m, part, items):
    """A job's mate as mates.solve() wants it."""
    if "face" in m:
        n, p = part.face(m["face"])
        other = m.get("against") or m["level_with"]
        to_n, to_p = items[other["item"]].out(items[other["item"]].part.face(other["face"]))
        far = m.get("gap_mm", 0) if "against" in m else m.get("offset_mm", 0)
        return "face", n, p, -to_n if "against" in m else to_n, to_p + far * to_n, False
    if "axis" in m:
        d, p = part.axis(m["axis"])
        other = m["in_line_with"]
        to_d, to_p = items[other["item"]].out(items[other["item"]].part.axis(other["axis"]))
        return "axis", d, p, to_d, to_p, m.get("flip", False)
    other = m["same_way_as"]
    return "way", _way(m["way"]), np.zeros(3), items[other["item"]].turn @ _way(other["way"]), np.zeros(3), False


def comes_off(step, want):
    """(the item it sits on, the way it comes off): away from the first face it lies against, else along the line it is on."""
    for m, (kind, _, _, to, *_) in zip(step["mates"], want):
        if kind == "face" and "against" in m:
            return m["against"]["item"], -to
    for m, (kind, _, _, to, *_) in zip(step["mates"], want):
        if kind == "axis":
            return m["in_line_with"]["item"], to
    return None


def upright(way):
    """The least turn that brings z along a direction."""
    return mates._turn([(E["z"], way)])[0]


def bolt(step, parts, items):
    over = items[step["holes"]["item"]]
    at = over.part.holes(step["holes"]["along"], step["holes"]["diameter_mm"])
    if len(at) != step["holes"]["count"]:
        raise ValueError(f"{over.name} has {len(at)} round holes of {step['holes']['diameter_mm']:g} along {step['holes']['along']}, the job says {step['holes']['count']}")
    head = items[step["head_on"]["item"]]
    n, on = head.out(head.part.face(step["head_on"]["face"]))
    line = over.turn @ E[step["holes"]["along"]]
    if np.linalg.norm(np.cross(n, line)) > 1e-9:
        raise ValueError("its holes don't go into the face that its head is on")
    more = step.get("nut")
    if more:
        m, below = items[more["item"]].out(items[more["item"]].part.face(more["face"]))
        if m @ n > -1 + 1e-9 or (on - below) @ n <= 0:
            raise ValueError("the nut's face doesn't look away from the head on the other side")
    out = []
    for i, p in enumerate(at):
        p = over.turn @ p + over.move
        spot = lambda face, n: p + ((face - p) @ n) * n  # noqa: E731, B023
        up, high = spot(on, n), 0.0
        if "washer" in step:
            out.append(Item(f"{step['name']} washer {i + 1}", step["washer"], parts[step["washer"]], upright(n), up, n, (head.name, n)))
            high = parts[step["washer"]].high
        out.append(Item(f"{step['name']} {i + 1}", step["screw"], parts[step["screw"]], upright(n), up + high * n, n, (out[-1].name if high else head.name, n)))
        if more:
            down, high = spot(below, m), 0.0
            if "washer" in more:
                out.append(Item(f"{step['name']} nut washer {i + 1}", more["washer"], parts[more["washer"]], upright(m), down, m, (more["item"], m)))
                high = parts[more["washer"]].high
            out.append(Item(f"{step['name']} nut {i + 1}", more["part"], parts[more["part"]], upright(m), down + high * m, m, (out[-1].name if high else more["item"], m)))
    return out


def parts_of(job, folder):
    out, drawn = {}, folder / "parts"
    for i, (name, p) in enumerate(job["parts"].items()):
        if "features" in p:
            drawn.mkdir(exist_ok=True)
            file = f"part-{i + 1}.step"
            try:
                made = make_part.make({"part": {"name": name}, "features": p["features"], "outputs": {"model": file}}, drawn)
            except ValueError as exc:
                raise ValueError(f"{name}: {exc}") from exc
            (drawn / f"part-{i + 1}.json").write_text(json.dumps(made), encoding="utf-8")
            shape = import_step(str(drawn / file))
        elif "from" in p:
            shape = import_step(str(folder / "inputs" / f"{p['from']}.step"))
        else:
            shape = standardsolids.solid(p)
        solids = shape.solids()
        if not solids:
            raise ValueError(f"{name}: there is no solid in it")
        out[name] = Part(name, solids[0] if len(solids) == 1 else Compound(solids))
        out[name].high = p.get("high_mm")
    return out


def put(job, folder):
    parts, items = parts_of(job, folder), {}
    for step in job["steps"]:
        try:
            if step["op"] == "bolt":
                new = bolt(step, parts, items)
            elif step["op"] == "place":
                turn = np.eye(3)
                for k in "xyz":
                    turn = turned(E[k], step.get("turn_deg", {}).get(k, 0)) @ turn
                new = [Item(step["name"], step["of"], parts[step["of"]], turn, np.array(step.get("at_mm", (0, 0, 0)), float))]
            else:
                part = parts[step["of"]]
                want = [asked(m, part, items) for m in step["mates"]]
                turn, move, free = mates.solve(want)
                if step.get("turn_deg"):
                    if free is None:
                        raise ValueError("turn_deg: its mates leave it no way to turn")
                    line = next((m for m in want if m[0] == "axis"), want[0])
                    more = turned(free * np.sign(free[np.abs(free).argmax()]), step["turn_deg"])  # as seen against the assembly's own axis
                    turn, move = more @ turn, line[4] + more @ (move - line[4])
                new = [Item(step["name"], step["of"], part, turn, move, free, comes_off(step, want))]
        except ValueError as exc:
            raise ValueError(f"{step['name']}: {exc}") from exc
        items.update({i.name: i for i in new})
    write(job["assembly"]["name"], items.values(), folder / job["outputs"]["model"])
    if job["outputs"].get("glb") or job["outputs"].get("3mf"):
        import threemf
        from build123d import Location
        threemf.out(folder, job["outputs"], {i.name: (i.of, i.part.shape.moved(Location(i.place()))) for i in items.values()})
    out = draw(job, folder, items.values(), parts) if job["outputs"].get("drawing") else {}
    return {**out, "items": [{"name": i.name, "of": i.of, "turn": i.turn.tolist(), "move": i.move.tolist(), "free": None if i.free is None else i.free.tolist()} for i in items.values()]}


def draw(job, folder, items, parts):
    """The assembly's drawing. Returns what native.json says about it."""
    import asmsheet  # here: only jobs with a drawing need it
    from build123d import Location
    things, count = [], {}
    for i in items:
        fastener = job["parts"][i.of].get("kind") in asmsheet.FASTENERS
        things.append(asmsheet.Thing(i.name, i.of, i.part.shape.moved(Location(i.place())), i.turn[:, 2] if fastener else None, i.move if fastener else None, job["parts"][i.of].get("kind") == "screw"))
        count[i.of] = count.get(i.of, 0) + 1
    rows = []
    for of, p in job["parts"].items():
        material = {"name": "steel", "density_kg_m3": STEEL} if "standard" in p else p.get("material", {})
        dense = material.get("density_kg_m3")
        kg = None if dense is None else parts[of].shape.volume * dense * 1e-9 * count[of]
        rows.append({"pos": len(rows) + 1, "qty": count[of], "part": of, "number": p.get("number", ""), "material": material.get("name", ""), "kg": kg, "mass": "" if kg is None else f"{kg:.3g}"})
    known = all(r["kg"] is not None for r in rows)
    try:
        svg, said = asmsheet.sheet(things, {i.name: i.off for i in items}, rows, job, sum(r["kg"] for r in rows) if known else None)
    except ValueError as exc:
        raise ValueError(f"drawing: {exc}") from exc
    (folder / "drawing-assembly.svg").write_text(svg, encoding="utf-8")
    return {"drawings": {"views": [{"name": job["assembly"]["name"], "file": "drawing-assembly.svg", "kind": "assembly"}], "scale": said["scale"], "paper": said["paper"], "shows": said["views"]},
            "exploded": said["exploded"]}


def main(folder):
    try:
        out = {"status": "PASS", "stage": "complete", **put(json.loads((folder / "job.json").read_text(encoding="utf-8")), folder)}
    except ValueError as exc:
        out = {"status": "ERROR", "stage": "steps", "error": str(exc)}
    (folder / "native.json").write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
