"""Read a part's drawing back from its SVG and hold it against the part's STEP file. Shares no code with partsizes.py, partviews.py and partsheet.py, which draw it.

- lines: rays from the solid's edges to the eye say which edges are in sight; each needs a line, and each line an edge.
- sizes: what stands between two thin lines is measured on the sheet, must be the number that is written, and must join two real places of the part.
- complete: on every axis the sizes must tie all faces and middles together, and none may say again what others say already.
- notes: holes, rounded and cut-off edges are counted and measured in the solid.
- readable: words clear of lines and of each other, all inside the frame.
"""
import math
import re
from xml.dom import minidom

import numpy as np
import shapely
from build123d import GeomType
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_IN

EYES = {"front": "-y +x +z", "back": "+y -x +z", "right": "+x +y +z", "left": "-x -y +z", "top": "+z +x +y", "bottom": "-z +x -y"}
CUTS = {"y": "front", "x": "right", "z": "top"}
ON_LINE = 0.15  # mm of paper
SAME = 2e-3
SIZE = r"\d+(?:\.\d+)?"


def _unit(word):
    v = np.zeros(3)
    v["xyz".index(word[1])] = 1 if word[0] == "+" else -1
    return v


# ---- the solid

class Body:
    def __init__(self, solid):
        self.solid, self.sight = solid, {}
        box = solid.bounding_box()
        self.lo, self.hi = np.array(tuple(box.min)), np.array(tuple(box.max))
        self.eps = max(self.hi - self.lo) * 2e-4
        self.rays = IntCurvesFace_ShapeIntersector()
        self.rays.Load(solid.wrapped, 1e-6)
        self.inside_of = BRepClass3d_SolidClassifier(solid.wrapped)
        self._faces()

    def inside(self, p):
        self.inside_of.Perform(gp_Pnt(*map(float, p)), 1e-6)
        return self.inside_of.State() == TopAbs_IN

    def hits(self, p, way, far):
        """The distances at which a ray meets the solid's faces."""
        self.rays.Perform(gp_Lin(gp_Pnt(*map(float, p)), gp_Dir(*map(float, way))), 0.0, float(far))
        return sorted(self.rays.WParameter(i) for i in range(1, self.rays.NbPnt() + 1))

    def matter(self, p, look):
        """What the cut shows at a point: False where it meets nothing."""
        return self.inside(p)

    def seen(self, p, look, beside):
        """Is a point of the solid in sight?"""
        eps, far = self.eps, 4 * max(self.hi - self.lo)
        depth = (look.cut[1] - p[look.cut[0]]) * look.stand[look.cut[0]] if look.cut else far
        if depth < -1e-6:
            return False
        if depth < 2 * eps:
            return True
        # a ray that starts in the material and ends at the cut meets no face on its way, and sees nothing
        return any(not self.hits(p + b, look.stand, depth - 2 * eps) and not self.inside(p + b) for b in beside)

    def outline(self, look):
        return _outline(self, look)

    def hatching(self, look, edge):
        return _hatching(self, look, edge)

    def _faces(self):
        self.flat, self.slant, self.radii, self.cones, turned, self.other = [set(), set(), set()], [], [], [], {}, 0
        self.cut_by, self.sinks, next_to = [], [], {}  # sinks: (a point of a cone's axis, its angle, how wide it gets)
        for f in self.solid.faces():
            for e in f.edges():
                next_to.setdefault(e, []).append(f)
        for f in self.solid.faces():
            s = BRepAdaptor_Surface(f.wrapped)
            if f.geom_type == GeomType.PLANE:
                n = np.abs(np.array(tuple(f.normal_at())))
                if n.max() > 1 - 1e-9:
                    self.flat[int(n.argmax())].add(round(tuple(f.center())[int(n.argmax())], 5))
                else:
                    longest = max((e for e in f.edges() if e.geom_type == GeomType.LINE), key=lambda e: e.length, default=None)
                    points = np.array([tuple(v) for v in f.vertices()])
                    if longest is None:
                        self.slant.append((points, n > 1e-6, 0.0, f))
                        self.cut_by.append(0.0)
                        continue
                    start, along = np.array(tuple(longest.position_at(0))), np.array(tuple(longest.tangent_at(0)))
                    self.slant.append((points, n > 1e-6, float(np.linalg.norm(np.cross(points - start, along), axis=1).max()), f))
                    beside = [g for e in f.edges() if e.geom_type == GeomType.LINE and abs(np.array(tuple(e.tangent_at(0))) @ along) > 1 - 1e-6 for g in next_to.get(e, ()) if not g.is_same(f)]
                    if len(beside) == 2 and all(g.geom_type == GeomType.PLANE for g in beside):  # cutting c off an edge leaves a face this wide
                        a, b = (np.array(tuple(g.normal_at())) for g in beside)
                        self.cut_by.append(self.slant[-1][2] / max(2 * math.cos(math.acos(np.clip(a @ b, -1, 1)) / 2), 1e-9))
                    else:
                        self.cut_by.append(self.slant[-1][2] / math.sqrt(2))
            elif f.geom_type == GeomType.CYLINDER:
                c = s.Cylinder()
                way = np.array([c.Axis().Direction().X(), c.Axis().Direction().Y(), c.Axis().Direction().Z()])
                at = np.array([c.Axis().Location().X(), c.Axis().Location().Y(), c.Axis().Location().Z()])
                i = int(np.abs(way).argmax())
                if abs(way[i]) < 1 - 1e-9:
                    self.other += 1
                    continue
                at[i] = 0
                p = f.position_at(0.37, 0.41)
                out = (np.array(tuple(p)) - at) * (np.arange(3) != i)
                b = f.bounding_box()
                key = (i, *np.round(at, 4) + 0.0, round(c.Radius(), 4), bool(out @ np.array(tuple(f.normal_at(p))) < 0))
                t = turned.setdefault(key, [0.0, math.inf, -math.inf])
                turned[key] = [t[0] + s.LastUParameter() - s.FirstUParameter(), min(t[1], tuple(b.min)[i]), max(t[2], tuple(b.max)[i])]
            elif f.geom_type == GeomType.TORUS:
                self.radii.append((round(s.Torus().MinorRadius(), 4), f))
            elif f.geom_type == GeomType.CONE:
                c = s.Cone()
                self.cones.append((abs(math.degrees(2 * c.SemiAngle())), f))
                wide = max(abs(c.RefRadius() + v * math.sin(c.SemiAngle())) for v in (s.FirstVParameter(), s.LastVParameter()))
                self.sinks.append((np.array([c.Axis().Location().X(), c.Axis().Location().Y(), c.Axis().Location().Z()]), self.cones[-1][0], 2 * wide))
            elif f.geom_type != GeomType.SPHERE:
                self.other += 1
        self.round, self.part_round, self.every = [], [], []  # (axis, middle, radius, hollow, from, to[, angle])
        for (i, x, y, z, r, hollow), (angle, lo, hi) in turned.items():
            one = (i, np.array([x, y, z]), r, hollow, lo, hi, angle)
            (self.round if angle > math.pi + 0.01 else self.part_round).append(one)
            self.every.append(one)  # a hole that breaks out of the part's side isn't round all the way

    def edges(self):
        """[(points of an edge, is it sharp)], without the seams of round faces."""
        of = {}
        for f in self.solid.faces():
            for e in f.edges():
                of.setdefault(e, []).append(f)
        out = []
        for e, faces in of.items():
            if len(faces) < 2 or faces[0].is_same(faces[1]) or e.length < 1e-6:
                continue
            a, b = (np.array(tuple(f.normal_at(e.position_at(0.5)))) for f in faces[:2])
            n = 8 if e.geom_type == GeomType.LINE else 48
            at = np.array([tuple(e.position_at(k / n)) for k in range(n + 1)])
            if n > 8:  # a straight line from point to point leaves the curve: by so little that a look from just beside it isn't one from inside the metal
                off = np.linalg.norm(at[:-2] - 2 * at[1:-1] + at[2:], axis=1).max() / 8
                more = min(400, math.ceil(n * math.sqrt(off / (0.4 * self.eps))))
                if more > n:
                    at = np.array([tuple(e.position_at(k / more)) for k in range(more + 1)])
            out.append((at, a @ b < math.cos(math.radians(3))))
        return out

    def rims(self, stand):
        """Where round faces turn away from the eye, as short straight pieces."""
        if not hasattr(self, "_net"):
            at, tri = self.solid.tessellate(max(self.hi - self.lo) / 4000, 0.06)
            at = np.array([tuple(p) for p in at])
            t = at[np.array(tri)]
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            good = np.linalg.norm(n, axis=1) > 1e-12
            t, n = t[good], n[good]
            sides = {}
            for k, corners in enumerate(np.round(t / self.eps * 50).astype(np.int64)):
                for a, b in ((0, 1), (1, 2), (2, 0)):
                    sides.setdefault(frozenset((tuple(corners[a]), tuple(corners[b]))), []).append((k, a, b))
            pairs = [(v[0], v[1][0]) for v in sides.values() if len(v) == 2]
            self._net = np.array([[t[k][a], t[k][b]] for (k, a, b), _ in pairs]), n[[k for (k, _, _), _ in pairs]], n[[m for _, m in pairs]]
        ends, a, b = self._net
        return ends[(a @ stand > 1e-9) != (b @ stand > 1e-9)]


# ---- the sheet

def _vertices(path):
    nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", path.getAttribute("d"))]
    out = np.array(nums).reshape(-1, 2)
    return np.concatenate([out, out[:1]]) if "Z" in path.getAttribute("d") else out


def _said(t):
    return "".join(c.data for c in t.childNodes)


def _box(t):
    words, x, y = _said(t), float(t.getAttribute("x")), float(t.getAttribute("y"))
    size = float((re.search(r"font-size:\s*([\d.]+)", t.getAttribute("style")) or [0, {"blender-mcp-part-cut": 5, "blender-mcp-part-names": 5}.get(t.parentNode.getAttribute("class"), 3.5)])[1])
    w, h, middle = 0.54 * size * len(words), 0.72 * size, t.parentNode.getAttribute("class") != "blender-mcp-part-note" and t.parentNode.getAttribute("class") != "blender-mcp-title"
    x0 = x - w / 2 if middle else x
    if "rotate(-90" in t.getAttribute("transform"):
        return shapely.box(x - h, y - w / 2, x, y + w / 2)
    return shapely.box(x0, y - h, x0 + w, y)


class Look:
    """One view as it stands on the sheet, with paper turned back into the part's own mm."""

    def __init__(self, g, k, cuts):
        self.name, self.g, self.k = g.getAttribute("data-view"), g, k
        self.at = np.array([float(v) for v in g.getAttribute("data-at").split()])
        cut = cuts.get(self.name)
        self.stand, self.right, self.up = (_unit(w) for w in EYES[CUTS[cut["across"]] if cut else self.name].split())
        self.cut = ("xyz".index(cut["across"]), cut.get("at_mm", 0)) if cut else None

    def group(self, name):
        return [g for g in self.g.childNodes if g.nodeName == "g" and g.getAttribute("class") == f"blender-mcp-part-{name}"]

    def paths(self, name):
        return [_vertices(p) for g in self.group(name) for p in g.getElementsByTagName("path")]

    def flat(self, p):
        p = np.asarray(p, float)
        return np.stack([p @ self.right * self.k, -(p @ self.up) * self.k], -1) + self.at

    def back(self, q):
        """A point of the sheet as a point of the part, on the plane of the cut."""
        p = self.right * (q[0] - self.at[0]) / self.k - self.up * (q[1] - self.at[1]) / self.k
        p[self.cut[0]] = self.cut[1]
        return p

    def across(self, i):
        return 0 if abs(self.right[i]) > 0.5 else 1 if abs(self.up[i]) > 0.5 else None

    def model(self, axis, v):
        """A place along the sheet as (the part's axis, mm)."""
        way = self.right if axis == 0 else self.up
        i = int(np.abs(way).argmax())
        return i, (v - self.at[axis]) / self.k * way[i] * (1 if axis == 0 else -1)


def _near(points, pieces):
    """How far each point is from the nearest of the straight pieces (n x 2 x 2)."""
    if not len(pieces):
        return np.full(len(points), np.inf)
    if not len(points):
        return np.zeros(0)
    tree = shapely.STRtree(shapely.linestrings(pieces))
    return tree.query_nearest(shapely.points(points), return_distance=True, all_matches=False)[1]


def _pieces(paths):
    out = [np.stack([p[:-1], p[1:]], 1) for p in paths if len(p) > 1]
    return np.concatenate(out) if out else np.zeros((0, 2, 2))


def _along(paths, step=1.0):
    """Points along drawn lines, about `step` mm apart, none at their very ends."""
    out = []
    for a, b in _pieces(paths):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [a + (b - a) * (i + 0.5) / n for i in range(n)]
    return np.array(out).reshape(-1, 2)


def _sight(body, look):
    """What is in sight, on paper: points where a line must be (and where they are on the part), pieces where one may be, pieces that seem hidden (and where they
    are), a way to look at one point, and where a cut runs."""
    eps, must_at = body.eps, []
    # not the same way in every direction: a face at 45 degrees would then run exactly through the point one starts from
    # and once from almost straight above the edge: beside the bottom of a steep valley there is only material
    beside = [(look.right * a + look.up * b * 0.83) * eps * wide + look.stand * eps * 0.61 for wide in (1, 0.03) for a, b in ((1, 1), (1, -1), (-1, 1), (-1, -1))]
    seen = lambda p: body.seen(p, look, beside)  # noqa: E731

    must, may, behind, real = [], [], [], []
    for points, sharp in body.edges():
        flat = look.flat(points)
        if np.ptp(flat, 0).max() < 0.05:
            continue
        sight = [seen(p) for p in points]
        for k in range(len(points) - 1):
            (may if sight[k] and sight[k + 1] else behind).append(flat[k:k + 2])
            if not (sight[k] and sight[k + 1]):
                real.append(points[k:k + 2])
            elif sharp:
                must.append((flat[k] + flat[k + 1]) / 2)
                must_at.append((points[k] + points[k + 1]) / 2)
    for ends in body.rims(look.stand):
        middle = ends.mean(0)
        if seen(middle):
            may.append(look.flat(ends))
        else:
            behind.append(look.flat(ends))
            real.append(ends)
    return must, must_at, may, behind, real, seen, body.outline(look) if look.cut else []


def _shows(q, behind, real, seen):
    """Is one of the edges that seem hidden in sight just at this point of the sheet? They were only looked at here and there."""
    a, way = behind[:, 0], behind[:, 1] - behind[:, 0]
    t = np.clip(((q - a) * way).sum(1) / np.maximum((way * way).sum(1), 1e-12), 0, 1)
    near = np.flatnonzero(np.linalg.norm(q - (a + way * t[:, None]), axis=1) <= ON_LINE)
    return any(seen(real[n][0] + (real[n][1] - real[n][0]) * t[n]) for n in near)


def lines(body, look):
    """Lines that are missing, and lines without an edge."""
    out = []
    key = (tuple(look.stand), look.cut, look.k, *look.at)
    if key not in body.sight:
        body.sight[key] = _sight(body, look)
    must, must_at, may, behind, real, seen, edge = body.sight[key]
    must = must + [p for p, _ in edge]
    shown = look.paths("lines")
    gap = _near(np.array(must).reshape(-1, 2), _pieces(shown))
    for k in np.flatnonzero(gap[:len(must_at)] > ON_LINE):  # hidden behind something thin, between the two places looked at
        if not seen(must_at[k]):
            gap[k] = 0
    if (gap > ON_LINE).any():
        where = np.array(must)[gap.argmax()]
        out.append(f"{look.name}: a line is missing near ({where[0]:.0f}, {where[1]:.0f}) on the sheet, {int((gap > ON_LINE).sum())} of {len(gap)} points of edges in sight have none")
    drawn = _along(shown)
    loose = drawn[_near(drawn, np.array(may).reshape(-1, 2, 2)) > ON_LINE]
    if len(loose) and len(behind):
        hidden = np.array(behind)
        loose = np.array([q for q in loose if not _shows(q, hidden, real, seen)]).reshape(-1, 2)
    if look.cut and len(loose):
        def on_cut(q):
            p, e = look.back(q), ON_LINE / look.k
            return len({body.matter(p + e * (look.right * math.cos(t) + look.up * math.sin(t)), look) for t in np.arange(8) * math.pi / 4}) > 1
        loose = np.array([q for q in loose if not on_cut(q)]).reshape(-1, 2)
    if len(loose) > 0.002 * len(drawn):
        out.append(f"{look.name}: no edge is in sight where a line is drawn near ({loose[0][0]:.0f}, {loose[0][1]:.0f}) on the sheet ({len(loose)} of {len(drawn)} points)")
    dashed = _along(look.paths("hidden"))
    loose = dashed[_near(dashed, np.array(may + behind).reshape(-1, 2, 2)) > ON_LINE] if len(dashed) else dashed
    if len(loose) > 0.002 * len(dashed):
        out.append(f"{look.name}: no edge lies where a dashed line is drawn near ({loose[0][0]:.0f}, {loose[0][1]:.0f}) on the sheet")
    if look.cut:
        out += body.hatching(look, edge)
    return out


def _outline(body, look):
    """Where the cut goes in and out of the material, along lines across the view: [(point on paper, middle of the material that starts there or None)]"""
    i, at = look.cut
    lo, hi = sorted(look.up @ v for v in (body.lo, body.hi))
    a, b = sorted(look.right @ v for v in (body.lo, body.hi))
    out, wide = [], b - a + 20
    for h in lo + (hi - lo) * (np.arange(37) + 0.413) / 37:
        start = look.right * (a - 10) + look.up * h
        start[i] = at
        hits = body.hits(start, look.right, wide)
        for p, q in zip(hits, hits[1:] + [None]):
            mid = None
            if q is not None and q - p > 1e-6 and body.inside(start + look.right * (p + q) / 2):
                mid = look.flat(start + look.right * (p + q) / 2)
            solid = [body.inside(start + look.right * (p + s * body.eps)) for s in (-1, 1)]
            if solid[0] != solid[1]:
                out.append((look.flat(start + look.right * p), mid if q is not None and (q - p) * look.k > 5 else None))
    return out


def _hatching(body, look, edge):
    i, at = look.cut
    paths = look.paths("hatch")
    mids = np.array([m for _, m in edge if m is not None]).reshape(-1, 2)
    if len(mids) and (_near(mids, _pieces(paths)) > 2.2).any():
        return [f"{look.name}: the cut material isn't hatched all over"]
    bad = 0
    for q in _along(paths, 4.0):
        bad += not body.inside(look.back(q))
    return [f"{look.name}: hatching where the cut meets no material"] if bad else []


# ---- sizes

class Ties:
    """The places on one axis that must be known, and which are tied together by sizes."""

    def __init__(self, places):
        self.of = {}
        for p in places:
            self.key(p)

    def key(self, v):
        k = next((k for k in self.of if abs(k - v) < 5e-3), None)
        if k is None:
            self.of[v] = k = v
        return k

    def root(self, v):
        v = self.key(v)
        while self.of[v] != v:
            v = self.of[v]
        return v

    def tie(self, *places):
        """False when they are all tied already."""
        roots = {self.root(p) for p in places}
        for r in roots:
            self.of[r] = min(roots)
        return len(roots) > 1


def _slots(body):
    """Pairs of half circles that face each other: [(axis they lie along, middle, whole length, point, half circles' radius, axis of the rounds)]"""
    out, half = [], [r for r in body.part_round if abs(r[6] - math.pi) < 0.01]
    for n, a in enumerate(half):
        for b in half[n + 1:]:
            apart = np.flatnonzero(np.abs(a[1] - b[1]) > 1e-3)
            if a[0] == b[0] and abs(a[2] - b[2]) < 1e-3 and a[3] == b[3] and len(apart) == 1:
                i = int(apart[0])
                long = abs(a[1][i] - b[1][i]) + 2 * a[2]
                middle = (a[1] + b[1]) / 2
                inside = middle.copy()
                inside[a[0]] = (max(a[4], b[4]) + min(a[5], b[5])) / 2
                if body.inside(inside) != a[3]:
                    out.append((i, middle[i], long, middle, a[2], a[0]))
    return out


def _floors(body, looks, job):
    """The flat rings at the bottom of the counterbores that a note speaks of: [(axis, where)]. The note says how deep they are."""
    bores = {(float(m[0]), float(m[1])) for look in looks for g in look.group("notes") for t in g.getElementsByTagName("text") for m in re.findall(rf"C'BORE Ø({SIZE}), ({SIZE}) DEEP", _said(t))}
    deep = [("yz xz xy".split().index(f["on"]), f["from_mm"] + (1 if f["into"] == "+" else -1) * f["counterbore"]["depth_mm"], f["counterbore"]["diameter_mm"]) for f in job["features"]
            if f["op"] == "hole" and "counterbore" in f and any(abs(f["counterbore"]["diameter_mm"] - w) < 6e-3 and abs(f["counterbore"]["depth_mm"] - q) < 6e-3 for w, q in bores)]
    found = {}
    for f in body.solid.faces():
        n = np.abs(np.array(tuple(f.normal_at()))) if f.geom_type == GeomType.PLANE else np.zeros(3)
        if n.max() < 1 - 1e-9:
            continue
        i, at = int(n.argmax()), tuple(f.center())
        ring = any(k == i and abs(at[i] - v) < 1e-3 and any(e.geom_type == GeomType.CIRCLE and abs(2 * e.radius - w) < 6e-3 for e in f.edges()) for k, v, w in deep)
        found[(i, round(at[i], 4))] = found.get((i, round(at[i], 4)), True) and ring
    return [k for k, all_rings in found.items() if all_rings]


def sizes(body, looks, job, rings):
    out, count = [], 0
    slots, cuts = _slots(body), [f["size_mm"] for f in job["features"] if f["op"] == "chamfer"]
    lo, hi = body.lo, body.hi
    ties, real, floors = [], [], _floors(body, looks, job)
    ring_holes = [p for r in rings for p in r["holes"]]
    for i in range(3):
        need = {round(v, 4) for v in body.flat[i] if not any(f[0] == i and abs(f[1] - v) < 2e-3 for f in floors)}
        for (points, on, *_), by in zip(body.slant, body.cut_by):
            if on[i] and on.sum() == 2 and not any(abs(by - c) < 0.02 * c for c in cuts):
                need |= {round(v, 4) for v in points[:, i]}
        for r in body.round:
            if r[0] != i and not any(np.linalg.norm((r[1] - p) * (np.arange(3) != r[0])) < 1e-3 for p in ring_holes):
                need.add(round(r[1][i], 4))
        need |= {round(r["middle"][i], 4) for r in rings if r["axis"] != i}
        need |= {round(m, 4) for k, m, *_ in slots if k == i}
        real.append(sorted(need | {f[1] for f in floors if f[0] == i} | {round(r[1][i], 4) for r in body.part_round if r[0] != i}) + [m + s * w / 2 for k, m, w, *_ in slots if k == i for s in (-1, 1)] + [lo[i], hi[i]])
        ties.append(Ties(need))
    middle_lines = set()
    for look in looks:
        for p in look.paths("centre"):
            if len(p) == 2:
                for axis in (0, 1):
                    if abs(p[0][axis] - p[1][axis]) < 1e-6:
                        i, v = look.model(axis, p[0][axis])
                        middle_lines.add((look.name, i, round(v, 2)))
    given, spans, texts = [], [], []
    for look in looks:
        for g in (g for h in look.group("dims") for g in h.childNodes):
            paths = {c: [_vertices(p) for p in g.getElementsByTagName("path") if p.getAttribute("class") == c] for c in "wla"}
            said = _said(g.getElementsByTagName("text")[0])
            count += 1
            texts.append(said)
            axis = 0 if abs(paths["w"][0][0][0] - paths["w"][0][1][0]) < 1e-6 else 1
            ends = sorted(p[0][axis] for p in paths["w"])
            tips = sorted(p[0][axis] for p in paths["a"])
            level = paths["l"][0][0][1 - axis]
            word = re.match(rf"(Ø|)({SIZE})(?= |$)", said)
            if word is None:
                out.append(f"{look.name}: {said!r} isn't a size")
                continue
            if max(abs(a - b) for a, b in zip(ends, tips)) > 0.01 or any(abs(p[0][1 - axis] - level) > 0.01 for p in paths["a"]) or any(
                    not min(p[:, 1 - axis]) - 0.01 <= level <= max(p[:, 1 - axis]) + 0.01 for p in paths["w"]):
                out.append(f"{look.name}: the arrows of {said} don't end at its thin lines")
            is_, want = (ends[1] - ends[0]) / look.k, float(word[2])
            if abs(is_ - want) > 0.006 + 0.0021 / look.k:
                out.append(f"{look.name}: {said} is written where the sheet measures {is_:.2f}")
            i, a = look.model(axis, ends[0])
            _, b = look.model(axis, ends[1])
            a, b, near = min(a, b), max(a, b), 0.003 + 0.0021 / look.k
            if word[1]:
                fit = [r for r in body.round if look.across(r[0]) == 1 - axis and abs(2 * r[2] - want) < 0.006 and abs(r[1][i] - (a + b) / 2) < near]
                given += [("Ø", r[0], tuple(np.round(r[1], 3)), r[2]) for r in fit[:1]]
                if not fit:
                    out.append(f"{look.name}: the part has no round shape of {said} there")
                continue
            snap = [min(real[i], key=lambda v: abs(v - e), default=math.inf) for e in (a, b)]
            if any(abs(s - e) > near for s, e in zip(snap, (a, b))):
                out.append(f"{look.name}: {said} along {'xyz'[i]} runs from {a:.2f} to {b:.2f}, and the part has no face or middle at {[e for s, e in zip(snap, (a, b)) if abs(s - e) > near][0]:.2f}")
                continue
            spans.append((look.name, i, *snap, said))
    for name, i, a, b, said in sorted(spans, key=lambda s: s[2] - s[3]):  # the long ones first, for the same answer whatever their order on the sheet
        slot = next((s for s in slots if s[0] == i and abs(s[1] - s[2] / 2 - a) < 2e-3 and abs(s[1] + s[2] / 2 - b) < 2e-3), None)
        if slot:
            given.append(("slot", i, slot[1], slot[2]))
            continue
        middle, whole = (lo[i] + hi[i]) / 2, abs(a - lo[i]) < 2e-3 and abs(b - hi[i]) < 2e-3
        even = abs((a + b) / 2 - middle) < 2e-3 and (whole or (name, i, round(middle, 2)) in middle_lines or (name, i, round(middle, 2) + 0.0) in middle_lines)
        if not ties[i].tie(a, b, *([middle] if even else [])):
            out.append(f"{said} along {'xyz'[i]} says again what other sizes say already: given twice")
    for i, a, b, said in ((i, a, b, said) for _, i, a, b, said in spans for f in floors if f[0] == i and min(abs(a - f[1]), abs(b - f[1])) < 2e-3):
        out.append(f"{said} along {'xyz'[i]} says again how deep a counterbore is: given twice")
    for i, t in enumerate(ties):
        roots = {}
        for v in t.of:
            roots.setdefault(t.root(v), []).append(v)
        if len(roots) > 1:
            most = max(roots.values(), key=len)
            for lost in (g for g in roots.values() if g is not most):
                out.append(f"no size says where the part's {'xyz'[i]} = {', '.join(f'{v:g}' for v in lost[:4])} is")
    for s in slots:
        if ("slot", s[0], s[1], s[2]) not in given:
            out.append(f"no size gives the length of the slot, {s[2]:g}")
    return out, count, given, texts


# ---- notes

def _rings(body, looks):
    """The bolt circles that notes speak of, found in the solid: [{"axis", "middle", "holes", "d", "said"}] and problems."""
    out, wrong = [], []
    for look in looks:
        for g in (g for h in look.group("notes") for g in h.childNodes):
            words = [_said(t) for t in g.getElementsByTagName("text")]
            on = next((re.search(rf"ON Ø({SIZE})(?:, FIRST AT ({SIZE})°)?", w) for w in words if "ON Ø" in w), None)
            if not on:
                continue
            n, drill, i = int((re.match(r"(\d+)× ", words[0]) or [0, 1])[1]), _drill(words), int(np.abs(look.stand).argmax())
            bores = [r for r in body.every if r[0] == i and r[3] and abs(2 * r[2] - drill) < 0.006] or [r for r in body.round if r[0] == i and abs(2 * r[2] - drill) < 0.006]
            tip = _vertices(next(p for p in g.getElementsByTagName("path") if p.getAttribute("class") == "a"))[0]
            found = None
            for m in [np.mean([b[1] for b in bores], 0)] + [r[1] for r in body.round if r[0] == i] if bores else []:
                those = [b for b in bores if abs(np.linalg.norm(b[1] - m) - float(on[1]) / 2) < 6e-3]
                if len(those) == n and any(abs(np.linalg.norm(look.flat(b[1]) - tip)) < 60 for b in those):
                    found = (m, those)
                    break
            if found is None:
                wrong.append(f"{words[0]}: the part has no {n} such holes on Ø{on[1]}")
                continue
            m, those = found
            u, v = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[i]
            turn = sorted(math.degrees(math.atan2(b[1][v] - m[v], b[1][u] - m[u])) % 360 for b in those)
            if n > 1 and max(abs((q - p) - 360 / n) for p, q in zip(turn, turn[1:])) > 0.02:
                wrong.append(f"{words[0]}: the holes on Ø{on[1]} aren't evenly spaced")
            first = turn[0] % (360 / n)
            if on[2] and min(abs(first - float(on[2])), abs(first - float(on[2]) - 360 / n), abs(first - float(on[2]) + 360 / n)) > 0.02:
                wrong.append(f"{words[0]}: the first hole is at {first:.2f}°, not {on[2]}°")
            if not on[2] and min(min(t % 90, 90 - t % 90) for t in turn) > 0.02:
                wrong.append(f"{words[0]}: nothing says at which angle the holes on Ø{on[1]} start")
            out.append({"axis": i, "middle": m * (np.arange(3) != i), "holes": [b[1] for b in those], "d": drill})
    return out, wrong


def _drill(words):
    """The hole's own diameter in a note, or None."""
    for w in words:
        got = re.match(rf"(?:\d+× )?Ø({SIZE})", w)
        if got:
            return float(got[1])
    return None


def notes(body, looks, job, given):
    out, count, holes, radii, cuts = [], 0, [], [], []
    tolerance = lambda r: abs(r) < 6e-3  # noqa: E731
    for look in looks:
        i = int(np.abs(look.stand).argmax())
        for g in (g for h in look.group("notes") for g in h.childNodes):
            words = [_said(t) for t in g.getElementsByTagName("text")]
            tip = _vertices(next(p for p in g.getElementsByTagName("path") if p.getAttribute("class") == "a"))[0]
            count += 1
            if _near(tip[None], _pieces(look.paths("lines") + look.paths("hidden")))[0] > 0.3:
                out.append(f"{words[0]}: nothing is drawn where its arrow points")
            n, first = int((re.match(r"(\d+)× ", words[0]) or [0, 1])[1]), re.sub(r"^\d+× (?=[ØRM\d])", "", words[0])
            if first.startswith("R") and not first.startswith("Ra"):
                r = float(re.match(rf"R({SIZE})", first)[1])
                radii.append((r, n))
                faces = [f for q, f in body.radii if tolerance(q - r)] + _of_radius(body, r)
                if not faces:
                    out.append(f"{words[0]}: the part has no edge rounded with R{r:g}")
                elif min(_touch(look, f, tip) for f in faces) > 1.0:
                    out.append(f"{words[0]}: its arrow doesn't point at a rounding of that size")
            elif re.match(rf"{SIZE} × 45°", first):
                s = float(re.match(SIZE, first)[0])
                cuts.append((s, n))
                faces = [f for (*_, f), by in zip(body.slant, body.cut_by) if abs(by - s) < 0.02 * s] + [f for angle, f in body.cones if abs(angle - 90) < 0.1]
                if not any(f["op"] == "chamfer" and tolerance(f["size_mm"] - s) for f in job["features"]) or not faces:
                    out.append(f"{words[0]}: no edge is cut off by {s:g}")
                elif min(_touch(look, f, tip) for f in faces) > 1.0:
                    out.append(f"{words[0]}: its arrow doesn't point at a cut-off edge")
            elif first[:1] in "ØM":
                holes.append((look, i, words, n, first, tip))
            else:
                out.append(f"{words[0]!r}: what does this note say?")
    said_of = {}
    plain = lambda h: "THRU" not in "".join(h[2]) and "DEEP" not in "".join(h[2])  # noqa: E731
    spoken = []  # the bores that hole notes give
    for look, i, words, n, first, tip in sorted(holes, key=plain):
        drill = _drill(words)
        bores = [r for r in body.every if r[0] == i and abs(2 * r[2] - drill) < 6e-3]
        if "THRU" not in "".join(words) and "DEEP" not in "".join(words):  # just a round shape
            bores = [b for b in bores if not any(b is s for s in spoken)]
            given += [("Ø", r[0], tuple(np.round(r[1], 3)), r[2]) for r in bores]
            if len(bores) != n or not any(tolerance((np.linalg.norm(look.flat(b[1]) - tip) / look.k - b[2]) * 0.2) for b in bores):
                out.append(f"{words[0]}: the part has {len(bores)} round shapes of that size")
            continue
        bores = [b for b in bores if b[3]]
        asked = [f for f in job["features"] if f["op"] == "hole" and tolerance(f["diameter_mm"] - drill) and {"xy": 2, "xz": 1, "yz": 0}[f["on"]] == i and _fits(f, words, first)]
        if not bores:
            out.append(f"{words[0]}: the part has no hole of Ø{drill:g} that way")
            continue
        if not asked:
            out.append(f"{' / '.join(words)}: the job has no hole like that")
            continue
        wide = {drill} | {float(m) for w in words for m in re.findall(rf"(?:BORE|CSK) Ø({SIZE})", w)}
        if not any(abs(np.linalg.norm(look.flat(b[1]) - tip) - r / 2 * look.k) < 0.1 for b in bores for r in wide):
            out.append(f"{words[0]}: its arrow doesn't touch such a hole")
        heads = [f for f in job["features"] if f["op"] == "hole" and f not in asked and tolerance(f["diameter_mm"] - drill)]
        mine = [b for b in bores if _headed(body, b, asked) and not (any(_headed(body, b, [f], True) for f in heads)) and _as_said(body, b, words, asked)]
        spoken += mine
        key = (i, " / ".join(re.sub(r"^\d+× ", "", w) for w in words if not w.startswith("Ra")).split(" / ON")[0])
        old = said_of.setdefault(key, [0, mine])
        old[0] += n
    for (_, words), (n, mine) in said_of.items():
        if n != len(mine):
            out.append(f"{words}: noted for {n} holes, the part has {len(mine)}")
        given += [("Ø", b[0], tuple(np.round(b[1], 3)), b[2]) for b in mine]
        given += [("Ø", r[0], tuple(np.round(r[1], 3)), r[2]) for b in mine for r in body.round if r[0] == b[0] and np.linalg.norm(r[1] - b[1]) < 1e-3
                  and any(tolerance(2 * r[2] - float(m)) for m in re.findall(rf"BORE Ø({SIZE})", words))]
    for r in body.round:
        if ("Ø", r[0], tuple(np.round(r[1], 3)), r[2]) not in given:
            out.append(f"no size gives Ø{2 * r[2]:g} (along {'xyz'[r[0]]} at {', '.join(f'{v:g}' for k, v in enumerate(r[1]) if k != r[0])})")
    slot = {round(s[4], 3) for s in _slots(body)}
    corners = {}
    for r in body.part_round:
        if not any(abs(r[2] - s) < 2e-3 for s in slot) and ("Ø", r[0], tuple(np.round(r[1], 3)), r[2]) not in given:
            corners[round(r[2], 3)] = corners.get(round(r[2], 3), 0) + 1
    for r, _ in body.radii:
        corners.setdefault(round(r, 3), 0)
    fillets = [f for f in job["features"] if f["op"] == "fillet"]
    for r, there in corners.items():
        noted = [n for q, n in radii if tolerance(q - r)]
        if not noted:
            out.append(f"no size gives the rounding R{r:g}")
        elif not any(tolerance(f["radius_mm"] - r) for f in fillets) and sum(noted) != there:
            out.append(f"R{r:g} is noted for {sum(noted)} corners, the part has {there}")
    for kind, key, noted in (("fillet", "radius_mm", radii), ("chamfer", "size_mm", cuts)):
        for v in {f[key] for f in job["features"] if f["op"] == kind}:
            want = sum(f["count"] for f in job["features"] if f["op"] == kind and tolerance(f[key] - v))
            is_ = sum(n for q, n in noted if tolerance(q - v))
            if is_ < want and not any(f["op"] == "mirror" for f in job["features"]):
                size = f"{'R' if kind == 'fillet' else ''}{v:g}{'' if kind == 'fillet' else ' × 45°'}"
                out.append(f"{size} is noted for {is_:g} edges, the job has {want:g}" if is_ else f"no size gives the {want:g} edges of {size}")
    return out, count


def _of_radius(body, r):
    return [f for f in body.solid.faces() if f.geom_type == GeomType.CYLINDER and abs(BRepAdaptor_Surface(f.wrapped).Cylinder().Radius() - r) < 6e-3]


def _touch(look, face, tip):
    """How far a point of the sheet is from a face in this view, in mm of paper."""
    p = look.flat(np.array([tuple(face.position_at(u, v)) for u in np.linspace(0, 1, 25) for v in np.linspace(0, 1, 25)]))
    return float(np.linalg.norm(p - tip, axis=1).min())


def _fits(f, words, first):
    """Is this the job's hole that the note speaks of?"""
    text = " / ".join(words)
    deep = lambda label: next((float(m) for m in re.findall(rf"{label}, ({SIZE}) DEEP", text)), None)  # noqa: E731
    same = lambda a, b: a is not None and b is not None and abs(a - b) < 6e-3  # noqa: E731
    if "thread" in f:
        long = f.get("thread_mm", f.get("depth_mm"))
        if not re.match(rf"{f['thread']}(?=,| )", first) or (long is None) != (" THRU" in first) or (long is not None and not same(deep(f["thread"]), long)):
            return False
    elif first.startswith("M"):
        return False
    drill = rf"(?:^|/ |× )Ø{f['diameter_mm']:g}"
    if "depth_mm" in f and not same(deep(drill), f["depth_mm"]):
        return False
    if "through" in f and "THRU" not in text:
        return False
    bore, sink = re.search(rf"C'BORE Ø({SIZE}), ({SIZE}) DEEP", text), re.search(rf"CSK Ø({SIZE}) × ({SIZE})°", text)
    if ("counterbore" in f) != bool(bore) or ("countersink" in f) != bool(sink):
        return False
    return (not bore or (same(float(bore[1]), f["counterbore"]["diameter_mm"]) and same(float(bore[2]), f["counterbore"]["depth_mm"]))) and (
        not sink or (same(float(sink[1]), f["countersink"]["diameter_mm"]) and same(float(sink[2]), f["countersink"]["angle_deg"])))


def _headed(body, bore, holes, must=False):
    """Does the bore start with the countersink or counterbore of one of these holes? must: a hole without either doesn't count."""
    i, at = bore[:2]
    beside = lambda p: np.linalg.norm((p - at) * (np.arange(3) != i)) < 1e-3  # noqa: E731
    for f in holes:
        sink, deep = f.get("countersink"), f.get("counterbore")
        if sink and any(beside(p) and abs(angle - sink["angle_deg"]) < 0.1 and abs(wide - sink["diameter_mm"]) < 6e-3 for p, angle, wide in body.sinks):
            return True
        if deep and any(r[0] == i and beside(r[1]) and abs(2 * r[2] - deep["diameter_mm"]) < 6e-3 for r in body.every):
            return True
        if not sink and not deep and not must:
            return True
    return False


def _as_said(body, bore, words, asked):
    """Is this bore of the solid as deep, and its wider start as wide and deep, as the note says?"""
    text = " / ".join(words)
    i, at, _, _, lo, hi, _ = bore
    for f in asked:
        way = 1 if f["into"] == "+" else -1
        end = hi if way > 0 else lo
        if "depth_mm" in f and abs(end - (f["from_mm"] + way * f["depth_mm"])) > 0.01:
            continue
        if "through" in f:
            p = at.copy()
            p[i] = end + way * body.eps
            if body.inside(p):
                continue
        b = re.search(rf"C'BORE Ø({SIZE}), ({SIZE}) DEEP", text)
        if b:
            wide = [r for r in body.every if r[0] == i and np.linalg.norm(r[1] - at) < 1e-3 and abs(2 * r[2] - float(b[1])) < 6e-3]
            if not any(abs((r[5] if way > 0 else r[4]) - (f["from_mm"] + way * float(b[2]))) < 0.01 for r in wide):
                continue
        return True
    # a mirrored hole starts at another place than the job says: its own length then
    return any(f["op"] == "hole" for f in asked) and getattr(body, "mirrored", False)


# ---- is it readable

def readable(looks, root):
    out, boxes = [], []
    title = next(g for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-title")
    frame, block = [_vertices(p) for p in title.getElementsByTagName("path") if p.getAttribute("class") == "frame"]
    for look in looks:
        texts = [(t, _box(t)) for t in look.g.getElementsByTagName("text")]
        strokes = [(p, shapely.LineString(_vertices(p))) for p in look.g.getElementsByTagName("path") if p.getAttribute("class") != "a"]
        for n, (t, b) in enumerate(texts):
            tight = b.buffer(-0.25)
            for u, c in texts[n + 1:]:
                if tight.intersects(c):
                    out.append(f"{look.name}: {_said(t)!r} and {_said(u)!r} run into each other")
            crossed = [p for p, s in strokes if s.intersects(tight)]
            if crossed:
                out.append(f"{look.name}: a line runs through {_said(t)!r}")
        whole = np.concatenate([np.array(s.bounds).reshape(2, 2) for _, s in strokes] + [np.array(b.bounds).reshape(2, 2) for _, b in texts])
        boxes.append((look.name, shapely.box(*whole.min(0), *whole.max(0))))
    picture = next((g for g in root.getElementsByTagName("g") if "blender-mcp-part-picture" in g.getAttribute("class")), None)
    if picture:
        p = np.concatenate([_vertices(q) for q in picture.getElementsByTagName("path")])
        boxes.append(("the picture", shapely.box(*p.min(0), *p.max(0))))
    inner = shapely.box(*frame.min(0), *frame.max(0))
    corner = shapely.box(block[:, 0].min(), block[:, 1].min(), frame[:, 0].max(), frame[:, 1].max())
    for n, (name, b) in enumerate(boxes):
        if not inner.contains(b):
            out.append(f"{name} runs out of the frame")
        if b.intersects(corner):
            out.append(f"{name} runs into the title block")
        out += [f"{name} and {other} run into each other" for other, c in boxes[n + 1:] if b.intersects(c)]
    return out


def titles(root, job):
    said = {t.getAttribute("data-field"): _said(t) for t in root.getElementsByTagName("text") if t.getAttribute("data-field")}
    spec, part = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}, job["part"]
    want = {"part": part["name"], "number": part.get("number"), "material": (part.get("material") or {}).get("name"), "general_tolerance": spec.get("general_tolerance"),
            "finish": spec.get("finish"), "edges": spec.get("edges"), "scale": spec.get("scale"), **(spec.get("title_block") or {})}
    return [f"the title block's {k} says {said.get(k)!r}, not {v!r}" for k, v in want.items() if v and said.get(k) != str(v)]


def scale(root):
    """Paper mm to one of the part's."""
    a, b = (float(v) for v in next(_said(t) for t in root.getElementsByTagName("text") if t.getAttribute("data-field") == "scale").split(":"))
    return a / b


def on_paper(root):
    """([(text, (middle, half its length, height, way it runs))], points on the part's lines) of the views, for a look at the rendered sheet."""
    words, lines = [], []
    for g in root.getElementsByTagName("g"):
        if g.getAttribute("class") != "blender-mcp-part-view":
            continue
        for t in g.getElementsByTagName("text"):
            x0, y0, x1, y1 = _box(t).bounds
            up = "rotate" in t.getAttribute("transform")
            words.append((_said(t), (np.array([(x0 + x1) / 2, (y0 + y1) / 2]), (y1 - y0 if up else x1 - x0) / 2, (x1 - x0 if up else y1 - y0) / 2, np.array([0.0, 1.0] if up else [1.0, 0.0]))))
        lines += [_along([_vertices(p) for h in g.childNodes if h.nodeName == "g" and h.getAttribute("class") == "blender-mcp-part-lines" for p in h.getElementsByTagName("path")], 2.0)]
    return words, np.concatenate(lines)


def check(svg, solid, job, body=None):
    """{"problems": [...], "sizes": n, "notes": n, "views": [...], "warnings": [what the sheet says it leaves out]}. body: Body(solid), when one solid is held against several sheets."""
    root = minidom.parseString(svg.encode("utf-8")).documentElement
    spec = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    looks = [Look(g, scale(root), {s["name"]: s for s in spec.get("sections", [])}) for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-part-view"]
    body = body or Body(solid)
    body.mirrored = any(f["op"] == "mirror" for f in job["features"])
    out = titles(root, job)
    missing = {*spec.get("views", ["front", "top"]), *(s["name"] for s in spec.get("sections", []))} - {v.name for v in looks}
    out += [f"the view {m} isn't on the sheet" for m in sorted(missing)]
    for look in looks:
        out += lines(body, look)
    rings, wrong = _rings(body, looks)
    note = next((_said(t) for t in root.getElementsByTagName("text") if t.getAttribute("class") == "blender-mcp-note"), "")
    of_sizes, count, given, texts = sizes(body, looks, job, rings)
    of_notes, noted = notes(body, looks, job, given)
    texts += [_said(t) for look in looks for g in look.group("notes") for t in g.getElementsByTagName("text")]
    for t in spec.get("tolerances", []):
        words = [t["fit"]] if "fit" in t else []
        words += [f"±{t['plus_mm']:g}"] if t.get("plus_mm") and t.get("plus_mm") == t.get("minus_mm") else []
        words += [f"Ra {t['ra_um']:g}"] if "ra_um" in t else []
        out += [f"{t['of']}: {w} isn't on the sheet" for w in words if not any(w in s.replace("/", " ").split() or f" {w}" in f" {s}" for s in texts)]
    sizes_only = wrong + of_sizes + of_notes
    if note:  # some of the sizes are said to be missing, so what is missing isn't a fault, what is wrong still is
        sizes_only = [p for p in sizes_only if not p.startswith("no size")]
    out += sizes_only + readable(looks, root)
    return {"problems": list(dict.fromkeys(out)), "sizes": count, "notes": noted, "views": [v.name for v in looks], "warnings": [note] if note else []}
