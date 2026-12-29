"""Read an assembly's drawing back from its SVG and hold it against the STEP file. Shares no code with asmsheet.py, partviews.py and partsheet.py, which draw it.

- lines: rays from the edges of every item to the eye say what is in sight, in the views, in the sections and in the items drawn apart.
- sections: screws, nuts and washers cut along their length and the items the job names stay whole, all else is hatched; parts that touch are hatched differently.
- balloons: a ray through the point each number points at must meet an item of that part first; every row of the parts list has one number.
- the parts list: every row against the items counted and weighed in the file.
- sizes: the overall ones, measured on the sheet and on the assembly.
- readable: words clear of lines and of each other, nothing on top of anything else.
"""
import math
import re
from xml.dom import minidom

import numpy as np
import shapely
from build123d import Compound
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopLoc import TopLoc_Location

import check_assembly
import drawingcheck as dc

FASTENERS = ("screw", "nut", "washer")
A, B = math.radians(45), math.asin(1 / math.sqrt(3))
ISO = np.array([[math.cos(A) * math.cos(B), -math.sin(A) * math.cos(B), math.sin(B)], [math.sin(A), math.cos(A), 0],
                [-math.cos(A) * math.sin(B), math.sin(A) * math.sin(B), math.cos(B)]])  # to the eye, right, up
COLUMNS = ("pos", "qty", "part", "number", "material", "mass")


class One(dc.Body):
    """An item for looking at: its edges, rims and what a ray meets."""

    def __init__(self, item, move=None):
        shape = item.shape
        if move is not None:
            t = gp_Trsf()
            t.SetTranslation(gp_Vec(*map(float, move)))
            shape = shape.Moved(TopLoc_Location(t))
        self.name, self.of = item.name, item.of
        solids = Compound(shape).solids()
        super().__init__(solids[0] if len(solids) == 1 else Compound(solids))

    def _faces(self):
        pass  # sizes aren't read here


class Rays:
    """Rays to the eye against many items: only those whose outline the ray is in, and that aren't all behind it, are looked at."""

    def __init__(self, ones, look):
        self.ones, self.frame = ones, np.stack([look.right, look.up, look.stand])
        corners = [np.array([[(o.lo, o.hi)[a][0], (o.lo, o.hi)[b][1], (o.lo, o.hi)[c][2]] for a in (0, 1) for b in (0, 1) for c in (0, 1)]) @ self.frame.T for o in ones]
        self.lo = np.array([c.min(0) for c in corners]).reshape(-1, 3) - 1e-3
        self.hi = np.array([c.max(0) for c in corners]).reshape(-1, 3) + 1e-3
        self.way = gp_Dir(*map(float, look.stand))

    def meet(self, p, far):
        x, y, z = self.frame @ p
        lo, hi = self.lo, self.hi
        there = np.flatnonzero((lo[:, 0] <= x) & (x <= hi[:, 0]) & (lo[:, 1] <= y) & (y <= hi[:, 1]) & (hi[:, 2] >= z) & (lo[:, 2] <= z + far))
        if not len(there):
            return False
        line = gp_Lin(gp_Pnt(*map(float, p)), self.way)
        for n in there:
            rays = self.ones[n].rays
            rays.Perform(line, 0.0, float(far))
            if rays.NbPnt():
                return True
        return False


class Scene:
    """All the items as one view shows them. Stands in for a dc.Body when lines are checked."""

    def __init__(self, ones, look, whole=()):
        self.ones, self.look, self.sight = ones, look, {}
        self.lo, self.hi = np.min([o.lo for o in ones], 0), np.max([o.hi for o in ones], 0)
        self.eps, self.far = max(self.hi - self.lo) * 2e-4, 4 * max(self.hi - self.lo)
        if look.cut:
            i, at = look.cut
            self.whole = [o for o in ones if o.name in whole and o.lo[i] < at - 1e-6 and o.hi[i] > at + 1e-6]
            self.rest = [o for o in ones if o not in self.whole and min((at - v) * look.stand[i] for v in (o.lo[i], o.hi[i])) < self.far and max((at - v) * look.stand[i] for v in (o.lo[i], o.hi[i])) > 1e-6]
        else:
            self.whole, self.rest = ones, []
        self.rest.sort(key=lambda o: not getattr(o, "screw", False))  # where a screw is in its thread, the cut shows the screw
        self.to_whole, self.to_rest = Rays(self.whole, look), Rays(self.rest, look)
        box = lambda o: np.sort(np.stack([[o.lo @ look.right, o.hi @ look.right], [o.lo @ look.up, o.hi @ look.up]]), 1)  # noqa: E731
        self.flat = {o.name: self._outer(o) if abs(np.abs(look.stand).max() - 1) > 1e-9 else box(o) for o in ones}

    def _outer(self, o):
        corners = np.array([[(o.lo, o.hi)[a][0], (o.lo, o.hi)[b][1], (o.lo, o.hi)[c][2]] for a in (0, 1) for b in (0, 1) for c in (0, 1)])
        return np.array([[(corners @ v).min(), (corners @ v).max()] for v in (self.look.right, self.look.up)])

    def over(self, o, p):
        """Could a ray from p to the eye meet this item at all?"""
        (a, b), (c, d) = self.flat[o.name]
        return a - self.eps <= p @ self.look.right <= b + self.eps and c - self.eps <= p @ self.look.up <= d + self.eps

    def depth(self, p):
        return (self.look.cut[1] - p[self.look.cut[0]]) * self.look.stand[self.look.cut[0]] if self.look.cut else self.far

    def covered(self, p):
        """Is one of the items left whole in front of a point of the cut?"""
        return self.to_whole.meet(p, self.far)  # a ray that starts in an item leaves it through a face

    def seen(self, p, look, beside):
        depth = self.depth(p)
        for b in beside:
            q = p + b
            if self.to_whole.meet(q, self.far):
                continue
            if look.cut and depth > 2 * self.eps and (self.to_rest.meet(q, depth - 2 * self.eps) or any(self.over(o, q) and o.inside(q) for o in self.rest)):
                continue
            return True
        return False

    def edges(self):
        out = [e for o in self.whole for e in o.edges()]
        for points, sharp in (e for o in self.rest for e in o.edges()):
            out += [(p, sharp) for p in self._behind(points)]
        return out

    def rims(self, stand):
        out = [e for o in self.whole for e in o.rims(stand)]
        return out + [p for o in self.rest for e in o.rims(stand) for p in self._behind(e)]

    def _behind(self, points):
        """The pieces of a line of points that lie behind the cut."""
        deep = np.array([self.depth(p) for p in points])
        if (deep > -1e-6).all():
            return [np.asarray(points)]
        out, now = [], []
        for k, (p, z) in enumerate(zip(points, deep)):
            if k and (z > 0) != (deep[k - 1] > 0) and abs(z - deep[k - 1]) > 1e-12:
                now.append(points[k - 1] + (p - points[k - 1]) * (0 - deep[k - 1]) / (z - deep[k - 1]))
            if z > 0:
                now.append(p)
            elif now:
                out.append(np.array(now))
                now = []
        return out + ([np.array(now)] if len(now) > 1 else []) if len(now) != 1 else out

    def matter(self, p, look):
        if self.covered(p):
            return "whole"
        return next((o.name for o in self.rest if self.over(o, p) and o.inside(p)), False)

    def runs(self):
        """Along lines across the cut: [[(from, to, item), ...]] in mm of the assembly, with the point each line starts at."""
        look, (i, at) = self.look, self.look.cut
        lo, hi = sorted(look.up @ v for v in (self.lo, self.hi))
        a, b = sorted(look.right @ v for v in (self.lo, self.hi))
        for h in lo + (hi - lo) * (np.arange(53) + 0.413) / 53:
            start = look.right * (a - 10) + look.up * h
            start[i] = at
            row = []
            for o in self.rest:
                hits = o.hits(start, look.right, b - a + 20) if self.flat[o.name][1][0] <= h <= self.flat[o.name][1][1] else []
                row += [(p, q, o) for p, q in zip(hits, hits[1:]) if q - p > 1e-6 and o.inside(start + look.right * (p + q) / 2)]
            for a_, b_, s in [r for r in row if getattr(r[2], "screw", False)]:
                row = [q for p in row for q in ([p] if p[2] is s or p[1] <= a_ or p[0] >= b_ else [(p[0], a_, p[2]), (b_, p[1], p[2])]) if q[1] - q[0] > 1e-6]
            yield start, sorted(row, key=lambda r: r[0])

    def outline(self, look):
        out = []
        for start, row in self.runs():
            for p, q, _ in row:
                for x in (p, q):
                    there = start + look.right * x
                    if not self.covered(there + look.right * self.eps) and not self.covered(there - look.right * self.eps):
                        out.append((look.flat(there), None))
        return out

    def hatching(self, look, edge):
        name, drawn, out, style = look.name, {}, [], {}
        for g in look.group("hatch"):
            drawn.setdefault(g.getAttribute("data-part"), []).extend(dc._vertices(p) for p in g.getElementsByTagName("path"))
        missing, touching = {}, set()
        for start, row in self.runs():
            for n, (p, q, o) in enumerate(row):
                middle = start + look.right * (p + q) / 2
                if (q - p) * look.k > 7 and not self.covered(middle):
                    missing.setdefault(o.of, []).append(look.flat(middle))
                if n + 1 < len(row) and row[n + 1][0] - q < 1e-3 and row[n + 1][2].of != o.of and not self.covered(start + look.right * q):
                    touching.add(frozenset((o.of, row[n + 1][2].of)))
        for of, points in missing.items():
            if (dc._near(np.array(points), dc._pieces(drawn.get(of, []))) > 2.2).mean() > 0.02:
                out.append(f"{name}: {of} is cut, and isn't hatched all over")
        for of, paths in drawn.items():
            bad = 0
            for q in dc._along(paths, 4.0):
                p = look.back(q)
                bad += self.covered(p) or next((o.of for o in self.rest if self.over(o, p) and o.inside(p)), None) != of
            if bad:
                out.append(f"{name}: hatching of {of} where the cut doesn't meet it")
            way = np.array([p[-1] - p[0] for p in paths])
            long = np.linalg.norm(way, axis=1) > 1
            if long.any():
                way = way[long] / np.linalg.norm(way[long], axis=1)[:, None]
                way *= np.sign(way[:, :1])
                n = np.array([-way[0][1], way[0][0]])
                at = np.unique(np.round([p[0] @ n for p, ok in zip(paths, long) if ok], 2))
                style[of] = (round(math.degrees(math.atan2(way[0][1], way[0][0]))), round(float(np.diff(at).min()), 1) if len(at) > 1 else None)
        for pair in touching:
            a, b = sorted(pair)
            if a in style and b in style and style[a] == style[b]:
                out.append(f"{name}: {a} and {b} touch, and are hatched the same way")
        return out


class Iso(dc.Look):
    """The items drawn apart."""

    def __init__(self, g):
        self.name, self.g, self.k, self.cut = "exploded", g, float(g.getAttribute("data-k")), None
        self.at = np.array([float(v) for v in g.getAttribute("data-at").split()])
        self.stand, self.right, self.up = ISO


# ---- numbers

def pointed(look, scene):
    """[(what a balloon says, the part it points at or None)]"""
    out = []
    for g in (b for h in look.group("balloons") for b in h.childNodes):
        pointer, dot, ring = (dc._vertices(p) for p in g.getElementsByTagName("path"))
        said, tip, middle = dc._said(g.getElementsByTagName("text")[0]), pointer[-1], ring[:-1].mean(0)
        x0, y0, x1, y1 = _words(g.getElementsByTagName("text")[0], 3.5, True).bounds
        if np.linalg.norm(dot[:-1].mean(0) - tip) > 0.05 or abs(np.linalg.norm(pointer[0] - middle) - np.linalg.norm(ring[0] - middle)) > 0.05 or math.dist(((x0 + x1) / 2, (y0 + y1) / 2), middle) > 0.6:
            out.append((said, None))
            continue
        p = look.right * (tip[0] - look.at[0]) / look.k - look.up * (tip[1] - look.at[1]) / look.k + look.stand * (max(np.abs([scene.lo, scene.hi]).max() * 4, 1))
        ends = 2 * np.linalg.norm(p) + scene.far
        first = []
        for o in scene.whole:
            first += [(h, o.of) for h in o.hits(p, -look.stand, ends)[:1]]
        if look.cut:  # what is cut starts at the cut
            q = p + look.stand * ((look.cut[1] - p[look.cut[0]]) * look.stand[look.cut[0]])
            down = float((p - q) @ look.stand)
            for o in scene.rest:
                first += [(down, o.of)] if o.inside(q) else [(down + h, o.of) for h in o.hits(q, -look.stand, ends)[:1]]
        out.append((said, min(first, key=lambda f: f[0])[1] if first else None))
    return out


def rows(root, want):
    """What is wrong with the parts list. want: the rows as measured in the file."""
    out, seen = [], {}
    for g in root.getElementsByTagName("g"):
        if g.getAttribute("class") == "blender-mcp-parts-row":
            cells = {t.getAttribute("data-col"): dc._said(t) for t in g.getElementsByTagName("text")}
            if cells.get("pos") in seen:
                out.append(f"the parts list has two rows {cells.get('pos')}")
            seen[cells.get("pos")] = cells
    for r in want:
        there = seen.pop(str(r["pos"]), None)
        if there is None:
            out.append(f"the parts list has no row {r['pos']}, {r['part']}")
            continue
        for key in ("qty", "part", "number", "material"):
            if there.get(key, "") != str(r[key]):
                out.append(f"the parts list, {r['part']}: {key} says {there.get(key, '')!r}, not {str(r[key])!r}")
        mass, real = there.get("mass", ""), None if r["each_kg"] is None else r["each_kg"] * r["qty"]
        if (mass == "") != (real is None) or real is not None and abs(float(mass) / real - 1) > 6e-3:
            out.append(f"the parts list, {r['part']}: mass says {mass!r}, and it is {'not known' if real is None else f'{real:.4g} kg'}")
    return out + [f"the parts list has a row {k} that is no part of the job" for k in seen]


# ---- sizes

def overall(looks, lo, hi):
    out, given = [], set()
    for look in looks:
        for g in (g for h in look.group("dims") for g in h.childNodes):
            by = {c: [dc._vertices(p) for p in g.getElementsByTagName("path") if p.getAttribute("class") == c] for c in "wla"}
            said = dc._said(g.getElementsByTagName("text")[0])
            axis = 0 if abs(by["w"][0][0][0] - by["w"][0][1][0]) < 1e-6 else 1
            ends, tips = sorted(p[0][axis] for p in by["w"]), sorted(p[0][axis] for p in by["a"])
            if len(ends) != 2 or max(abs(a - b) for a, b in zip(ends, tips)) > 0.01:
                out.append(f"{look.name}: the arrows of {said} don't end at its thin lines")
                continue
            (i, a), (_, b) = look.model(axis, ends[0]), look.model(axis, ends[1])
            a, b, near = min(a, b), max(a, b), 0.006 + 0.0021 / look.k
            if abs(a - lo[i]) > near or abs(b - hi[i]) > near or not re.fullmatch(dc.SIZE, said) or abs(float(said) - (hi[i] - lo[i])) > 0.0051:
                out.append(f"{look.name}: {said} is written along {'xyz'[i]} from {a:.2f} to {b:.2f}; the assembly runs from {lo[i]:.2f} to {hi[i]:.2f}, {hi[i] - lo[i]:g}")
            elif i in given:
                out.append(f"{said} along {'xyz'[i]} is given twice")
            given.add(i)
    return out + [f"no size says how large the assembly is along {'xyz'[i]}, {hi[i] - lo[i]:g}" for i in range(3) if i not in given and any(k.across(i) is not None for k in looks)]


# ---- the sheet

def _words(t, usual, middle):
    size = float((re.search(r"font-size:\s*([\d.]+)", t.getAttribute("style")) or [0, usual])[1])
    w, h, x, y = 0.54 * size * len(dc._said(t)), 0.72 * size, float(t.getAttribute("x")), float(t.getAttribute("y"))
    return shapely.box(x - w / 2 if middle else x, y - h, x + (w / 2 if middle else w), y)


def tidy(root, looks, iso):
    out = dc.readable(looks, root)
    lists = [g for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-parts-list"]
    if len(lists) != 1:
        return out + ["there is no parts list"]
    paths = [dc._vertices(p) for p in lists[0].getElementsByTagName("path")]
    whole = shapely.box(*np.concatenate(paths).min(0), *np.concatenate(paths).max(0))
    texts = [(dc._said(t), _words(t, 2.1 if t.getAttribute("class") == "label" else 2.8, False)) for t in lists[0].getElementsByTagName("text")]
    for n, (said, b) in enumerate(texts):
        tight = b.buffer(-0.2)
        if not whole.contains(tight):
            out.append(f"the parts list: {said!r} runs out of it")
        elif any(shapely.LineString(p).intersects(tight) for p in paths) or any(tight.intersects(c) for _, c in texts[n + 1:]):
            out.append(f"the parts list: {said!r} runs into a line or another word")
    title = next(g for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-title")
    frame, block = (dc._vertices(p) for p in title.getElementsByTagName("path") if p.getAttribute("class") == "frame")
    boxes = [("the parts list", whole.buffer(-0.01)), ("the title block", shapely.box(block[:, 0].min(), block[:, 1].min(), frame[:, 0].max(), frame[:, 1].max()).buffer(-0.01))]
    for look in looks + iso:
        those = np.concatenate([dc._vertices(p) for p in look.g.getElementsByTagName("path")])
        boxes.append((look.name, shapely.box(*those.min(0), *those.max(0))))
    inner = shapely.box(*frame.min(0), *frame.max(0))
    for n, (name, b) in enumerate(boxes):
        if not inner.contains(b):
            out.append(f"{name} runs out of the frame")
        out += [f"{name} and {other} run into each other" for other, c in boxes[n + 1:] if b.intersects(c)]
    for look in looks + iso:  # numbers clear of each other and of what is drawn
        rings = [(dc._said(g.getElementsByTagName("text")[0]), shapely.Polygon(dc._vertices(g.getElementsByTagName("path")[2]))) for h in look.group("balloons") for g in h.childNodes]
        drawn = [shapely.LineString(p) for p in look.paths("lines") if len(p) > 1]
        for n, (said, r) in enumerate(rings):
            if any(r.intersects(c) for _, c in rings[n + 1:]) or any(r.intersects(s) for s in drawn):
                out.append(f"{look.name}: the number {said} stands on something")
        pointers = [shapely.LineString(dc._vertices(g.getElementsByTagName("path")[0])) for h in look.group("balloons") for g in h.childNodes]
        if any(a.intersects(b) for n, a in enumerate(pointers) for b in pointers[n + 1:]):
            out.append(f"{look.name}: the pointers of two numbers cross")
    return out


def titles(root, job, mass):
    said = {t.getAttribute("data-field"): dc._said(t) for t in root.getElementsByTagName("text") if t.getAttribute("data-field")}
    spec, top = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}, job["assembly"]
    want = {"part": top["name"], "number": top.get("number"), "scale": spec.get("scale"), **(spec.get("title_block") or {})}
    out = [f"the title block's {k} says {said.get(k)!r}, not {v!r}" for k, v in want.items() if v and said.get(k) != str(v)]
    there = said.get("mass")
    if (there is None) != (mass is None) or mass is not None and abs(float(there.split()[0]) / mass - 1) > 6e-3:
        out.append(f"the title block's mass says {there!r}, and it is {'not known' if mass is None else f'{mass:.4g} kg'}")
    return out


def stays_whole(items, job, cut):
    """The names of the items a section leaves whole."""
    i, at = "xyz".index(cut["across"]), cut.get("at_mm", 0)
    return {*cut.get("whole", ())} | {o.name for o in items if job["parts"][o.of].get("kind") in FASTENERS and abs(o.turn[i, 2]) < 1e-6 and abs(o.move[i] - at) < 1e-3}


def not_apart(items, job, moved):
    """Items that are still where they belong in the view of the items drawn apart."""
    out = [f"exploded: {o.name} isn't in the list of moves" for o in items if o.name not in moved]
    for s in job["steps"] if not out else ():
        for m in s.get("mates", ()) if s["op"] not in ("bolt", "place") else ():
            other = (m.get("against") or m.get("in_line_with") or {}).get("item")
            if other in moved and s["name"] in moved and np.allclose(moved[other], moved[s["name"]]):
                out.append(f"exploded: {s['name']} isn't drawn apart from {other}")
    return list(dict.fromkeys(out))


def on_paper(root):
    """The words and the lines of the sheet, for a look at its picture."""
    words, lines = dc.on_paper(root)
    lines = [lines]
    for g in root.getElementsByTagName("g"):
        name = g.getAttribute("class")
        if name == "blender-mcp-part-exploded":
            lines.append(dc._along([dc._vertices(p) for h in g.childNodes if h.getAttribute("class") == "blender-mcp-part-lines" for p in h.getElementsByTagName("path")], 2.0))
        if name == "blender-mcp-parts-list" or name == "blender-mcp-part-balloon" and g.parentNode.parentNode.getAttribute("class") == "blender-mcp-part-exploded":
            for t in g.getElementsByTagName("text"):
                x0, y0, x1, y1 = _words(t, 2.1 if t.getAttribute("class") == "label" else 2.8 if name == "blender-mcp-parts-list" else 3.5, name != "blender-mcp-parts-list").bounds
                words.append((dc._said(t), (np.array([(x0 + x1) / 2, (y0 + y1) / 2]), (x1 - x0) / 2, (y1 - y0) / 2, np.array([1.0, 0.0]))))
    return words, np.concatenate(lines)


def check(svg, items, job, native, kept=None):
    """{"problems", "views", "balloons", "rows"}. kept: a dict that keeps what was seen in the file, when one assembly is held against several sheets."""
    kept = {} if kept is None else kept

    def scene_of(look, whole=(), moved=None):
        key = (look.name, look.cut, look.k, *look.at, *sorted(whole), str(moved))
        if key not in kept:
            kept[key] = Scene([One(i, moved[i.name]) for i in items] if moved else ones, look, whole)
        kept[key].look = look
        return kept[key]
    root = minidom.parseString(svg.encode("utf-8")).documentElement
    spec = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    cuts = {s["name"]: s for s in spec.get("sections", [])}
    looks = [dc.Look(g, dc.scale(root), cuts) for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-part-view"]
    list_ = check_assembly.listed(job, items)
    mass = None if any(r["each_kg"] is None for r in list_) else sum(r["each_kg"] * r["qty"] for r in list_)
    out = titles(root, job, mass) + rows(root, list_)
    out += [f"the view {m} isn't on the sheet" for m in sorted({*spec.get("views", ["front", "top"]), *cuts} - {v.name for v in looks})]
    ones, said = kept.get("items") or [One(i) for i in items], []
    kept["items"] = ones
    for one in ones:
        one.screw = job["parts"][one.of].get("kind") == "screw"
    for look in looks:
        scene = scene_of(look, stays_whole(items, job, cuts[look.name]) if look.cut else ())
        out += dc.lines(scene, look)
        said += pointed(look, scene)
    out += overall(looks, np.min([o.lo for o in ones], 0), np.max([o.hi for o in ones], 0))
    iso = [Iso(g) for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-part-exploded"]
    if spec.get("exploded", True):
        moved = native.get("exploded") or {}
        out += not_apart(items, job, moved)
        if not iso:
            out.append("the items aren't drawn apart")
        elif all(i.name in moved for i in items):
            scene = scene_of(iso[0], moved=moved)
            out += dc.lines(scene, iso[0])
            said += pointed(iso[0], scene)
    number = {str(r["pos"]): r["part"] for r in list_}
    for words, of in said:
        if words not in number:
            out.append(f"the number {words} isn't in the parts list")
        elif number[words] != of:
            out.append(f"the number {words} points at {of or 'nothing'}, and in the parts list it is {number[words]}")
    count = [w for w, _ in said]
    out += [f"no number {n} on the drawing: {of}" for n, of in number.items() if n not in count] + [f"the number {n} is there twice" for n in number if count.count(n) > 1]
    out += tidy(root, looks, iso)
    return {"problems": list(dict.fromkeys(out)), "views": [v.name for v in looks], "balloons": len(said), "rows": len(list_)}
