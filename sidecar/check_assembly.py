"""Measure an assembly's STEP file and compare it with the job: the right parts, every one the shape it should be, every mate measured on the faces where they are in the file,
nothing going through anything else, every screw in a thread, and the gaps and counts asked for. It shares no code with the maker (make_assembly.py, mates.py).

Usage: python -I check_assembly.py <folder>   reads job.json, inputs/, parts/ and the STEP file; writes evidence.json, parts.csv and preview.png.
"""
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path

from build123d import Compound, import_step  # noqa: E402
from OCP.Bnd import Bnd_Box  # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # noqa: E402
from OCP.BRepBndLib import BRepBndLib  # noqa: E402
from OCP.BRepCheck import BRepCheck_Analyzer  # noqa: E402
from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # noqa: E402
from OCP.BRepGProp import BRepGProp, BRepGProp_Face  # noqa: E402
from OCP.collections import Sequence_TDF_Label  # noqa: E402
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane  # noqa: E402
from OCP.gp import gp_Pnt, gp_Vec  # noqa: E402
from OCP.GProp import GProp_GProps  # noqa: E402
from OCP.IFSelect import IFSelect_RetDone  # noqa: E402
from OCP.STEPCAFControl import STEPCAFControl_Reader  # noqa: E402
from OCP.TCollection import TCollection_ExtendedString  # noqa: E402
from OCP.TDataStd import TDataStd_Name  # noqa: E402
from OCP.TDF import TDF_Label  # noqa: E402
from OCP.TDocStd import TDocStd_Document  # noqa: E402
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID  # noqa: E402
from OCP.TopExp import TopExp_Explorer  # noqa: E402
from OCP.TopLoc import TopLoc_Location  # noqa: E402
from OCP.TopoDS import TopoDS  # noqa: E402
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool  # noqa: E402

import check_part  # noqa: E402
import partpicture  # noqa: E402
import partpoints as pp  # noqa: E402

SAME = 0.01        # mm between a place asked and measured
STRAIGHT = 1e-5    # the same for directions
CLASH = 0.05       # mm3 of two items in one place that may come from rounding
STEEL = 7850       # kg/m3, for standard parts
MOST = 25          # problems listed
AXES = "xyz"


def faces_of(shape):
    """(flat faces: way out, point), (round faces: direction, point, radius or None for a cone, whether it is hollow)."""
    flat, round_, walk = [], [], TopExp_Explorer(shape, TopAbs_FACE)
    while walk.More():
        face = TopoDS.Face(walk.Current())
        s, prop, p, n = BRepAdaptor_Surface(face), BRepGProp_Face(face), gp_Pnt(), gp_Vec()
        prop.Normal((s.FirstUParameter() + s.LastUParameter()) / 2, (s.FirstVParameter() + s.LastVParameter()) / 2, p, n)
        p, n = np.array([p.X(), p.Y(), p.Z()]), np.array([n.X(), n.Y(), n.Z()])
        kind = s.GetType()
        if kind == GeomAbs_Plane:
            flat.append((n / np.linalg.norm(n), p))
        elif kind in (GeomAbs_Cylinder, GeomAbs_Cone):
            axis = (s.Cylinder() if kind == GeomAbs_Cylinder else s.Cone()).Axis()
            d, at = axis.Direction(), axis.Location()
            d, at = np.array([d.X(), d.Y(), d.Z()]), np.array([at.X(), at.Y(), at.Z()])
            off = p - at - ((p - at) @ d) * d
            round_.append((d, at, s.Cylinder().Radius() if kind == GeomAbs_Cylinder else None, off @ n < 0))
        walk.Next()
    return flat, round_


def box_of(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    if b.IsVoid():
        return None
    lo, hi = b.CornerMin(), b.CornerMax()
    return np.array([[lo.X(), lo.Y(), lo.Z()], [hi.X(), hi.Y(), hi.Z()]])


def volume_of(shape):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g


def shape_of(shape):
    """Numbers that differ for shapes that differ, mirrored ones too: volume, middle, how the volume lies around it, box."""
    g = volume_of(shape)
    c, m = g.CentreOfMass(), g.MatrixOfInertia()
    v = g.Mass()
    return v, np.array([c.X(), c.Y(), c.Z()]), np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)]) / max(v, 1e-9), box_of(shape)


def alike(a, b):
    (v, c, m, box), (v2, c2, m2, box2) = a, b
    return abs(v - v2) <= 1e-5 * v + 1e-3 and np.abs(c - c2).max() < SAME / 2 and np.abs(m - m2).max() <= 1e-4 * np.abs(m).max() + 1e-3 and np.abs(box - box2).max() < SAME


class Item:
    """An item as the file holds it: a part's shape and where it is put."""

    def __init__(self, name, of, held, place):
        self.name, self.of, self.held, self.place = name, of, held, place
        t = place.Transformation()
        rows = np.array([[t.Value(i, j) for j in (1, 2, 3, 4)] for i in (1, 2, 3)])
        self.turn, self.move = rows[:, :3], rows[:, 3]
        self.shape = held.Located(place)
        self.flat, self.round = faces_of(self.shape)
        self.box = box_of(self.shape)

    def way(self, word):
        return self.turn[:, AXES.index(word[0])] * (1 if word[1:] != "-" else -1)

    def at(self, p):
        return self.turn @ np.asarray(p, float) + self.move

    def face(self, ref):
        """(way out, point) of the face in the file that a job's {"z": 20} means, or None."""
        k = next(k for k in AXES if k in ref)
        n = self.way(k)
        p = self.at([ref[k] if j == k else 0 for j in AXES])
        there = {round(float(m @ n)): (m, q) for m, q in self.flat if np.linalg.norm(np.cross(m, n)) < STRAIGHT and abs((q - p) @ n) < SAME}
        if "side" in ref:
            return there.get(1 if ref["side"] == "+" else -1)
        return next(iter(there.values())) if len(there) == 1 else None

    def line(self, ref):
        """(direction, point) of the round face in the file on an axis of the job, or None."""
        k, at = ref["along"], ref.get("at_mm", (0, 0))
        spot = dict(zip([j for j in AXES if j != k], at))
        d, p = self.way(k), self.at([spot.get(j, 0) for j in AXES])
        return next(((d, q) for e, q, *_ in self.round if same_line(d, p, e, q)), None)


def same_line(d, p, e, q, far=SAME):
    return np.linalg.norm(np.cross(d, e)) < STRAIGHT and np.linalg.norm(np.cross(q - p, d)) < far


def read(file):
    """(the assembly's name, its items) of a STEP file."""
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    if reader.ReadFile(str(file)) != IFSelect_RetDone or not reader.Transfer(doc):
        raise ValueError("the STEP file can't be read")
    tool, top = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()), Sequence_TDF_Label()

    def named(label):
        got = TDataStd_Name()
        return got.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), got) else ""
    tool.GetFreeShapes(top)
    if top.Length() != 1 or not XCAFDoc_ShapeTool.IsAssembly_s(top.Value(1)):
        raise ValueError("the STEP file doesn't hold one assembly")
    out, there = [], Sequence_TDF_Label()
    XCAFDoc_ShapeTool.GetComponents_s(top.Value(1), there, False)
    for i in range(1, there.Length() + 1):
        of = TDF_Label()
        XCAFDoc_ShapeTool.GetReferredShape_s(there.Value(i), of)
        out.append(Item(named(there.Value(i)), named(of), XCAFDoc_ShapeTool.GetShape_s(of), XCAFDoc_ShapeTool.GetShape_s(there.Value(i)).Location()))
    return named(top.Value(1)), out


# ---- what the job says there must be

def expected(job):
    """{item: part} in the order of the steps."""
    out = {}
    for s in job["steps"]:
        if s["op"] != "bolt":
            out[s["name"]] = s["of"]
            continue
        for i in range(1, int(s["holes"]["count"]) + 1):
            out[f"{s['name']} {i}"] = s["screw"]
            if "washer" in s:
                out[f"{s['name']} washer {i}"] = s["washer"]
            if "nut" in s:
                out[f"{s['name']} nut {i}"] = s["nut"]["part"]
                if "washer" in s["nut"]:
                    out[f"{s['name']} nut washer {i}"] = s["nut"]["washer"]
    return out


def standard(p, shape):
    """What is wrong with a standard part's shape, by its sizes: its middle line is z, the seat at z = 0."""
    (flat, round_), box, out = faces_of(shape), box_of(shape), []
    z = np.array([0, 0, 1.0])
    rings = {(round(2 * r, 3), bool(hollow)) for d, q, r, hollow in round_ if r and same_line(z, np.zeros(3), d, q)}
    kind, high = p["kind"], p.get("high_mm", p.get("wide_mm"))
    want = (-p["length_mm"], high) if kind == "screw" else (0, high)

    def ring(size, hollow, what):
        if not any(abs(d - size) < SAME and h == hollow for d, h in rings):
            out.append(f"no {what} of {size:g} mm")
    if np.abs(box[:, 2] - want).max() > SAME:
        out.append(f"it goes from {box[0, 2]:.2f} to {box[1, 2]:.2f} along its middle line, not {want[0]:g} to {want[1]:g}")
    if "flats_mm" in p:
        apart = [abs((q @ n) * 2) for n, q in flat if abs(n @ z) < STRAIGHT]
        if len(apart) != 6 or max(abs(a - p["flats_mm"]) for a in apart) > SAME:
            out.append(f"it isn't {p['flats_mm']:g} mm across six flats")
    if kind == "screw":
        ring(int(p["thread"][1:]), False, "shank")
        if "round_mm" in p:
            ring(p["round_mm"], False, "head")
    elif kind == "nut":
        ring(p["drill_mm"], True, "hole")
    elif kind == "washer":
        ring(p["inside_mm"], True, "hole")
        ring(p["outside_mm"], False, "edge")
    else:
        ring(p["bore_mm"], True, "bore")
        ring(p["outside_mm"], False, "outside")
    return out


def parts(job, items, folder):
    problems, held = [], {i.of: i.held for i in items}
    for k, (name, p) in enumerate(job["parts"].items()):
        shape = held.get(name)
        if shape is None:
            continue  # told by the items check
        if not BRepCheck_Analyzer(shape).IsValid():
            problems.append(f"{name}: its shape isn't sound")
            continue
        if "standard" in p:
            problems += [f"{name}: {w}" for w in standard(p, shape)]
            continue
        file = folder / "inputs" / f"{p['from']}.step" if "from" in p else folder / "parts" / f"part-{k + 1}.step"
        if not file.is_file():
            problems.append(f"{name}: {file.name} is missing")
            continue
        if "features" in p:
            alone = {"part": {"name": name}, "features": p["features"], "outputs": {"model": file.name}}
            found = check_part.check(alone, file, json.loads(file.with_suffix(".json").read_text(encoding="utf-8")))
            problems += [f"{name}: {w}" for c in found["checks"].values() for w in c["problems"][:5]]
        if not alike(shape_of(import_step(str(file)).wrapped), shape_of(shape)):
            problems.append(f"{name}: its shape in the assembly isn't the one in {file.name}")
    return problems


# ---- mates

def least_turned(item, axis, deg):
    """How many degrees an item is off the turn asked for about the axis its mates leave free, or None when every turn is as good."""
    axis = axis * np.sign(axis[np.abs(axis).argmax()])
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    # of all turns about the axis the least one has the greatest trace: tr(R(a) T) = one part that stays + c cos a + s sin a
    c, s = np.trace(item.turn) - axis @ item.turn @ axis, np.trace(k @ item.turn)
    if math.hypot(c, s) < 1e-6:
        return None
    off = (math.degrees(-math.atan2(s, c)) - deg) % 360
    return min(off, 360 - off)


def mated(step, items):
    """What is wrong with an item's mates; (free axis or None)."""
    me, out, ways, lines = items[step["name"]], [], [], []
    for n, m in enumerate(step["mates"], 1):
        said = f"{me.name}, mate {n}"
        if "face" in m:
            other = m.get("against") or m["level_with"]
            it = items[other["item"]]
            mine, theirs = me.face(m["face"]), it.face(other["face"])
            if mine is None or theirs is None:
                out.append(f"{said}: {(me if mine is None else it).name} has no such face in the file")
                continue
            flush = "level_with" in m
            ways.append(theirs[0])
            if np.linalg.norm(mine[0] - theirs[0] * (1 if flush else -1)) > STRAIGHT:
                out.append(f"{said}: its face doesn't look {'the same way as' if flush else 'at'} the face of {it.name}")
                continue
            far, want = float((mine[1] - theirs[1]) @ theirs[0]), m.get("offset_mm", 0) if flush else m.get("gap_mm", 0)
            if abs(far - want) > SAME:
                out.append(f"{said}: its face is {far:.3f} mm from the face of {it.name}, not {want:g}")
        elif "axis" in m:
            other = m["in_line_with"]
            it = items[other["item"]]
            mine, theirs = me.line(m["axis"]), it.line(other["axis"])
            if mine is None or theirs is None:
                out.append(f"{said}: {(me if mine is None else it).name} has nothing round on that axis in the file")
                continue
            ways.append(theirs[0])
            lines.append(theirs)
            if np.linalg.norm(mine[0] - theirs[0] * (-1 if m.get("flip") else 1)) > STRAIGHT:
                out.append(f"{said}: its axis isn't in line with that of {it.name}, or points the other way")
            elif np.linalg.norm(np.cross(mine[1] - theirs[1], theirs[0])) > SAME:
                out.append(f"{said}: its axis is {np.linalg.norm(np.cross(mine[1] - theirs[1], theirs[0])):.3f} mm beside that of {it.name}")
        else:
            other = m["same_way_as"]
            theirs = items[other["item"]].way(other["way"])
            ways.append(theirs)
            if np.linalg.norm(me.way(m["way"]) - theirs) > STRAIGHT:
                out.append(f"{said}: its {m['way']} doesn't point the same way as {other['way']} of {other['item']}")
    free = ways[0] if ways and all(np.linalg.norm(np.cross(w, ways[0])) < STRAIGHT for w in ways) and all(same_line(*lines[0], *x) for x in lines[1:]) else None
    if free is not None and not out:
        off = least_turned(me, free, step.get("turn_deg", 0))
        if off is not None and off > 0.01:
            out.append(f"{me.name}: it is turned {off:.2f} degrees away from where the job puts it")
    return out, free


def placed(step, items):
    me, turn = items[step["name"]], np.eye(3)
    for k in AXES:
        a = math.radians(step.get("turn_deg", {}).get(k, 0))
        i, j = {"x": (1, 2), "y": (2, 0), "z": (0, 1)}[k]
        t = np.eye(3)
        t[i, i] = t[j, j] = math.cos(a)
        t[i, j], t[j, i] = -math.sin(a), math.sin(a)
        turn = t @ turn
    ok = np.abs(me.turn - turn).max() < STRAIGHT and np.abs(me.move - np.array(step.get("at_mm", (0, 0, 0)))).max() < SAME
    return [] if ok else [f"{me.name}: it isn't where the job places it"]


def bolted(step, items, sizes):
    """Every screw through its own hole, its head (or washer) on the face, and the nut the same from the other side."""
    over, head, out, used = items[step["holes"]["item"]], items[step["head_on"]["item"]], [], set()
    along, wide = over.way(step["holes"]["along"]), step["holes"]["diameter_mm"] / 2
    holes = []
    for d, q, r, hollow in over.round:
        if hollow and r and abs(r - wide) < SAME and np.linalg.norm(np.cross(d, along)) < STRAIGHT and not any(same_line(along, h, d, q) for h in holes):
            holes.append(q)

    def seated(name, face, high, what):
        it = items[name]
        far = float((it.move - face[1]) @ face[0])
        if np.linalg.norm(it.way("z") - face[0]) > STRAIGHT:
            out.append(f"{name}: it isn't square on the face of {what}")
        elif abs(far - high) > SAME:
            out.append(f"{name}: it sits {far:.3f} mm off the face of {what}, not {high:g}")
        return it
    ends = [("", step["head_on"], step.get("washer"), " washer")] + ([(" nut", step["nut"], step["nut"].get("washer"), " nut washer")] if "nut" in step else [])
    for i in range(1, int(step["holes"]["count"]) + 1):
        bolt = items[f"{step['name']} {i}"]
        at = next((k for k, h in enumerate(holes) if same_line(along, h, bolt.way("z"), bolt.move)), None)
        if at is None or at in used:
            out.append(f"{bolt.name}: it isn't in a hole of its own in {over.name}")
            continue
        used.add(at)
        for kind, on, washer, washers in ends:
            face = items[on["item"]].face(on["face"])
            if face is None:
                out.append(f"{bolt.name}: {on['item']} has no such face in the file")
                continue
            high, row = 0.0, []
            if washer:
                row.append(seated(f"{step['name']}{washers} {i}", face, 0.0, on["item"]))
                high = sizes[washer]["high_mm"]
            row.append(seated(f"{step['name']}{kind} {i}", face, high, washer or on["item"]))
            out += [f"{it.name}: it isn't on the line of its hole" for it in row if not same_line(along, holes[at], it.way("z"), it.move)]
    return out


# ---- items through each other, and threads

def common(a, b):
    """The volume two items share, as a shape."""
    return BRepAlgoAPI_Common(a.shape, b.shape).Shape()


def in_thread(screw, p, other, shared, volume):
    """(where a screw's thread starts and ends in another item, on the screw's own line) when what they share is nothing but thread, else None."""
    d, z = int(p["thread"][1:]) / 2, screw.way("z")
    if not any(hollow and r and abs(2 * r - p["drill_mm"]) < SAME and same_line(z, screw.move, e, q) for e, q, r, hollow in other.round):
        return None
    lo, hi = box_of(shared.Moved(screw.place.Inverted()))
    ring = math.pi * (d ** 2 - (p["drill_mm"] / 2) ** 2) * (hi[2] - lo[2])
    return (float(lo[2]), float(hi[2])) if volume <= ring * 1.001 + CLASH and hi[2] < SAME and max(-lo[0], -lo[1], hi[0], hi[1]) < d + SAME else None


def threaded(feature, item, screw):
    """Whether a hole feature of a part drawn in the job is the one that a screw is in."""
    k = pp.axes(feature["on"])[2]
    if np.linalg.norm(np.cross(item.way(AXES[k]), screw.way("z"))) > STRAIGHT:
        return False
    u, v, _ = pp.axes(feature["on"])
    for spot in pp.placed(feature):
        p = np.zeros(3)
        p[u], p[v], p[k] = spot[0], spot[1], feature["from_mm"]
        if np.linalg.norm(np.cross(item.at(p) - screw.move, screw.way("z"))) < SAME:
            return True
    return False


def through(job, items):
    """(clashes, thread problems, threads found, warnings about threads, items that touch something)."""
    every, sizes, clashes, reach, touch, hit = list(items.values()), job["parts"], [], {}, set(), set()
    allowed = {frozenset(p) for p in job.get("validation", {}).get("may_clash", [])}
    boxes = np.array([i.box for i in every])
    for a, one in enumerate(every):
        near = np.where((boxes[a + 1:, 0] < one.box[1] + SAME).all(1) & (boxes[a + 1:, 1] > one.box[0] - SAME).all(1))[0] + a + 1
        for b in near:
            two = every[b]
            shared = common(one, two)
            v = volume_of(shared).Mass() if TopExp_Explorer(shared, TopAbs_SOLID).More() else 0.0
            if v > CLASH:
                touch |= {one.name, two.name}
                for screw, other in ((one, two), (two, one)):
                    zone = in_thread(screw, sizes[screw.of], other, shared, v) if sizes[screw.of].get("kind") == "screw" else None
                    if zone:
                        reach.setdefault(screw.name, []).append((other, *zone))
                        break
                else:
                    hit |= {one.name, two.name}
                    if frozenset((one.name, two.name)) not in allowed:
                        clashes.append(f"{one.name} and {two.name} go through each other: {v:.1f} mm3")
            elif not {one.name, two.name} <= touch and BRepExtrema_DistShapeShape(one.shape, two.shape).Value() < SAME:
                touch |= {one.name, two.name}
    problems, found, warnings = [], [], []
    for i in every:
        p = sizes[i.of]
        if p.get("kind") != "screw":
            continue
        if i.name not in reach and i.name not in hit:
            problems.append(f"{i.name}: it goes into no thread")
        for other, low, top in reach.get(i.name, []):
            long, q, d = top - low, sizes[other.of], int(p["thread"][1:])
            found.append({"screw": i.name, "into": other.name, "reach_mm": round(long, 3)})
            if "threaded_mm" in p and top > p["threaded_mm"] - p["length_mm"] + SAME:
                problems.append(f"{i.name}: only its last {p['threaded_mm']:g} mm are threaded, {other.name} starts {top + p['length_mm']:.1f} mm from its end")
            if q.get("kind") == "nut":
                if q["thread"] != p["thread"]:
                    problems.append(f"{i.name}: {other.name} is {q['thread']}, the screw {p['thread']}")
                elif long < q["high_mm"] - SAME:
                    problems.append(f"{i.name}: too short, it is only {long:.1f} mm into {other.name}, which is {q['high_mm']:g} high")
                continue
            if "features" in q:
                there = [f for f in q["features"] if f["op"] == "hole" and threaded(f, other, i)]
                there = [f for f in there if f.get("thread") == p["thread"]]
                if not there:
                    problems.append(f"{i.name}: its hole in {other.name} has no {p['thread']} thread")
                    continue
                deep = max(f.get("thread_mm", math.inf) for f in there)
                if long > deep + SAME:
                    problems.append(f"{i.name}: it goes {long:.1f} mm into {other.name}, whose thread is {deep:g} mm long")
            else:
                warnings.append(f"{i.name}: whether its hole in {other.name} is threaded can't be seen in a STEP file")
            if long < d - SAME:
                warnings.append(f"{i.name}: only {long:.1f} mm into {other.name}, less than its thickness of {d} mm")
    return clashes, problems, found, warnings, touch


# ---- the parts list

def listed(job, items):
    rows, sizes = [], job["parts"]
    for of, p in sizes.items():  # in the job's order
        mine = [i for i in items if i.of == of]
        dense = STEEL if "standard" in p else p.get("material", {}).get("density_kg_m3")
        each = None if dense is None else volume_of(mine[0].held).Mass() * dense * 1e-9
        rows.append({"pos": len(rows) + 1, "qty": len(mine), "part": of, "name": p.get("name", ""), "number": p.get("number", ""),
                     "material": "steel" if "standard" in p else p.get("material", {}).get("name", ""), "each_kg": each, "items": [i.name for i in mine]})
    return rows


def write_list(rows, file):
    with open(file, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Pos", "Qty", "Part", "Name", "Number", "Material", "Each kg", "All kg"])
        for r in rows:
            w.writerow([r["pos"], r["qty"], r["part"], r["name"], r["number"], r["material"], *(("", "") if r["each_kg"] is None else (f"{r['each_kg']:.4f}", f"{r['each_kg'] * r['qty']:.4f}"))])


def asked(want, items, measured, rows):
    out, have = [], {r["part"]: r["qty"] for r in rows}
    for g in want.get("gaps", []):
        a, b = g["between"]
        far = BRepExtrema_DistShapeShape(items[a].shape, items[b].shape).Value()
        if "mm" in g and abs(far - g["mm"]) > SAME:
            out.append(f"{a} and {b} are {far:.3f} mm apart, asked for {g['mm']:g}")
        if "at_least_mm" in g and far < g["at_least_mm"] - SAME:
            out.append(f"{a} and {b} are {far:.3f} mm apart, asked for {g['at_least_mm']:g} or more")
    out += [f"{have.get(n, 0)} of {n}, asked for {k}" for n, k in want.get("count", {}).items() if have.get(n, 0) != k]
    if "size_mm" in want:
        out += [f"size along {c}: {m:.3f} mm, asked for {w:g}" for c, m, w in zip(AXES, measured["size_mm"], want["size_mm"]) if abs(m - w) > 2 * SAME]
    if "mass_kg" in want:
        if "mass_kg" not in measured:
            out.append(f"mass: not known, there is no density for {', '.join(measured['mass_unknown'])}")
        elif abs(measured["mass_kg"] - want["mass_kg"]) > 0.005 * want["mass_kg"]:
            out.append(f"mass: {measured['mass_kg']:.3f} kg, asked for {want['mass_kg']:g}")
    return out


def check(job, folder):
    checks, measured, rows = {}, {}, []

    def told(name, problems, **more):
        checks[name] = {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **{k: v for k, v in more.items() if v}}

    def done():
        failed = [k for k, c in checks.items() if not c["ok"]]
        return {"status": "FAIL" if failed else "PASS", "failed": failed, "checks": checks, "measured": measured}, rows
    try:
        whole, there = read(folder / job["outputs"]["model"])
    except ValueError as exc:
        told("items", [str(exc)])
        return done()
    want, items = expected(job), {i.name: i for i in there}
    problems = [f"the file is called {whole!r}, not {job['assembly']['name']!r}"] if whole != job["assembly"]["name"] else []
    problems += [f"{n} is missing" for n in want if n not in items] + [f"{n} isn't in the job" for n in items if n not in want]
    problems += [f"{n} is there more than once" for n in items if sum(i.name == n for i in there) > 1]
    problems += [f"{n} is a {i.of}, not a {want[n]}" for n, i in items.items() if n in want and i.of != want[n]]
    problems += [f"{n}: it is stretched or mirrored" for n, i in items.items() if np.abs(i.turn @ i.turn.T - np.eye(3)).max() > 1e-6 or np.linalg.det(i.turn) < 0]
    told("items", problems)
    if problems:
        return done()
    told("parts", parts(job, there, folder), parts=len(job["parts"]))

    problems, turning = [], []
    for s in job["steps"]:
        if s["op"] == "place":
            problems += placed(s, items)
        elif s["op"] == "bolt":
            problems += bolted(s, items, job["parts"])
        else:
            wrong, free = mated(s, items)
            problems += wrong
            if free is not None and "standard" not in job["parts"][s["of"]]:
                turning.append(s["name"])
    told("mates", problems, measured=sum(len(s.get("mates", [])) or (s["op"] == "bolt") * int(s.get("holes", {}).get("count", 0)) for s in job["steps"]))
    clashes, problems, threads, warnings, touch = through(job, items)
    told("clashes", clashes, warnings=[f"{n} touches nothing" for n in items if n not in touch] if len(items) > 1 else [])
    told("threads", problems, warnings=list(dict.fromkeys(warnings))[:MOST])

    rows += listed(job, there)
    boxes = np.array([i.box for i in there])
    measured.update(items=len(there), size_mm=[round(float(v), 4) for v in boxes[:, 1].max(0) - boxes[:, 0].min(0)], can_turn=turning, threads=threads)
    unknown = [r["part"] for r in rows if r["each_kg"] is None]
    if unknown:
        measured["mass_unknown"] = unknown
    else:
        measured["mass_kg"] = sum(r["each_kg"] * r["qty"] for r in rows)
        dense = {r["part"]: r["each_kg"] / volume_of(next(i for i in there if i.of == r["part"]).held).Mass() for r in rows}
        middles = [(dense[i.of] * g.Mass(), g.CentreOfMass()) for i in there for g in [volume_of(i.shape)]]
        total = sum(m for m, _ in middles)
        measured["centre_mm"] = [round(sum(m * getattr(c, k)() for m, c in middles) / total, 3) for k in "XYZ"]
    if job.get("validation"):
        told("asked", asked(job["validation"], items, measured, rows))
    for name, (problems, more) in check_part.meshes(folder, job["outputs"], {i.name: Compound(i.shape) for i in there}).items():
        told(name, problems, **more)
    return done()


def drawing(job, folder):
    """{check: (problems, more)} of the assembly's sheet: read from its SVG and measured in the STEP file, then its picture and its DXF."""
    from xml.dom import minidom

    import asmdrawingcheck  # here: only jobs with a drawing need these
    import sheetcheck
    import drawcheck
    import drawingcheck
    file = folder / "drawing-assembly.svg"
    if not file.is_file():
        return {"drawing": (["there is no drawing-assembly.svg"], {})}
    text, asked = file.read_text(encoding="utf-8"), job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    found = asmdrawingcheck.check(text, read(folder / job["outputs"]["model"])[1], job, json.loads((folder / "native.json").read_text(encoding="utf-8")))
    root = minidom.parseString(text.encode("utf-8")).documentElement
    return {"drawing": (found.pop("problems") + drawcheck.sheet_problems(root, asked.get("paper")), found),
            **sheetcheck.files(file, root, *asmdrawingcheck.on_paper(root), drawingcheck.scale(root), "assembly's")}


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    out, rows = check(job, folder)
    if rows and job["outputs"].get("drawing"):
        for name, (problems, more) in drawing(job, folder).items():
            out["checks"][name] = {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **more}
        out["failed"] = [k for k, c in out["checks"].items() if not c["ok"]]
        out["status"] = "FAIL" if out["failed"] else "PASS"
    if rows:
        write_list(rows, folder / "parts.csv")
        whole = import_step(str(folder / job["outputs"]["model"]))
        (folder / "preview.png").write_bytes(partpicture.sheet(whole if isinstance(whole, Compound) else Compound([whole])))
    (folder / "evidence.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
