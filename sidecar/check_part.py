"""Measure a finished part's STEP file and compare it with the job, from both sides: points just inside and outside every face of the file, and either side of every
surface the job describes, must be solid in one exactly where they are in the other. What the job describes comes from partpoints.py, not from the maker.

Usage: python -I check_part.py <folder>   reads job.json, native.json and the STEP file; writes evidence.json, holes.csv and preview.png.
"""
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path

from build123d import CenterOf, import_step  # noqa: E402
from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex  # noqa: E402
from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # noqa: E402
from OCP.BRepExtrema import BRepExtrema_DistShapeShape, BRepExtrema_IsInFace  # noqa: E402
from OCP.BRepGProp import BRepGProp_Face  # noqa: E402
from OCP.BRepLProp import BRepLProp_SLProps  # noqa: E402
from OCP.IntTools import IntTools_FClass2d  # noqa: E402
from OCP.GeomAbs import GeomAbs_Cylinder  # noqa: E402
from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec  # noqa: E402
from OCP.TopAbs import TopAbs_IN  # noqa: E402
from OCP.TopoDS import TopoDS, TopoDS_Compound  # noqa: E402

import partpicture  # noqa: E402
import partpoints as pp  # noqa: E402

DEEP = 0.02           # mm to each side of a face at which a point is tried
FACE_POINTS, BORDER_PAIRS = 60, 40
MOST = 25             # problems listed
ASK_AGAIN = 300       # points that differ: this few may be a mistake of either side, so both are asked again in a slower, surer way
SAME = 0.02           # mm between a size asked and measured
SEED = 7


class Solid:
    """The file's solid, asked point by point."""

    def __init__(self, step):
        shape = import_step(str(step))
        self.solids = shape.solids()
        self.solid = self.solids[0] if self.solids else None
        self.asked = BRepClass3d_SolidClassifier(self.solid.wrapped) if self.solids else None

    def has(self, points):
        out = np.zeros(len(points), bool)
        for i, p in enumerate(points):
            self.asked.Perform(gp_Pnt(*map(float, p)), 1e-7)
            out[i] = self.asked.State() == TopAbs_IN
        return out

    def skin(self, rng):
        """Points on every face with the way out of the solid there."""
        at, out = [], []
        for face in self.solid.faces():
            u0, u1, v0, v1 = BRepAdaptor_Surface(face.wrapped).FirstUParameter(), BRepAdaptor_Surface(face.wrapped).LastUParameter(), \
                BRepAdaptor_Surface(face.wrapped).FirstVParameter(), BRepAdaptor_Surface(face.wrapped).LastVParameter()
            on, prop, found = IntTools_FClass2d(face.wrapped, 1e-7), BRepGProp_Face(face.wrapped), 0
            for a, b in rng.random((40 * FACE_POINTS, 2)):
                u, v = u0 + (u1 - u0) * a, v0 + (v1 - v0) * b
                if on.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
                    continue
                p, n = gp_Pnt(), gp_Vec()
                prop.Normal(u, v, p, n)
                if n.Magnitude() < 1e-12:
                    continue
                at.append((p.X(), p.Y(), p.Z()))
                out.append((n.X() / n.Magnitude(), n.Y() / n.Magnitude(), n.Z() / n.Magnitude()))
                found += 1
                if found == FACE_POINTS:
                    break
        return np.array(at), np.array(out)

    def far_from(self, p):
        """How far a point is from the nearest face."""
        return self.nearest(p).Value()

    def nearest(self, p):
        if not hasattr(self, "faces"):
            self.faces = TopoDS_Compound()
            build = BRep_Builder()
            build.MakeCompound(self.faces)
            for f in self.solid.faces():
                build.Add(self.faces, f.wrapped)
        return BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, p))).Vertex(), self.faces)

    def curved(self, p):
        """The two radii by which the face nearest to a point is curved there."""
        near, out = self.nearest(p), []
        for i in range(1, near.NbSolution() + 1):
            if near.SupportTypeShape2(i) == BRepExtrema_IsInFace:
                face, (u, v) = BRepAdaptor_Surface(TopoDS.Face(near.SupportOnShape2(i))), near.ParOnFaceS2(i)
                du, dv = 0.02 * (face.LastUParameter() - face.FirstUParameter()), 0.02 * (face.LastVParameter() - face.FirstVParameter())
                for a, b in ((0, 0), (du, dv), (-du, -dv)):  # a spline has no curvature to read exactly at a joint in it
                    at = BRepLProp_SLProps(face, u + a, v + b, 2, 1e-7)
                    if at.IsCurvatureDefined():
                        out += [1 / max(abs(c), 1e-9) for c in (at.MaxCurvature(), at.MinCurvature())]
        return out

    def side(self, p):
        """Is a point in the solid, by the side of the nearest face it is on? has() is quick, but beside spline faces it is wrong now and then."""
        near = self.nearest(p)
        for i in range(1, near.NbSolution() + 1):
            if near.SupportTypeShape2(i) == BRepExtrema_IsInFace:
                foot, n = gp_Pnt(), gp_Vec()
                BRepGProp_Face(TopoDS.Face(near.SupportOnShape2(i))).Normal(*near.ParOnFaceS2(i), foot, n)
                return n.X() * (p[0] - foot.X()) + n.Y() * (p[1] - foot.Y()) + n.Z() * (p[2] - foot.Z()) < 0
        votes = 0  # nearest to an edge or a corner: ask anew at five spots close by
        for way in pp.WAYS[::len(pp.WAYS) // 5][:5]:
            asked = BRepClass3d_SolidClassifier(self.solid.wrapped)
            asked.Perform(gp_Pnt(*(float(x + 0.002 * w) for x, w in zip(p, way))), 1e-7)
            votes += asked.State() == TopAbs_IN
        return votes > 2

    def bores(self):
        """The round holes and other hollow round faces: [(diameter, a point on the axis, its direction)], each axis and size once."""
        out = []
        for face in self.solid.faces():
            s = BRepAdaptor_Surface(face.wrapped)
            if s.GetType() != GeomAbs_Cylinder:
                continue
            c = s.Cylinder()
            at, way = (np.array([q.X(), q.Y(), q.Z()]) for q in (c.Axis().Location(), c.Axis().Direction()))
            p, n = gp_Pnt(), gp_Vec()
            BRepGProp_Face(face.wrapped).Normal((s.FirstUParameter() + s.LastUParameter()) / 2, (s.FirstVParameter() + s.LastVParameter()) / 2, p, n)
            r = np.array([p.X(), p.Y(), p.Z()]) - at
            if (r - way * (r @ way)) @ np.array([n.X(), n.Y(), n.Z()]) > 0:
                continue  # a round outside
            if not any(abs(d - 2 * c.Radius()) < 1e-4 and abs(abs(w @ way) - 1) < 1e-6 and np.linalg.norm(np.cross(at - q, w)) < 1e-4 for d, q, w in out):
                out.append((2 * c.Radius(), at, way))
        return out


# ---- rounded and cut-off edges

def off_line(line, p):
    """How far points are from a line of points."""
    a, b = line[:-1], line[1:]
    d = b - a
    t = np.clip(((p[:, None] - a) * d).sum(2) / np.maximum((d * d).sum(1), 1e-12), 0, 1)
    return np.linalg.norm(p[:, None] - (a + d * t[:, :, None]), axis=2).min(1)


def corner(features, at, way, small):
    """The angle of the material round an edge, in radians: what part of a small circle across it is solid; and the way to the middle of it, or of the gap if that
    is the smaller part: there a rounding or a cut lies."""
    a = np.cross(way, [1, 0, 0] if abs(way[0]) < 0.9 else [0, 1, 0])
    a /= np.linalg.norm(a)
    b = np.cross(way, a)
    t = (np.arange(1440) + 0.5) * 2 * np.pi / 1440
    ways = np.cos(t)[:, None] * a + np.sin(t)[:, None] * b
    solid = pp.member(features, at + small * ways)
    mid = ways[solid if solid.mean() <= 0.5 else ~solid].sum(0)
    return solid.mean() * 2 * np.pi, mid / max(np.linalg.norm(mid), 1e-9)


def picked(line, want):
    """Does an edge the maker chose answer to what the job asks for?"""
    lo, hi = line.min(0), line.max(0)
    ok = all(abs(lo["xyz".index(k)] - v) < 1e-3 and abs(hi["xyz".index(k)] - v) < 1e-3 for k, v in want.get("at", {}).items())
    if "along" in want:
        ok &= all(hi[k] - lo[k] < 1e-3 for k in range(3) if k != "xyz".index(want["along"]))
    if "circle_mm" in want:  # the circle through three of its points
        a, b, c = line[0], line[len(line) // 3], line[2 * len(line) // 3]
        area = np.linalg.norm(np.cross(b - a, c - a))
        ok &= area > 1e-9 and abs(np.linalg.norm(b - a) * np.linalg.norm(c - b) * np.linalg.norm(a - c) / area - want["circle_mm"]) < 1e-3
    if "within_mm" in want:
        a, b = np.sort(np.asarray(want["within_mm"], float), 0)
        ok &= bool((lo >= a - 1e-3).all() and (hi <= b + 1e-3).all())
    return bool(ok)


def _longer(line, by):
    """An edge carried straight on past both ends: where two of them meet in a corner, what is taken off reaches into it."""
    if np.linalg.norm(line[0] - line[-1]) < 1e-6 or not by:
        return line
    a, b = line[0] - line[1], line[-1] - line[-2]
    return np.vstack([line[0] + a / np.linalg.norm(a) * by, line, line[-1] + b / np.linalg.norm(b) * by])


def _close(features, size):
    """How close to an edge its angle is read. The hollow of a shell is only known to 0.01 mm or so, which would turn a tiny circle's angle."""
    return size / 4 if any(f["op"] == "shell" for f in features) else min(0.05, size / 20)


def _bent(features, at, way, size):
    """How far the angle of the material changes from close by the edge to `size` away from it, in radians: 0 between flat faces."""
    return abs(corner(features, at, way, size)[0] - corner(features, at, way, _close(features, size))[0])


def blends(features, edges, solid):
    """Check each rounded or cut-off edge. Returns (problems, how many edges, those it couldn't measure, [(line, how far round it the sharp part and the real one may differ)])."""
    problems, zones, count, unknown = [], [], 0, []
    for k, f in enumerate(features):
        if f["op"] == "mirror":  # the image has these edges too
            i, both = "xyz".index(f["across"]), []
            for line, reach in zones:
                image = line.copy()
                image[:, i] = 2 * f.get("at_mm", 0) - image[:, i]
                both += [(line, reach), (image, reach)]
            zones = both
        if f["op"] == "shell":  # the hollow follows the rounded edge, a wall further in
            zones = [(line, reach + 1.5 * f["wall_mm"]) for line, reach in zones]
        if f["op"] not in ("fillet", "chamfer"):
            continue
        size, lines, new = f.get("radius_mm", f.get("size_mm")), [np.asarray(e, float) for e in edges.get(f["name"], [])], []
        count += len(lines)
        if len(lines) != f["count"]:
            problems.append(f"{f['name']}: {len(lines)} edges changed, {f['count']:g} asked for")
        blind = 0
        for line in lines:
            where = f"at ({', '.join(f'{x:.1f}' for x in line[32])})"
            if not picked(line, f["edges"]):
                problems.append(f"{f['name']}: the edge {where} isn't one the job asks for")
            reach, wrong, right = 0.0, [], 0
            for i in (12, 22, 32, 42, 52):
                before = max([r for other, r in zones if off_line(other, line[i][None])[0] <= r], default=0.0)
                way = (line[i + 1] - line[i - 1]) / np.linalg.norm(line[i + 1] - line[i - 1])
                angle, middle = corner(features[:k], line[i], way, _close(features[:k], size))
                bend = min(angle, 2 * np.pi - angle)
                if not math.radians(2) < bend < math.radians(178):
                    if before:  # made by an earlier rounded or cut-off edge, which was checked itself
                        reach = max(reach, before + 3 * size)
                        continue
                    problems.append(f"{f['name']}: there is no edge {where} in the part as the job describes it")
                    break
                near = size / math.tan(bend / 2) if f["op"] == "fillet" else size
                reach = max(reach, near)
                ball = line[i] + pp.WAYS * near
                if before or (pp.member(features[:k], ball) != pp.member(features, ball)).any():
                    continue  # something else is made here too
                bent = _bent(features[:k], line[i], way, size)
                says = _round(solid, line[i] + middle * size * (1 / math.sin(bend / 2) - 1), size) if f["op"] == "fillet" else _cut_off(solid, line[i], middle, size, bend, bent)
                if says:
                    corner_near = np.linalg.norm(line[0] - line[-1]) > 1e-6 and min(np.linalg.norm(line[i] - e) for e in (line[0], line[-1])) < 1.5 * near
                    wrong.append((says, bent > 0.05 or corner_near))
                else:
                    right += 1
            if wrong and not (right and all(excuse for _, excuse in wrong)):  # right elsewhere, and a groove or a hole runs through just there, or another rounding meets it
                problems.append(f"{f['name']}: the edge {where} isn't {'rounded with' if f['op'] == 'fillet' else 'cut off by'} {size:g} mm: {wrong[0][0]}")
            blind += not wrong and not right
            new.append((_longer(line, reach), 1.05 * reach + 0.1))
        if blind:
            unknown.append(f"{f['name']}: {blind} of {len(lines)} edges")
        zones += new
    return problems, count, unknown, zones


def _round(solid, at, size):
    """What is wrong with the rounding, looked at where its middle should be. A ball that rolls along an edge leaves a face curved by exactly its own radius across the edge,
    whatever the faces beside it look like."""
    bends = solid.curved(at)
    if any(abs(b - size) <= 0.01 * size for b in bends):
        return None
    round_ = [b for b in bends if b < 1e4]
    return f"the face there has a radius of {min(round_, key=lambda b: abs(b - size)):.2f} mm" if round_ else "the face there is flat"


def _cut_off(solid, at, middle, size, bend, bent):
    want = size * math.cos(bend / 2)
    off = solid.far_from(at + middle * want)
    if off <= 0.01 + 0.01 * want + 0.6 * size * bent:  # between curved faces the cut lies a little deeper or less deep
        return None
    return f"the part's face is {off:.2f} mm from where the cut should be, {want:.2f} mm in from the sharp edge"


# ---- the check

def blame(features, points):
    """For each point where file and job differ, the feature whose own surface is nearest."""
    votes = [None] * len(points)
    for near in (0.03, 0.1, 0.25, 0.5, 1, 2, 4, 8, 16):
        for i in [i for i, v in enumerate(votes) if v is None]:
            ball = points[i] + pp.WAYS[::12] * near
            for k, f in enumerate(features):
                if f["op"] not in ("fillet", "chamfer") and 0 < pp.tool(features, k, ball).sum() < len(ball):
                    votes[i] = f["name"]
                    break
    return votes


def differ(features, solid, points, zones):
    """The points that are solid in only one of the two, away from rounded edges: (points, solid in the file?)."""
    if not len(points):
        return points, np.zeros(0, bool)
    real, told = solid.has(points), pp.member(features, points)
    bad = real != told
    for line, reach in zones:
        if bad.any():
            i = np.flatnonzero(bad)
            bad[i[off_line(line, points[i]) <= reach]] = False
    if 0 < bad.sum() <= ASK_AGAIN:
        i = np.flatnonzero(bad)
        real[i], told[i] = [solid.side(p) for p in points[i]], pp.member(features, points[i], pp.MANY_WAYS)
        bad &= real != told
        i = np.flatnonzero(bad & real)
        bad[i[pp.in_doubt(features, points[i])]] = False
    return points[bad], real[bad]


def say(features, points, real):
    """Problems, one for each feature and way of being wrong."""
    out = {}
    for name, p, there in zip(blame(features, points[:400]), points[:400], real[:400]):
        out.setdefault((name or "the part", bool(there)), []).append(p)
    return [f"{name}: {'solid where the job has none' if there else 'nothing where the job has solid'} at {len(ps)} of the points tried, e.g. ({', '.join(f'{x:.2f}' for x in ps[0])})"
            for (name, there), ps in sorted(out.items(), key=lambda kv: -len(kv[1]))]


def kinds_of(f):
    return f["for"] if "for" in f else f"{f['thread']} thread" if "thread" in f else f"{f['diameter_mm']:g}"


def holes(features, bores):
    """Every hole of the job as a row of the list, and problems for the ones without a bore of their size where they should be."""
    rows, problems = [], []
    for f in features:
        if f["op"] != "hole":
            continue
        u, v, n = pp.axes(f["on"])
        for at in pp.placed(f):
            p = np.zeros(3)
            p[u], p[v], p[n] = at[0], at[1], f["from_mm"]
            found = any(abs(d - f["diameter_mm"]) < 1e-3 and abs(w[n]) > 1 - 1e-6 and np.linalg.norm(np.cross(p - q, w)) < 1e-3 for d, q, w in bores)
            if not found and "countersink" not in f:
                problems.append(f"{f['name']}: no round hole of {f['diameter_mm']:g} mm at ({', '.join(f'{x:.2f}' for x in p)})")
            rows.append({"name": f["name"], "kind": kinds_of(f), "drill_mm": round(f["diameter_mm"], 3), "depth_mm": "through" if "through" in f else round(f["depth_mm"], 3),
                         "thread_mm": round(f["thread_mm"], 3) if "thread_mm" in f else "", "along": ("+" if f["into"] == "+" else "-") + "xyz"[n],
                         **{c: round(float(x), 3) for c, x in zip("xyz", p)}, "found": found})
    return rows, problems


def check(job, step, made):
    """{"status", "failed", "checks": {name: {"ok", "problems", ...}}, "measured", "holes"} of the STEP file against its job (in plain numbers)."""
    rng, checks, features = np.random.default_rng(SEED), {}, job["features"]

    def told(name, problems, **more):
        checks[name] = {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **more}
    solid = Solid(step)
    told("solid", [] if len(solid.solids) == 1 and solid.solid.is_valid and solid.solid.volume > 0 else
         [f"the file holds {len(solid.solids)} solids, one is needed" if len(solid.solids) != 1 else "the file's solid isn't sound"])
    if not checks["solid"]["ok"]:
        return {"status": "FAIL", "failed": ["solid"], "checks": checks, "measured": {}, "holes": []}
    s, material = solid.solid, job["part"].get("material", {})
    bb, middle = s.bounding_box(), s.center(CenterOf.MASS)
    measured = {"size_mm": [round(x, 4) for x in bb.size], "volume_mm3": s.volume, "area_mm2": s.area, "centre_mm": [round(x, 4) for x in middle], "faces": len(s.faces())}
    if "density_kg_m3" in material:
        measured["mass_kg"] = s.volume * material["density_kg_m3"] * 1e-9
    box = np.array([tuple(bb.min), tuple(bb.max)])

    problems, count, unknown, zones = blends(features, made.get("edges", {}), solid)
    told("edges", problems, checked=count, **({"not_measured": unknown} if unknown else {}))
    deep = max([DEEP, *(0.01 * f["wall_mm"] for f in features if f["op"] == "shell")])
    at, out = solid.skin(rng)
    both = np.concatenate([at + out * deep, at - out * deep])
    told("faces", say(features, *differ(features, solid, both, zones)), points=len(both), faces=measured["faces"])
    problems, tried = [], 0
    for k, f in enumerate(features):
        if f["op"] in ("fillet", "chamfer"):
            continue
        a, b = pp.border(features, k, box, rng, BORDER_PAIRS)
        if not len(a):
            problems.append(f"{f['name']}: no point on it could be found to check")
            continue
        apart = (b - a) / np.maximum(np.linalg.norm(b - a, axis=1), 1e-12)[:, None]
        pts = np.concatenate([a - apart * deep, b + apart * deep])
        tried += len(pts)
        problems += say(features, *differ(features, solid, pts, zones))
    told("features", list(dict.fromkeys(problems)), points=tried)
    rows, problems = holes(features, solid.bores())
    told("holes", problems, holes=len(rows))

    asked, problems = job.get("validation", {}), []
    if "size_mm" in asked:
        problems += [f"size along {c}: {m:.3f} mm, asked for {w:g}" for c, m, w in zip("xyz", measured["size_mm"], asked["size_mm"]) if abs(m - w) > SAME]
    if "volume_mm3" in asked and abs(measured["volume_mm3"] - asked["volume_mm3"]) > 0.001 * asked["volume_mm3"]:
        problems.append(f"volume: {measured['volume_mm3']:.1f} mm3, asked for {asked['volume_mm3']:g}")
    if "mass_kg" in asked:
        if "mass_kg" not in measured:
            problems.append("mass: the material has no density_kg_m3")
        elif abs(measured["mass_kg"] - asked["mass_kg"]) > 0.005 * asked["mass_kg"]:
            problems.append(f"mass: {measured['mass_kg']:.3f} kg, asked for {asked['mass_kg']:g}")
    for kind, n in asked.get("holes", {}).items():
        have = sum(r["kind"] == kind for r in rows)
        if have != n:
            problems.append(f"holes: {have} for {kind}, asked for {n}")
    if asked:
        told("asked", problems)
    if job["outputs"].get("drawing"):
        for name, (problems, more) in drawing(job, s, step.parent).items():
            told(name, problems, **more)
    failed = [k for k, c in checks.items() if not c["ok"]]
    return {"status": "FAIL" if failed else "PASS", "failed": failed, "checks": checks, "measured": measured, "holes": rows}


def drawing(job, solid, folder):
    """{check: (problems, more)} of the part's sheet: read from its SVG and measured on the solid, its DXF against it, and what the rendered picture shows."""
    from xml.dom import minidom

    sys.path.append(str(Path(__file__).resolve().parent.parent / "blender"))
    import drawcheck
    import drawingcheck
    import dxfcheck
    import pipeplancheck
    from PIL import Image
    file = folder / "drawing-part.svg"
    if not file.is_file():
        return {"drawing": (["there is no drawing-part.svg"], {})}
    text = file.read_text(encoding="utf-8")
    found = drawingcheck.check(text, solid, job)
    asked = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    root = minidom.parseString(text.encode("utf-8")).documentElement
    out = {"drawing": (found["problems"] + drawcheck.sheet_problems(root, asked.get("paper")), {k: found[k] for k in ("sizes", "notes", "views", "warnings") if k != "warnings" or found[k]})}

    gray, px, wrong = None, None, []
    if (folder / "render_error.json").is_file():
        wrong.append("rendering failed: " + json.loads((folder / "render_error.json").read_text(encoding="utf-8"))["error"])
    elif not (folder / "drawings.png").is_file() or not (folder / "drawings.pdf").is_file():
        wrong.append("drawings.png or drawings.pdf is missing")
    else:
        layout = json.loads((folder / "sheet_layout.json").read_text(encoding="utf-8"))
        gray, boxes, _ = drawcheck.stack(layout, lambda name: np.asarray(Image.open(folder / name).convert("L"), np.float32) / 255)
        (left, top, wide, _), paper = boxes[file.name], float(root.getAttribute("viewBox").split()[2])
        px = lambda q: (left + q[0] * wide / paper, top + q[1] * wide / paper)  # noqa: E731
        words, lines = drawingcheck.on_paper(root)
        wrong += [f"{said!r} can't be read on the rendered sheet" for said, box in words if not 0.04 < pipeplancheck.word_ink(gray, px, box) < 0.7]
        shown = pipeplancheck.ink(gray, px, lines)
        if shown < 0.98:
            wrong.append(f"only {shown:.0%} of the part's lines show on the rendered sheet")
    out["drawing_picture"] = (wrong, {})

    wrong, dxf = [], file.with_suffix(".dxf")
    if (folder / "dxf_error.json").is_file():
        wrong.append("writing the DXF failed: " + json.loads((folder / "dxf_error.json").read_text(encoding="utf-8"))["error"])
    elif not dxf.is_file():
        wrong.append("there is no drawing-part.dxf")
    else:
        k, high = drawingcheck.scale(root), float(root.getAttribute("viewBox").split()[3])
        wrong += dxfcheck.problems(root, dxfcheck.read(dxf), lambda p: (p[0] * k, high - p[1] * k), 1 / k, gray, px)
    out["drawing_dxf"] = (wrong, {})
    return out


def main(folder):
    job, made = (json.loads((folder / n).read_text(encoding="utf-8")) for n in ("job.json", "native.json"))
    step = folder / job["outputs"]["model"]
    out = check(job, step, made)
    if out["checks"]["solid"]["ok"]:
        (folder / "preview.png").write_bytes(partpicture.sheet(import_step(str(step)).solids()[0]))
    if out["holes"]:
        with open(folder / "holes.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Name", "Kind", "Drill mm", "Depth mm", "Thread mm", "Along", "x mm", "y mm", "z mm"])
            w.writerows([[r[k] for k in ("name", "kind", "drill_mm", "depth_mm", "thread_mm", "along", "x", "y", "z")] for r in out["holes"]])
    (folder / "evidence.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
