"""The drawing of an assembly on a standard sheet as SVG (1 unit = 1 mm of paper): views with the overall sizes, sections in which bolts and shafts stay whole, the items drawn
apart with the numbers of the parts list on them, and the parts list above the title block. The views themselves come from partviews.py, sizes and title block from partsheet.py."""
import copy
import math
from datetime import date
from xml.sax.saxutils import escape

import numpy as np
import shapely
from build123d import Box, Compound, GeomType, Pos
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

import partsheet as ps
import partviews

LIST_W, ROW_H, HEAD_H = 180.0, 6.0, 7.0
COLUMNS = (("pos", "Pos.", 10), ("qty", "Qty", 11), ("part", "Part", 55), ("number", "Number", 50), ("material", "Material", 32), ("mass", "Total kg", 22))
BALLOON, APART, OFF = 4.0, 10.5, 9.0      # radius, from one to the next, from the drawing
STYLES = ((1, 2.8), (-1, 2.8), (1, 1.7), (-1, 1.7), (1, 4.2), (-1, 4.2))  # hatching: which way it leans, mm between its lines
SMALLEST = 100.0                          # mm on paper: an assembly drawn smaller than this gets larger paper, if there is any
APART_H = 85.0                            # at least this much height for the items drawn apart
FASTENERS = ("screw", "nut", "washer")
CSS = ps.CSS.replace(".blender-mcp-title path {", """.blender-mcp-part-balloon path { stroke-width: 0.25; }
.blender-mcp-part-balloon path.a { fill: #000; stroke: none; }
.blender-mcp-part-balloon text { text-anchor: middle; }
.blender-mcp-parts-list path { stroke-width: 0.2; }
.blender-mcp-parts-list path.frame { stroke-width: 0.5; }
.blender-mcp-parts-list text { font-size: 2.8px; }
.blender-mcp-parts-list .label { font-size: 2.1px; fill: #555; }
.blender-mcp-title path {""", 1)


class Thing:
    """An item where it is: its shape, what part it is of, and the triangles of its skin."""

    def __init__(self, name, of, shape, axis=None, line=None, screw=False):
        self.name, self.of, self.shape, self.axis, self.line, self.screw = name, of, shape, axis, line, screw  # axis: a fastener's own middle line, through `line`

    def skin(self):
        if not hasattr(self, "_skin"):
            size = max(self.shape.bounding_box().size)
            at, faces = self.shape.tessellate(size / 800, 0.2)
            self._skin = np.array([tuple(p) for p in at], float)[np.array(faces, int)]
        return self._skin


# ---- lines the kernel gets wrong

class Sight:
    """What can be seen of a pile of items, asked with rays."""

    def __init__(self, things, view):
        stand, self.frame = view.stand, np.stack([view.right, view.up, view.stand])
        ends = [t.shape.bounding_box() for t in things]
        ends = np.array([[tuple(b.min), tuple(b.max)] for b in ends])
        self.size = float((ends[:, 1].max(0) - ends[:, 0].min(0)).max())
        corners = np.stack([ends[:, [a, b, c], [0, 1, 2]] for a in (0, 1) for b in (0, 1) for c in (0, 1)], 1) @ self.frame.T
        self.boxes, self.rays, self.way = np.concatenate([corners.min(1) - 1e-3, corners.max(1) + 1e-3], 1), [], gp_Dir(*map(float, stand))
        for t in things:
            self.rays.append(IntCurvesFace_ShapeIntersector())
            self.rays[-1].Load(t.shape.wrapped, 1e-6)
        side = self.frame[:2]
        # further out than aside, or both sides of an inner corner are in metal
        self.beside = [(side[0] * a + side[1] * b) * self.size * 5e-5 + np.asarray(stand) * self.size * 1.2e-4 for a, b in ((0.9, 0.5), (-0.5, 0.9), (-0.9, -0.5), (0.5, -0.9))]

    def free(self, p):
        """Is nothing between a point and the eye? Only items whose box the ray can meet are asked."""
        (x, y, z), b = self.frame @ p, self.boxes
        line = gp_Lin(gp_Pnt(*map(float, p)), self.way)
        for n in np.flatnonzero((b[:, 0] <= x) & (x <= b[:, 3]) & (b[:, 1] <= y) & (y <= b[:, 4]) & (z <= b[:, 5])):
            self.rays[n].Perform(line, 0.0, 4 * self.size)
            if self.rays[n].NbPnt():
                return False
        return True

    def edge(self, p):
        """Is an edge in sight at one of its points? Just beside it, on one side at least, nothing may be in the way."""
        return any(self.free(p + b) for b in self.beside)


def _edges(things, fine):
    """The points of every edge where two faces meet at an angle, so many that a straight line between two leaves the edge by less than `fine`."""
    out = []
    for t in things:
        faces = {}
        for f in t.shape.faces():
            for e in f.edges():
                faces.setdefault(e, []).append(f)
        for e, two in faces.items():
            if len(two) > 1 and not two[0].is_same(two[1]) and e.length > 1e-6:
                m = e.position_at(0.5)
                if abs(two[0].normal_at(m).dot(two[1].normal_at(m))) < 0.9986 or two[0].normal_at(m).dot(two[1].normal_at(m)) < 0:
                    n = 10 if e.geom_type == GeomType.LINE else 48
                    at = np.array([tuple(e.position_at(k / n)) for k in range(n + 1)])
                    off = np.linalg.norm(at[:-2] - 2 * at[1:-1] + at[2:], axis=1).max() / 8
                    if off > fine:
                        n = min(400, math.ceil(n * math.sqrt(off / fine)))
                        at = np.array([tuple(e.position_at(k / n)) for k in range(n + 1)])
                    out.append(at)
    return out


def mend(view, things):
    """Where items lie face to face the kernel loses lines and leaves stubs of hidden ones: edges without a line are looked at again, and so is every line.
    Now and then it also shows the far half of a round edge through the item it goes round."""
    sight = Sight(things, view)
    near = 2e-4 * sight.size
    edges = _edges(things, 5e-5 * sight.size)
    flat = [view.flat(e) for e in edges]
    ends = [(e[:-1], e[1:] - e[:-1], q[:-1], q[1:] - q[:-1]) for e, q in zip(edges, flat)]
    if not ends:
        return
    start, along, a, way = (np.concatenate(v) for v in zip(*ends))
    keep = []
    for line in view.shown:
        so_far = np.concatenate([[0], np.linalg.norm(np.diff(line, axis=0), axis=1).cumsum()])
        for part in (0.5,) if so_far[-1] < 0.02 * sight.size else (0.5, 0.2, 0.8):  # a line is taken out when it is hidden wherever one looks
            p = np.array([np.interp(part * so_far[-1], so_far, line[:, k]) for k in (0, 1)])
            t = np.clip(((p - a) * way).sum(1) / np.maximum((way * way).sum(1), 1e-18), 0, 1)
            on = np.flatnonzero(np.linalg.norm(p - (a + way * t[:, None]), axis=1) < near)
            if not len(on) or any(sight.edge(start[n] + along[n] * t[n]) for n in on):
                keep.append(line)
                break
    drawn = shapely.STRtree([shapely.LineString(q) for q in keep if len(q) > 1])
    middles = [(e[:-1] + e[1:]) / 2 for e in edges]
    there = drawn.query_nearest(shapely.points(np.concatenate([view.flat(m) for m in middles])), return_distance=True, all_matches=False)[1] < near
    at = 0
    for e, q, m in zip(edges, flat, middles):
        lost = ~there[at:at + len(m)]
        at += len(m)
        if not lost.any() or np.ptp(q, 0).max() < near:
            continue
        seen = [bool(ok) and sight.edge(p) for ok, p in zip(lost, m)]
        first = None
        for n, ok in enumerate(seen + [False]):
            if ok and first is None:
                first = n
            elif not ok and first is not None:
                keep.append(q[first:n + 1])
                first = None
    view.shown = keep


# ---- sections

def _boxes_meet(a, b):
    """BoundBox.overlaps says no when one box is inside the other: a nut within the length of its screw."""
    a, b = a.bounding_box(), b.bounding_box()
    return all(p < q for p, q in zip(tuple(a.min), tuple(b.max))) and all(p < q for p, q in zip(tuple(b.min), tuple(a.max)))


def cut_things(things, i, at, stand, whole):
    """(what is left of every item behind a cut, [(item, its cut faces)], items left whole)"""
    left, cut, kept = [], [], []
    for t in things:
        box = t.shape.bounding_box()
        lo, hi = tuple(box.min)[i], tuple(box.max)[i]
        near, far = ((hi - at) * stand[i], (lo - at) * stand[i])[::1 if stand[i] > 0 else -1]
        if far > -1e-6:
            continue  # in front of the cut
        if near < 1e-6:
            left.append(t)
            continue
        if t.name in whole or (t.axis is not None and abs(t.axis[i]) < 1e-6 and abs(t.line[i] - at) < 1e-3):
            left.append(t)
            kept.append(t)
            continue
        if any(f.geom_type == GeomType.PLANE and abs(tuple(f.center())[i] - at) < 1e-6 and abs(tuple(f.normal_at())[i]) > 1 - 1e-9 for f in t.shape.faces()):
            raise ValueError(f"{'xyz'[i]} = {at:g} runs along a flat face of {t.name}, so it isn't clear what is cut: move the section a little")
        size = 4 * max(box.size) + 10
        middle = np.array(tuple(box.center()))
        middle[i] = at - stand[i] * size / 2
        rest = t.shape & (Pos(*middle) * Box(size, size, size))
        solids = rest.solids() if rest is not None else []
        if not solids:
            continue
        for s in things if not t.screw else ():  # a screw fills its thread, in a nut too: it is drawn, not the hole
            if s.screw and s.name not in whole and _boxes_meet(s.shape, t.shape) and tuple(s.shape.bounding_box().min)[i] < at < tuple(s.shape.bounding_box().max)[i]:
                solids = [p for q in solids for p in (q - s.shape).solids()]
        piece = Thing(t.name, t.of, solids[0] if len(solids) == 1 else Compound(solids))
        left.append(piece)
        cut.append((piece, [f for f in piece.shape.faces() if f.geom_type == GeomType.PLANE and abs(tuple(f.center())[i] - at) < 1e-6 and abs(abs(tuple(f.normal_at())[i]) - 1) < 1e-6]))
    return left, cut, kept


def _ring(view, wire):
    return view.flat(np.concatenate([[tuple(e.position_at(k / 24)) for k in range(24)] if e.geom_type != GeomType.LINE else [tuple(e.position_at(0))] for e in wire.order_edges()]))


def section(things, s):
    i, at = "xyz".index(s["across"]), s.get("at_mm", 0)
    stand, right, up = partviews.SIDES[partviews.AS[s["across"]]]
    out = partviews.View(s["name"], f"{s['name']} – {s['name']}", stand, right, up, (i, at))
    unknown = set(s.get("whole", ())) - {t.name for t in things}
    if unknown:
        raise ValueError(f"section {s['name']}: there is no item {', '.join(sorted(unknown))}")
    try:
        left, cut, kept = cut_things(things, i, at, stand, set(s.get("whole", ())))
    except ValueError as exc:
        raise ValueError(f"section {s['name']}: {exc}") from exc
    if not cut:
        raise ValueError(f"section {s['name']}: {s['across']} = {at:g} doesn't cut anything")
    out.shown, _ = partviews._seen(Compound([t.shape for t in left]), stand, up, (0, 0, 0))
    mend(out, left)
    over = [shapely.union_all([p for p in shapely.polygons(out.flat(t.skin())) if p.area > 1e-9]) for t in kept]  # these stand in front of the cut
    out.things, out.areas = left, []
    for t, faces in cut:
        area = shapely.union_all([shapely.make_valid(shapely.Polygon(_ring(out, f.outer_wire()), [_ring(out, w) for w in f.inner_wires()])) for f in faces]) if faces else shapely.Polygon()
        for o in over:
            area = area.difference(o)
        if area.area > 1e-6:
            out.areas.append((t.of, area))
    return out


def styles(sections):
    """{part: how it is hatched}: parts that touch in a section are hatched differently."""
    near, out = {}, {}
    for v in sections:
        for k, (a, p) in enumerate(v.areas):
            for b, q in v.areas[k + 1:]:
                if a != b and p.distance(q) < 0.5:
                    near.setdefault(a, set()).add(b)
                    near.setdefault(b, set()).add(a)
    for of in dict.fromkeys(a for v in sections for a, _ in v.areas):
        used = [out[b] for b in near.get(of, ()) if b in out]
        out[of] = min(range(len(STYLES)), key=lambda n: (used.count(n), n))
    return out


def hatch(part, area, style):
    lean, step = STYLES[style]
    area = shapely.transform(area, lambda p: part.put(p))
    x0, y0, x1, y1 = area.bounds
    up = step * math.sqrt(2)
    lo, hi = (y0 - x1, y1 - x0) if lean > 0 else (y0 + x0, y1 + x1)
    lines = [[(x0 - 1, lean * (x0 - 1) + c), (x1 + 1, lean * (x1 + 1) + c)] for c in np.arange(math.floor(lo / up) * up, hi + 1, up)]
    lines = shapely.intersection(shapely.MultiLineString(lines), area)
    return [ps.d(g.coords) for g in getattr(lines, "geoms", [lines]) if g.geom_type == "LineString" and g.length > 0.3]


# ---- the items drawn apart

def _travel(points, way, there, gap, holes=True):
    """How far these points must go along a way to be clear of every triangle that stands in it. there: [triangles (n, 3, 3)], holes: and out of what stands around them"""
    way = np.asarray(way, float)
    side = np.linalg.svd(way[None])[2][1:]
    mine, low, blocks = shapely.MultiPoint(points @ side.T).convex_hull, (points @ way).min(), []
    x0, y0, x1, y1 = mine.bounds
    for other in there:
        flat, high = other @ side.T, (other @ way).max(axis=1)
        ahead = high > low - 1e-6
        near = ahead & (flat.max(axis=1) > (x0, y0)).all(axis=1) & (flat.min(axis=1) < (x1, y1)).all(axis=1)
        hit = near.copy()
        hit[near] = shapely.area(shapely.intersection(shapely.convex_hull(shapely.multipoints(flat[near])), mine)) > 1e-6
        if hit.any():
            blocks.append(high[hit].max())
        elif holes and ahead.any() and shapely.MultiPoint(flat[ahead].reshape(-1, 2)).convex_hull.contains(mine.centroid):
            blocks.append(high[ahead].max())  # in a hole of it: out of that too, or nobody sees it
    return max(blocks) - low + gap if blocks and max(blocks) > low - 1e-6 else 0.0


def apart(things, ways, more=None):
    """{item: how far it is moved}: each away from what it sits on, clear of everything in its way. ways: {item: (the item it sits on, the way it comes off) or None}, more: {part: mm further}"""
    moved, there = {}, []
    size = max(Compound([t.shape for t in things]).bounding_box().size)
    gap = 0.06 * size
    for t in things:
        on, way = ways.get(t.name) or (None, None)
        move = np.array(moved.get(on, (0, 0, 0)), float)
        points = t.skin().reshape(-1, 3)
        if way is not None:
            far = _travel(points + move, way, there, gap)
            others = [skin for name, skin in zip(moved, there) if name != on]
            if _travel(points + move, way, others, gap, holes=False) > 0.3 * size:  # something else stands there: lifted out sideways, if that is shorter
                on_it = next(x for x in things if x.name == on).skin().reshape(-1, 3) + move
                others = [(max(_travel(points + move, o, there, gap), (on_it @ o).max() - ((points + move) @ o).min() + gap), n, o) for n, o in enumerate(np.array([(0, 0, 1), (0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)], float)) if abs(np.dot(o, way)) < 0.5]
                far, _, way = min([(far, -1, way), *others])
            move = move + np.asarray(way, float) * (far + (more or {}).get(t.of, 0))
        moved[t.name] = move
        there.append(t.skin() + move)
    return {k: [round(float(x), 4) for x in v] for k, v in moved.items()}


def in_sight(things, ways, first_angle):
    """apart(), with parts that nobody can see that way (nuts under a plate) moved further out until they show."""
    look, size, more = partviews.aslant(first_angle), max(Compound([t.shape for t in things]).bounding_box().size), {}
    first = moved = apart(things, ways)
    for _ in range(8):
        gone = [copy.copy(t) for t in things]
        for t in gone:
            t._skin = t.skin() + moved[t.name]
        wide = np.ptp(np.concatenate([look.flat(t.skin().reshape(-1, 3)) for t in gone]), 0)
        front, _ = who(gone, look, 3 * min(LIST_W / wide[0], 100 / wide[1]))
        lost = [of for of in dict.fromkeys(t.of for t in things) if _inner(np.isin(front, [n for n, t in enumerate(things) if t.of == of]), 3).max() < 3]
        if not lost:
            return moved
        more = {**more, **{of: more.get(of, 0) + 0.12 * size for of in lost}}
        moved = apart(things, ways, more)
    return first  # further away doesn't help


def trails(things, moved, ways, free):
    """Thin lines along which the items come off, from where they are drawn to where they belong, where nothing stands in front of them: [(a, b)] in the model."""
    by, out = {t.name: t for t in things}, []
    for t in things:
        on = (ways.get(t.name) or (None,))[0]
        if on is None:
            continue
        way = np.asarray(moved[t.name], float) - moved[on]
        if np.linalg.norm(way) < 1e-6:
            continue
        way /= np.linalg.norm(way)
        mine, theirs = t.skin().reshape(-1, 3) + moved[t.name], by[on].skin().reshape(-1, 3) + moved[on]
        box = t.shape.bounding_box()
        middle = (np.array(tuple(box.min)) + np.array(tuple(box.max))) / 2 + moved[t.name]
        a, b = middle + way * ((mine @ way).min() - middle @ way), middle + way * ((theirs @ way).max() - middle @ way)
        if (a - b) @ way < 0.5 and np.linalg.norm(a - b) > 0.5:  # lifted out sideways: to where it belongs
            b = middle - (np.asarray(moved[t.name], float) - moved[on])
        if (a - b) @ way > 0.5:
            points = b + (a - b) * np.linspace(0, 1, 61)[:, None]
            start = None
            for k, ok in enumerate([free(p) for p in points] + [False]):
                if ok and start is None:
                    start = k
                elif not ok and start is not None:
                    if k - start > 2:
                        out.append((points[start], points[k - 1]))
                    start = None
    return out


# ---- numbers on the items

def who(things, view, px):
    """(which item is in front at every pixel or -1, the point of the view at pixel 0, 0): px pixels to a mm of the part."""
    tri = np.concatenate([t.skin() for t in things])
    of = np.repeat(np.arange(len(things)), [len(t.skin()) for t in things])
    flat, deep = view.flat(tri), tri @ view.stand
    lo, hi = flat.reshape(-1, 2).min(0) - 2 / px, flat.reshape(-1, 2).max(0) + 2 / px
    w, h = np.ceil((hi - lo) * px).astype(int) + 1
    near, out = np.full((h, w), -np.inf), np.full((h, w), -1)
    q = (flat - lo) * px
    for (a, b, c), z, k in zip(q, deep, of):
        whole = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(whole) < 1e-9:
            continue
        x0, x1 = int(min(a[0], b[0], c[0])), int(max(a[0], b[0], c[0])) + 1
        y0, y1 = int(min(a[1], b[1], c[1])), int(max(a[1], b[1], c[1])) + 1
        x, y = np.arange(x0, x1 + 1), np.arange(y0, y1 + 1)[:, None]
        v = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / whole
        t = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / whole
        d = z[0] + v * (z[1] - z[0]) + t * (z[2] - z[0])
        spot = near[y0:y1 + 1, x0:x1 + 1]
        seen = ((v >= -1e-9) & (t >= -1e-9) & (v + t <= 1 + 1e-9))[:spot.shape[0], :spot.shape[1]] & (d[:spot.shape[0], :spot.shape[1]] > spot)
        spot[seen] = d[:spot.shape[0], :spot.shape[1]][seen]
        out[y0:y1 + 1, x0:x1 + 1][seen] = k
    return out, lo


def _inner(mask, most):
    """How many pixels every pixel of a mask is from its edge, up to `most`."""
    out, now = mask.astype(int), mask.copy()
    for _ in range(most - 1):
        now = now & np.roll(now, 1, 0) & np.roll(now, -1, 0) & np.roll(now, 1, 1) & np.roll(now, -1, 1)
        if not now.any():
            break
        out += now
    return out


def tips(things, view, k):
    """{part: points on paper (y down) where it can be pointed at}, the best first: well inside what can be seen of one of its items."""
    px = min(4 * k, 1400 / max(np.ptp(np.concatenate([view.flat(t.skin().reshape(-1, 3)) for t in things]), 0)))
    front, lo = who(things, view, px)
    out = {}
    for of in dict.fromkeys(t.of for t in things):
        mask = np.isin(front, [n for n, t in enumerate(things) if t.of == of])
        deep = _inner(mask, 6)
        if deep.max() < 2:
            continue
        ys, xs = np.nonzero(deep >= min(deep.max(), 5))
        out[of] = (np.stack([xs, ys], 1) / px + lo) * [k, -k]
    return out


def balloons(box, spots, numbers):
    """A number for every part, in a column to the left or right of the drawing: [(number, part, tip, middle of the balloon)]. box: what they stand clear of."""
    x0, y0, x1, y1 = box
    want, sides = [], {-1: [], 1: []}
    for of, points in spots.items():
        for side, x in ((-1, x0), (1, x1)):
            far = np.abs(points[:, 0] - x)
            want.append((far.min(), of, side, points[far.argmin()]))
    most, done = max(math.ceil(len(spots) / 2), int((y1 - y0) / APART) - 1), set()
    for _, of, side, tip in sorted(want, key=lambda w: w[0]):
        if of not in done and len(sides[side]) < most:
            done.add(of)
            sides[side].append((of, tip))
    out = []
    for side, those in sides.items():
        those.sort(key=lambda t: t[1][1])
        ys = [t[1][1] for t in those]
        for _ in range(200):  # push them apart, evenly to both sides
            for n in range(len(ys) - 1):
                short = APART - (ys[n + 1] - ys[n])
                if short > 1e-6:
                    ys[n], ys[n + 1] = ys[n] - short / 2, ys[n + 1] + short / 2
        x = x0 - OFF if side < 0 else x1 + OFF
        for _ in range(len(those)):  # two pointers that cross change places
            for a in range(len(those)):
                for b in range(a + 1, len(those)):
                    if shapely.LineString([(x, ys[a]), those[a][1]]).intersects(shapely.LineString([(x, ys[b]), those[b][1]])):
                        those[a], those[b] = those[b], those[a]
        out += [(numbers[of], of, tip, np.array([x, y])) for (of, tip), y in zip(those, ys)]
    return out


def _balloon(number, of, tip, at):
    way = (tip - at) / np.linalg.norm(tip - at)
    turn = np.linspace(0, 2 * math.pi, 41)[:-1]
    ring = lambda c, r: ps.d(np.stack([c[0] + r * np.cos(turn), c[1] + r * np.sin(turn)], 1), True)  # noqa: E731
    return (f'<g class="blender-mcp-part-balloon" data-pos="{number}"><path d="{ps.d([at + way * BALLOON, tip])}"/><path class="a" d="{ring(tip, 0.6)}"/><path d="{ring(at, BALLOON)}"/>'
            f'<text x="{at[0]:.3f}" y="{at[1] + 1.25:.3f}">{number}</text></g>')


# ---- the parts list

def table(rows, right, bottom):
    """The parts list, its lowest line (the headings) just above the title block. Returns (markup, its top)."""
    left, top = right - LIST_W, bottom - HEAD_H - ROW_H * len(rows)
    out = [f'<path class="frame" d="{ps.d([(left, top), (right, top), (right, bottom), (left, bottom)], True)}"/>', f'<path class="frame" d="{ps.d([(left, bottom - HEAD_H), (right, bottom - HEAD_H)])}"/>']
    x = left
    for n, (_, label, w) in enumerate(COLUMNS):
        if n:
            out.append(f'<path d="{ps.d([(x, top), (x, bottom)])}"/>')
        out.append(f'<text class="label" x="{x + 1.5:.2f}" y="{bottom - 2.4:.2f}">{label}</text>')
        x += w
    for n, row in enumerate(rows):
        y, x, cells = bottom - HEAD_H - ROW_H * (n + 1), left, []
        if n:
            out.append(f'<path d="{ps.d([(left, y + ROW_H), (right, y + ROW_H)])}"/>')
        for key, _, w in COLUMNS:
            value = str(row[key])
            size = min(2.8, (w - 3) / max(ps.EACH * len(value), 1e-9))
            if value:
                cells.append(f'<text data-col="{key}" style="font-size: {size:.2f}px" x="{x + 1.5:.2f}" y="{y + 4.1:.2f}">{escape(value)}</text>')
            x += w
        out.append(f'<g class="blender-mcp-parts-row" data-pos="{row["pos"]}">{"".join(cells)}</g>')
    return f'<g class="blender-mcp-parts-list">{"".join(out)}</g>', top


# ---- the sheet

def said(v):
    return f"{round(v, 2) + 0.0:g}"


def _views(things, spec):
    whole = Compound([t.shape for t in things])
    out = [section(things, s) for s in spec.get("sections", [])]
    for n in spec.get("views", ["front", "top"]):
        out.append(partviews.view(whole, n))
        out[-1].things = things
        mend(out[-1], things)
    return whole, out


def _draw(views, box, k, spec, numbers):
    """The views at a scale: {name: Part}, sizes on them, and the balloons when nothing is drawn apart."""
    parts = {v.name: ps.Part(v, k) for v in views}
    for p in parts.values():
        p.cut_ends, p.sections, p.items = [], [], []
    for s in (v for v in views if v.cut):
        on = next((p for p in parts.values() if not p.view.cut and p.view.axis(s.cut[0]) is not None), None)
        if on:
            on.sections.append(s)
            on.cut_ends += [(on.view.axis(s.cut[0]), side) for side in (-1, 1)]
    for i in range(3):  # each overall size once, on a view that shows all of the assembly before a section
        fit = sorted((p for p in parts.values() if p.view.axis(i) is not None), key=lambda p: (bool(p.view.cut), p.view.axis(i) == 1 and i != 2))
        if fit:
            fit[0].items.append({"kind": "linear", "i": i, "a": box[0][i], "b": box[1][i], "said": [said(box[1][i] - box[0][i])], "side": 1 if fit[0].view.axis(i) == 0 else -1})
    look = styles([v for v in views if v.cut])
    for p in parts.values():
        ps.dimension(p, p.items)
        for s in p.sections:
            ps._cut_line(p, s)
        p.hatch = [(of, hatch(p, area, look[of])) for of, area in p.view.areas] if p.view.cut else []
        box_ = p.all()
        if p.view.cut:
            x, y = (p.box[0] + p.box[2]) / 2, box_[1] - 4
            p.names.append(f'<text x="{x:.3f}" y="{y:.3f}">{escape(p.view.title)}</text>')
            p.taken.append((x - 9, y - 4, x + 9, y + 1))
        p.balloons = []
    if not spec.get("exploded", True):
        left, found = dict(numbers), {}
        for p in parts.values():  # sections come first: they show most
            there = {of: t for of, t in tips(p.view.things, p.view, k).items() if of in left}
            for of in there:
                left.pop(of)
            found[p.view.name] = there
        if left:
            raise ValueError(f"{', '.join(left)}: it can't be seen in any view, so its number has no place: add a section through it, or leave exploded on")
        for p in parts.values():
            for b in balloons(p.all(), found[p.view.name], numbers) if found[p.view.name] else ():
                p.balloons.append(_balloon(*b))
                p.taken.append((*(b[3] - BALLOON), *(b[3] + BALLOON)))
    return parts


def sheet(things, ways, rows, job, mass):
    """(the sheet as SVG text, {"scale", "paper", "views", "exploded"}). Raises ValueError with what the job must change."""
    spec = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    whole, views = _views(things, spec)
    b = whole.bounding_box()
    box, numbers = (np.array(tuple(b.min)), np.array(tuple(b.max))), {r["part"]: r["pos"] for r in rows}
    first_angle = spec.get("projection", "first") == "first"
    moved, look = {}, None
    if spec.get("exploded", True):
        moved = in_sight(things, ways, first_angle)
        gone = [Thing(t.name, t.of, Pos(*moved[t.name]) * t.shape) for t in things]
        every = Compound([t.shape for t in gone])
        look = partviews.picture(every, first_angle)
        mend(look, gone)
        look.things, look.trails = gone, trails(things, moved, ways, Sight(gone, look).free)
    longest = max(max(hi - lo) for lo, hi in (v.box() for v in views))
    papers = [spec["paper"]] if spec.get("paper") else ["A3", "A2", "A1", "A0"]
    wanted = None
    if spec.get("scale"):
        p, q = (float(v) for v in spec["scale"].split(":"))
        wanted = [p / q]
    made = {}
    for paper in papers:
        pw, ph = ps.PAPER[paper]
        right = pw - ps.BORDER
        room = right - LIST_W - ps.GAP - ps.BORDER - ps.PAD, ph - 2 * (ps.BORDER + ps.PAD)
        high = ph - 2 * ps.BORDER - ps.TITLE_H - HEAD_H - ROW_H * len(rows) - 2 * ps.PAD
        if high < (APART_H if look else 0):
            continue
        for k in wanted or ps.SCALES:
            if k * longest > max(room) or (not wanted and k * longest < SMALLEST and paper != papers[-1]):
                continue
            if k not in made:
                parts = _draw(views, box, k, spec, numbers)
                made[k] = (parts, *ps._fit(parts, first_angle, None))
            if made[k][2] <= room[0] and made[k][3] <= room[1]:
                return _svg(job, spec, made[k], k, paper, room, look, high, rows, numbers, mass, first_angle), {
                    "scale": ps.said_scale(k), "paper": paper, "views": [v.name for v in views], "exploded": moved}
    raise ValueError(f"the drawing doesn't fit {papers[-1]}" + (f" at {spec['scale']}" if wanted else "") + ": use larger paper, a smaller scale or fewer views")


def _svg(job, spec, made, k, paper, room, look, high, rows, numbers, mass, first_angle):
    parts, spots, w, h, _ = made
    pw, ph = ps.PAPER[paper]
    right = pw - ps.BORDER
    dx, dy = ps.BORDER + ps.PAD + (room[0] - w) / 2, ps.BORDER + ps.PAD + (room[1] - h) / 2
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns" width="{pw:.3f}mm" height="{ph:.3f}mm" viewBox="0 0 {pw} {ph}"><style><![CDATA[{CSS}]]></style>'
           f'<rect x="0" y="0" width="{pw}" height="{ph}" fill="#fff"/>'
           f'<g class="projection" ifc:plane="[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]" ifc:matrix3="[[{1000 * k},0,0],[0,{1000 * k},{ph}],[0,0,1]]">']
    paths = lambda those, extra="": "".join(f'<path{extra} d="{q if isinstance(q, str) else ps.d(q)}"/>' for q in those)  # noqa: E731
    for name, p in parts.items():
        x, y = spots[name][0] + dx, spots[name][1] + dy
        out.append(f'<g class="blender-mcp-part-view" data-view="{escape(name)}" data-at="{x:.4f} {y:.4f}">')
        out += [f'<g class="blender-mcp-part-hatch" data-part="{escape(of)}">{ps._moved(paths(those), x, y)}</g>' for of, those in p.hatch if those]
        for cls, inner in (("lines", paths(p.lines)), ("cut", "".join(p.cuts)), ("dims", "".join(p.dims)), ("names", "".join(p.names)), ("balloons", "".join(p.balloons))):
            if inner:
                out.append(f'<g class="blender-mcp-part-{cls}">{ps._moved(inner, x, y)}</g>')
        out.append("</g>")
    if look:
        lo, hi = look.box()
        x0, y0 = right - LIST_W + 2 * (BALLOON + OFF) / 2 + 3, ps.BORDER + ps.PAD
        wide, tall = LIST_W - 2 * (BALLOON + OFF) - 6, high - 6
        small = min(wide / (hi - lo)[0], tall / (hi - lo)[1])
        at = np.array([x0 + wide / 2, y0 + tall / 2])
        m = (lo + hi) / 2
        put = lambda p: (np.asarray(p, float) - m) * [small, -small] + at  # noqa: E731
        edge = [*(np.array([lo[0] - m[0], m[1] - hi[1]]) * small + at), *(np.array([hi[0] - m[0], m[1] - lo[1]]) * small + at)]
        spots_ = {of: t + [-m[0] * small, m[1] * small] + at for of, t in tips(look.things, look, small).items()}
        lost = [of for of in numbers if of not in spots_]
        if lost:
            raise ValueError(f"{', '.join(lost)}: too small to point at on {paper}: use larger paper")
        out.append(f'<g class="blender-mcp-part-exploded" data-k="{small:.8f}" data-at="{at[0] - m[0] * small:.5f} {at[1] + m[1] * small:.5f}">'
                   f'<g class="blender-mcp-part-lines">{paths([put(p) for p in look.shown], " style=" + chr(34) + "stroke-width:0.3" + chr(34))}</g>'
                   f'<g class="blender-mcp-part-centre">{paths([[put(look.flat(a)), put(look.flat(b))] for a, b in look.trails])}</g>'
                   f'<g class="blender-mcp-part-balloons">{"".join(_balloon(*b) for b in balloons(edge, spots_, numbers))}</g></g>')
    out.append("</g>")
    out.append(table(rows, right, ph - ps.BORDER - ps.TITLE_H)[0])
    top = job["assembly"]
    fields = {"part": top["name"], "number": top.get("number", ""), "material": "see the parts list", "mass": f"{mass:.3g} kg" if mass else "", "scale": ps.said_scale(k), "sheet": "1 of 1",
              "date": date.today().isoformat(), **(spec.get("title_block") or {})}
    out.append(f'<g class="blender-mcp-title">{ps._title(ps.BORDER, ps.BORDER, right, ph - ps.BORDER, fields, first_angle)}</g>')
    return "".join(out) + "</svg>"
