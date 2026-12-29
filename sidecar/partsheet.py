"""The drawing of a part: its views in first or third angle projection, sections, and every size that partsizes.py chose, on a standard sheet as SVG (1 unit = 1 mm
of paper). Sizes stand in rows outside the views, short ones nearest; notes for holes and rounded edges look for free room round their view."""
import math
import re
from datetime import date
from xml.sax.saxutils import escape

import numpy as np
import shapely

import partsizes
import partviews

PAPER = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841)}  # ISO 216, landscape, mm
SCALES = (50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100)  # ISO 5455
BORDER, PAD, TITLE_H, TITLE_W = 10.0, 6.0, 32.0, 180.0
WORDS, EACH, ROW = 3.5, 0.56, 4.4  # font size (2.5 mm capitals), how wide a letter is for its size, from line to line
FIRST, STEP = 10.0, 7.5  # the first row of sizes from the view, and from row to row
ARROW, HALF = 3.0, 0.5
GAP = 12.0  # between views
SMALLEST = 55.0  # mm on paper: a part drawn smaller than this gets larger paper, if there is any
CSS = """
text { font-family: Arial, Helvetica, sans-serif; font-size: 3.5px; fill: #000; }
path { fill: none; stroke: #000; stroke-linecap: round; stroke-linejoin: round; }
.blender-mcp-part-lines path { stroke-width: 0.5; }
.blender-mcp-part-hidden path { stroke-width: 0.25; stroke-dasharray: 2.4 1.1; stroke-linecap: butt; }
.blender-mcp-part-centre path { stroke-width: 0.18; stroke-dasharray: 7 1.2 1 1.2; stroke-linecap: butt; }
.blender-mcp-part-hatch path, .blender-mcp-part-thread path { stroke-width: 0.18; }
.blender-mcp-part-dims path, .blender-mcp-part-notes path { stroke-width: 0.18; }
.blender-mcp-part-dims path.a, .blender-mcp-part-notes path.a, .blender-mcp-part-cut path.a { fill: #000; stroke: none; }
.blender-mcp-part-dims text { text-anchor: middle; }
.blender-mcp-part-cut path { stroke-width: 0.7; stroke-linecap: butt; }
.blender-mcp-part-cut path.thin { stroke-width: 0.18; stroke-dasharray: 7 1.2 1 1.2; }
.blender-mcp-part-cut text, .blender-mcp-part-names text { font-size: 5px; text-anchor: middle; }
.blender-mcp-title path { stroke-width: 0.2; }
.blender-mcp-title path.frame { stroke-width: 0.5; }
.blender-mcp-title .label { font-size: 1.8px; fill: #555; }
.blender-mcp-note { font-size: 2.5px; }
"""


def wide(words, size=WORDS):
    return EACH * size * len(words)


def d(points, close=False):
    return "M" + " L".join(f"{x:.3f},{y:.3f}" for x, y in points) + (" Z" if close else "")


def arrow(tip, way):
    """A filled arrowhead whose tip is at `tip`, pointing along `way`."""
    tip, way = np.array(tip, float), np.array(way, float) / np.linalg.norm(way)
    side = np.array([-way[1], way[0]]) * HALF
    return f'<path class="a" d="{d([tip, tip - way * ARROW + side, tip - way * ARROW - side], True)}"/>'


class Part:
    """One view on paper, its middle (the model's 0, 0, 0) at 0, 0: x to the right, y down. Holds what is drawn and where there is no room any more."""

    def __init__(self, view, scale):
        self.view, self.k = view, scale
        self.dims, self.notes, self.centres, self.cuts, self.names = [], [], [], [], []
        self.lines = [self.put(p) for p in view.shown]
        lo, hi = view.box()
        self.box = [lo[0] * scale, -hi[1] * scale, hi[0] * scale, -lo[1] * scale]  # of the part itself
        self.taken = []  # boxes of words
        self.strokes = [shapely.LineString(p) for p in self.lines if len(p) > 1 and np.ptp(p, 0).max() > 1e-6]

    def put(self, p):
        return np.asarray(p, float) * [self.k, -self.k]

    def all(self):
        """The box of everything drawn so far."""
        out = np.array(self.box, float)
        for b in [*self.taken, *(s.bounds for s in self.strokes)]:
            out = np.array([min(out[0], b[0]), min(out[1], b[1]), max(out[2], b[2]), max(out[3], b[3])])
        return out


# ---- sizes in rows

def _where(part, across, at, toward):
    """How far the part reaches at this place, on the side the size stands on: where its thin line starts."""
    best = None
    for p in part.lines:
        a, b = p[:-1], p[1:]
        near = [q[1 - across] for q in p if abs(q[across] - at) < 0.02 * max(part.k, 0.05) + 1e-3]
        lo, hi = np.minimum(a[:, across], b[:, across]), np.maximum(a[:, across], b[:, across])
        for i in np.flatnonzero((lo < at - 1e-3) & (hi > at + 1e-3)) if not near and len(p) > 2 else ():
            t = (at - a[i, across]) / (b[i, across] - a[i, across])
            near.append(a[i, 1 - across] + t * (b[i, 1 - across] - a[i, 1 - across]))
        for v in near:
            best = v if best is None or (v - best) * toward > 0 else best
    return best


def rows(part, items):
    """The sizes of one side: [(row, item)], short ones nearest the part, none over another. Each number stands clear of the thin lines that run past it: between
    its own arrows, or beside them on the longer line."""
    out = []
    for item in sorted(items, key=lambda i: i["to"] - i["from"]):
        a, b, words = item["from"], item["to"], max(map(wide, item["said"])) + 1.5
        item["arrows_in"] = b - a >= 2 * ARROW + 1
        lo, hi = (a, b) if item["arrows_in"] else (a - ARROW - 2, b + ARROW + 2)
        row = 0
        while True:
            there = [o for r, o in out if r == row]
            # what is further out than this row sends its thin lines through it; what isn't placed yet may be
            lines = sorted({v for o in items if o is not item and not any(o is p and r < row for r, p in out) for v in (o["from"], o["to"])})
            cuts = [a, *(v for v in lines if a + 0.3 < v < b - 0.3), b]
            fits = [(abs(min(max((a + b) / 2, p + words / 2), q - words / 2) - (a + b) / 2), min(max((a + b) / 2, p + words / 2), q - words / 2)) for p, q in zip(cuts, cuts[1:]) if q - p >= words]
            spots = [(min(fits)[1], lo, hi)] if fits else []
            right, left = [hi + 0.5, *(v + 0.3 for v in lines if v > hi + 0.2)], [lo - 0.5, *(v - 0.3 for v in lines[::-1] if v < lo - 0.2)]
            for p, q in zip(right, [v - 0.6 for v in right[1:]] + [math.inf]):
                if q - p >= words:
                    spots.append((p + words / 2, lo, p + words))
                    break
            for p, q in zip(left, [v + 0.6 for v in left[1:]] + [-math.inf]):
                if p - q >= words:
                    spots.append((p - words / 2, p - words, hi))
                    break
            free = [s for s in spots if all(s[2] + 1 < o["room"][0] or o["room"][1] + 1 < s[1] for o in there)]
            if free:
                break
            row += 1
        item["words_at"], *room = free[0]
        item["room"] = tuple(room)
        out.append((row, item))
    return out


def _size(part, item, across, line):
    """Draw one size whose line lies at `line` on the other axis (0: it runs across, 1: it runs up)."""
    pt = lambda along, off: (along, off) if across == 0 else (off, along)  # noqa: E731
    toward = 1 if line > (part.box[1 - across] + part.box[3 - across]) / 2 else -1
    out, a, b = [], item["from"], item["to"]
    for at, start in ((a, item["starts"][0]), (b, item["starts"][1])):
        out.append(f'<path class="w" d="{d([pt(at, start + toward * 1.0), pt(at, line + toward * 1.8)])}"/>')
        part.strokes.append(shapely.LineString([pt(at, start), pt(at, line + toward * 1.8)]))
    (lo, hi), middle, words = item["room"], item["words_at"], max(map(wide, item["said"]))
    out.append(f'<path class="l" d="{d([pt(lo, line), pt(hi, line)])}"/>')
    out += [arrow(pt(a, line), pt(-1, 0) if item["arrows_in"] else pt(1, 0)), arrow(pt(b, line), pt(1, 0) if item["arrows_in"] else pt(-1, 0))]
    part.strokes.append(shapely.LineString([pt(lo, line), pt(hi, line)]))
    said = " ".join(item["said"])
    if across == 0:
        out.append(f'<text x="{middle:.3f}" y="{line - 1:.3f}">{escape(said)}</text>')
        part.taken.append((middle - words / 2, line - 1 - 0.75 * WORDS, middle + words / 2, line - 0.6))
    else:
        out.append(f'<text x="{line - 1:.3f}" y="{middle:.3f}" transform="rotate(-90 {line - 1:.3f} {middle:.3f})">{escape(said)}</text>')
        part.taken.append((line - 1 - 0.75 * WORDS, middle - words / 2, line - 0.6, middle + words / 2))
    part.dims.append(f'<g class="blender-mcp-part-dim">{"".join(out)}</g>')


def dimension(part, items):
    """Put a view's straight sizes in rows round it. items: {"axis" index, "a", "b" in the model, "said", ...}"""
    sides = {}
    for item in items:
        across = part.view.axis(item["i"])
        ends = sorted((item[k] * part.view.way(item["i"]) * (part.k if across == 0 else -part.k) for k in "ab"))
        item["from"], item["to"] = ends
        sides.setdefault((across, item["side"]), []).append(item)
    for (across, side), those in sorted(sides.items()):
        edge = part.box[3 - across] if side > 0 else part.box[1 - across]
        first = FIRST + (8 if any(c[0] == across and c[1] == side for c in part.cut_ends) else 0)
        for item in those:
            item["starts"] = []
            for at, model in zip((item["from"], item["to"]), sorted((item["a"], item["b"]), key=lambda v: v * part.view.way(item["i"]) * (1 if across == 0 else -1))):
                hit = item["spot"](model) if item.get("spot") else None
                start = hit if hit is not None else _where(part, across, at, side)
                item["starts"].append(start if start is not None else edge)
        for row, item in rows(part, those):
            _size(part, item, across, edge + side * (first + STEP * row))


# ---- notes with a pointer

def note(part, tips, said, home):
    """A note whose pointer touches the part at one of `tips` [(point on paper, the way out of the material there)], where there is room for it."""
    w, h = max(map(wide, said)) + 1, ROW * len(said)
    ink = shapely.STRtree(part.strokes)
    words = [shapely.box(*b).buffer(0.8) for b in part.taken]
    best = None
    for tip, out_way in tips:
        tip = np.asarray(tip, float)
        for turn in range(0, 360, 15):
            way = np.array([math.cos(math.radians(turn)), math.sin(math.radians(turn))])
            if abs(way[0]) < 0.2 or abs(way[1]) < 0.1 or (out_way is not None and way @ out_way < 0.5):
                continue
            for long in (8, 11, 15, 20, 26, 33, 41, 50, 60, 72, 86):
                knee = tip + way * long
                side = 1 if way[0] > 0 else -1
                box = (knee[0] + (3 if side > 0 else -3 - w), knee[1] - 0.72 * WORDS / 2 - 0.6, knee[0] + (3 + w if side > 0 else -3), knee[1] - 0.72 * WORDS / 2 - 0.6 + h)
                area = shapely.box(box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 0.5)
                line = shapely.LineString([tip + way * 0.2, knee, knee + [3 * side, 0]])
                if len(ink.query(area, "intersects")) or any(area.intersects(o) or line.intersects(o) for o in words):
                    continue
                cost = long + 6 * len(ink.query(line, "intersects")) + (0 if home is None else 0.15 * math.dist(knee, home))
                if best is None or cost < best[0]:
                    best = (cost, tip, way, knee, side, box)
    if best is None:
        return False
    _, tip, way, knee, side, box = best
    x = box[0] + 0.3
    out = [f'<path class="l" d="{d([tip, knee, knee + [3 * side, 0]])}"/>', arrow(tip, -way)]
    out += [f'<text x="{x:.3f}" y="{box[1] + 0.6 + 0.72 * WORDS + ROW * i:.3f}">{escape(s)}</text>' for i, s in enumerate(said)]
    part.notes.append(f'<g class="blender-mcp-part-note">{"".join(out)}</g>')
    part.taken.append(box)
    part.strokes.append(shapely.LineString([tip, knee, knee + [3 * side, 0]]))
    return True


# ---- which view shows what

def _choose(views, items, known):
    """Give every size the view that shows it best: {view name: [("dim" or "note", item)]}"""
    out = {v.name: [] for v in views}
    sections = [v for v in views if v.cut]
    for item in items:
        kind = item["kind"]
        if kind == "linear":
            i = "xyz".index(item["axis"])
            fit = [v for v in views if v.axis(i) is not None]
            look = [v for v in fit if item["look"] is not None and v.axis(item["look"]) is None and not v.cut] or [v for v in fit if item["look"] is not None and v.axis(item["look"]) is None]
            pick = look or [v for v in sections if v in fit] or fit
            if not pick:
                raise ValueError(f"no view shows the {item['axis']} axis: add one to `views`")
            out[pick[0].name].append(("dim", {**item, "i": i}))
        elif kind in ("diameter", "hole"):
            i = "xyz".index(item["axis"])
            along = [v for v in sections if v.axis(i) is not None and len(item["at"]) == 1 and abs(item["at"][0][v.cut[0]] - v.cut[1]) < 1e-3]
            plain = [v for v in views if not v.cut and v.axis(i) is not None and not item.get("hollow", True) and len(item["at"]) == 1]
            end_on = sorted((v for v in views if v.axis(i) is None), key=lambda v: (bool(v.cut), kind == "hole" and v.stand[i] * (1 if item["into"] == "-" else -1) < 0))
            if (kind == "diameter" and (along or plain)) or (kind == "hole" and along and "counterbore" not in str(item["said"]) and not end_on):
                v = (along or plain)[0]
                j = next(k for k in range(3) if k != i and v.axis(k) is not None)
                c, r = item["at"][0][j], item["d"] / 2
                out[v.name].append(("dim", {**item, "i": j, "a": c - r, "b": c + r, "round": i}))
            elif end_on:
                out[end_on[0].name].append(("note", item))
            else:
                raise ValueError(f"{item['feature']}: no view looks along {item['axis']}, and no section goes through it: add one")
        elif kind in ("radius", "chamfer"):
            best = None
            for v in views:
                tips = _edge_on(v, item)
                rank = (not tips, not v.cut and item["axis"] is None, bool(v.cut))
                if best is None or rank < best[0]:
                    best = (rank, v, tips)
            if not best[2]:
                raise ValueError(f"{item['feature'] or item['said'][0]}: no view shows this edge from its end: add a section through it")
            out[best[1].name].append(("note", {**item, "tips": best[2]}))
    return out


def _edge_on(view, item):
    """Where a rounded or cut-off edge is seen from its end: [point in the view]"""
    if item["axis"] is not None:
        return [view.flat(p) for p in item["at"]] if view.axis("xyz".index(item["axis"])) is None else []
    out = []
    for line in item["lines"]:
        p = np.array(line, float)
        way = np.gradient(p, axis=0)
        way /= np.maximum(np.linalg.norm(way, axis=1), 1e-12)[:, None]
        near = np.abs(way @ view.stand) > 0.995
        if view.cut:
            near &= np.abs(p[:, view.cut[0]] - view.cut[1]) < max(np.linalg.norm(p[1] - p[0]), 1e-6) * 1.01
        out += [view.flat(q) for q in p[near]]
    lines = np.concatenate(view.shown)
    lo, hi = lines.min(0), lines.max(0)
    return [q for q in out if (q >= lo - 1e-6).all() and (q <= hi + 1e-6).all()]


def _tips(part, item):
    """The points a note's pointer may touch, on paper, each with the way out of the material (None: any): only where something is drawn."""
    ink = shapely.STRtree([shapely.LineString(p) for p in [*part.lines, *part.back] if len(p) > 1])
    out = [t for t in _all_tips(part, item) if len(ink.query(shapely.Point(t[0]), "dwithin", 0.1))]
    if not out:
        raise ValueError(f"{item['feature'] or item['said'][0]}: it can't be seen in the {part.view.name} view: add a view from its other side, or a section through it")
    return out


def _all_tips(part, item):
    view, k = part.view, part.k
    if item["kind"] in ("hole", "diameter"):
        seen = item["kind"] == "diameter" or view.stand["xyz".index(item["axis"])] * (1 if item["into"] == "-" else -1) > 0
        r, out = (item.get("wide", item["d"]) if seen else item["d"]) / 2 * k, []
        for at in item["at"]:
            c = part.put(view.flat(at))
            for turn in range(15, 360, 15):
                way = np.array([math.cos(math.radians(turn)), math.sin(math.radians(turn))])
                out.append((c + way * r, way))
        return out
    if item["axis"] is not None:  # rounded corners of a sketch
        out = []
        if "on" in item:
            return [(part.put(view.flat(p)), None) for p in item["on"]]
        for at, c in ((p, part.put(view.flat(p))) for p in item["at"]):
            way = np.sign(c - [(part.box[0] + part.box[2]) / 2, (part.box[1] + part.box[3]) / 2]) / math.sqrt(2)
            out.append((c + way * item["r"] * k, way))
        return out
    lines, out = np.concatenate([np.linspace(p[i], p[i + 1], 6) for p in part.lines for i in range(len(p) - 1)]), []
    for q in item["tips"]:
        at = part.put(q)
        gap = np.linalg.norm(lines - at, axis=1)
        out.append((lines[gap.argmin()], None))
    return out


# ---- centre lines, hatching, where a section is cut

def _centres(part, known, items, hidden):
    v, k, done = part.view, part.k, set()

    def line(a, b):
        key = tuple(np.round([*a, *b], 2))
        if key not in done and math.dist(a, b) > 1:
            done.add(key)
            part.centres.append(f'<path d="{d([a, b])}"/>')
            part.strokes.append(shapely.LineString([a, b]))
    rounds = {}
    for i, at, dia, hollow, lo, hi in known["round"]:
        if any(c["kind"] == "radius" and c.get("axis") == "xyz"[i] and abs(2 * c["r"] - dia) < 1e-3 for c in items if c["kind"] == "radius"):
            continue
        if not any(it["kind"] in ("hole", "diameter") and it["axis"] == "xyz"[i] and any(math.dist([a for n, a in enumerate(p) if n != i], [a for n, a in enumerate(at) if n != i]) < 1e-3
                                                                                          for p in it["at"]) for it in items):
            continue
        old = rounds.setdefault((i, tuple(round(a, 3) for a in at)), [0, math.inf, -math.inf, False])
        rounds[(i, tuple(round(a, 3) for a in at))] = [max(old[0], dia), min(old[1], lo), max(old[2], hi), old[3] or not hollow]
    for (i, at), (dia, lo, hi, solid) in rounds.items():
        c = part.put(v.flat(at))
        if v.axis(i) is None:
            r = dia / 2 * k + 2.5
            line(c - [r, 0], c + [r, 0])
            line(c - [0, r], c + [0, r])
        elif (abs(at[v.cut[0]] - v.cut[1]) < 1e-3) if v.cut else (solid or hidden):
            a, b = (np.array(at, float) for _ in range(2))
            a[i], b[i] = lo, hi
            a, b = part.put(v.flat(a)), part.put(v.flat(b))
            way = (b - a) / max(np.linalg.norm(b - a), 1e-9) * 3
            line(a - way, b + way)
    for it in items:  # pitch circles
        ring = next((s for s in it["said"] if s.startswith("ON Ø") or " ON Ø" in s), None) if it["kind"] in ("hole", "diameter") else None
        if ring and v.axis("xyz".index(it["axis"])) is None:
            p = np.array([part.put(v.flat(a)) for a in it["at"]])
            r = float(ring.split("ON Ø")[1].split(",")[0]) / 2 * k
            c = p.mean(0)
            turn = np.linspace(0, 2 * math.pi, 91)
            ring = np.stack([c[0] + r * np.cos(turn), c[1] + r * np.sin(turn)], 1)
            part.centres.append(f'<path d="{d(ring)}"/>')
            part.strokes.append(shapely.LineString(ring))
    for it in items:  # sizes either side of the middle
        if it["kind"] == "linear" and it["middle"] is not None and it["pair"] and it["view"] == v.name:
            i = "xyz".index(it["axis"])
            m, across = it["middle"] * v.way(i) * (k if v.axis(i) == 0 else -k), v.axis(i)
            lo, hi = part.box[1 - across] - 3, part.box[3 - across] + 3
            a, b = ((m, lo), (m, hi)) if across == 0 else ((lo, m), (hi, m))
            line(np.array(a), np.array(b))


def _threads(part, items, hidden):
    """A thread's outer size as a thin line: three quarters of a circle from its end, two lines along it in a section."""
    v, k, out = part.view, part.k, []
    for it in items:
        if it["kind"] != "hole" or not it["thread"]:
            continue
        i, r = "xyz".index(it["axis"]), it["thread"] / 2
        way = 1 if it["into"] == "+" else -1
        for at in it["at"]:
            if v.axis(i) is None:
                if v.stand[i] * way > 0:
                    continue  # seen from behind
                c, turn = part.put(v.flat(at)), np.linspace(math.radians(10), math.radians(280), 41)
                out.append(d(np.stack([c[0] + r * k * np.cos(turn), c[1] + r * k * np.sin(turn)], 1)))
            elif v.cut and v.axis(v.cut[0]) is None and abs(at[v.cut[0]] - v.cut[1]) < 1e-3:
                j = next(n for n in range(3) if n != i and v.axis(n) is not None)
                ends = [r_[4 if way < 0 else 5] for r_ in part.known["round"] if r_[0] == i and abs(r_[2] - it["d"]) < 1e-3 and all(abs(r_[1][n] - at[n]) < 1e-3 for n in range(3) if n != i)]
                deep = at[i] + way * it["deep"] if it["deep"] else ends[0] if ends else at[i]
                for side in (-r, r):
                    a, b = np.array(at, float), np.array(at, float)
                    a[j], b[j], b[i] = at[j] + side, at[j] + side, deep
                    out.append(d([part.put(v.flat(a)), part.put(v.flat(b))]))
    return out


def _hatch(part):
    out, step = [], 2.8
    for rings in part.view.faces:
        rings = [part.put(r) for r in rings]
        face = shapely.make_valid(shapely.Polygon(rings[0], rings[1:]))
        x0, y0, x1, y1 = face.bounds
        lines = [[(x0 - 1, x0 - 1 + c), (x1 + 1, x1 + 1 + c)] for c in np.arange(math.floor((y0 - x1) / (step * math.sqrt(2))) * step * math.sqrt(2), y1 - x0 + 1, step * math.sqrt(2))]
        cut = shapely.intersection(shapely.MultiLineString(lines), face)
        out += [d(g.coords) for g in getattr(cut, "geoms", [cut]) if g.geom_type == "LineString" and g.length > 0.3]
    return out


def _cut_line(part, section):
    """Where a section is cut, on a view that sees it from its edge."""
    v, (i, at) = part.view, section.cut
    across = v.axis(i)  # the axis the section lies across: the line stands square to it
    m = at * v.way(i) * (part.k if across == 0 else -part.k)
    lo, hi = part.box[1 - across], part.box[3 - across]
    pt = lambda along, off: (off, along) if across == 0 else (along, off)  # noqa: E731
    look = -section.stand[i] * v.way(i) * (1 if across == 0 else -1)
    out = [f'<path class="thin" d="{d([pt(lo - 2, m), pt(hi + 2, m)])}"/>']
    part.strokes.append(shapely.LineString([pt(lo - 2, m), pt(hi + 2, m)]))
    for end, way in ((lo, -1), (hi, 1)):
        a = end + way * 2
        out.append(f'<path d="{d([pt(a, m), pt(a + way * 6, m)])}"/>')
        tail, tip = pt(a + way * 5, m), pt(a + way * 5, m + look * 7)
        out += [f'<path class="thin" style="stroke-dasharray:none" d="{d([tail, tip])}"/>', arrow(tip, np.array(tip) - tail)]
        there, spots = shapely.STRtree(part.strokes), [pt(a + way * u, m + look * v) for u, v in ((5, -3.4), (5, 10), (9.5, 0), (5, -7), (5, 14), (9.5, 7), (9.5, -5))]
        x, y = next((p for p in spots if not len(there.query(shapely.box(p[0] - 2.1, p[1] - 2.1, p[0] + 2.1, p[1] + 2.1), "intersects"))), spots[0])
        out.append(f'<text x="{x:.3f}" y="{y + 1.8:.3f}">{section.name}</text>')
        part.taken.append((x - 2, y - 2.2, x + 2, y + 2.2))
        part.strokes += [shapely.LineString([pt(a, m), pt(a + way * 6, m)]), shapely.LineString([tail, tip])]
    part.cuts.append("".join(out))


# ---- the sheet

def _place(names, first_angle):
    """Which column and row each view stands in, round the first."""
    around = {"front": (0, 0), "top": (0, 1), "bottom": (0, -1), "left": (1, 0), "right": (-1, 0), "back": (2, 0)}
    if not first_angle:
        around = {k: (x, y) if k == "back" else (-x, -y) for k, (x, y) in around.items()}
    out, taken = {}, set()
    for v in names:
        if not v.cut:
            out[v.name] = around[v.name]
            taken.add(around[v.name])
    for v in names:
        if v.cut:
            like = around[partviews.AS["xyz"[v.cut[0]]]]
            spot = like
            while spot in taken:
                spot = (spot[0] + 1, spot[1]) if like[1] == 0 else (spot[0] + 1, spot[1])
            out[v.name] = spot
            taken.add(spot)
    return out


FIRST_OF = ("diameter", "hole", "radius", "chamfer", "linear")


def _tolerance(items, given):
    """Put each tolerance on the one size it is for: the feature's diameter, hole or radius, or its length along `size` (x, y or z)."""
    for t in given:
        fit = [i for i in items if i["feature"] == t["of"] and (i["kind"] == "linear" and i["axis"] == t["size"] if t.get("size") in ("x", "y", "z") else t.get("size", i["kind"]) == i["kind"])]
        for item in sorted(fit, key=lambda i: FIRST_OF.index(i["kind"]))[:1]:
            t["used"] = True
            words = [t["fit"]] if "fit" in t else []
            up, down = t.get("plus_mm"), t.get("minus_mm")
            if up is not None and up == down:
                words.append(f"±{up:g}")
            elif up is not None or down is not None:
                words.append(f"{'+' if (up or 0) > 0 else ''}{up or 0:g}/{'-' if (down or 0) > 0 else ''}{down or 0:g}")
            item["said"][0] = " ".join([item["said"][0], *words])
            if "ra_um" in t:
                item["said"].append(f"Ra {t['ra_um']:g}")


def draw(views, known, items, scale, spec):
    """Every view with its sizes at this scale: [Part]. Raises ValueError with what is missing when a size has no view."""
    parts = {v.name: Part(v, scale) for v in views}
    for p in parts.values():
        p.cut_ends, p.known, p.sections = [], known, []
    for s in (v for v in views if v.cut):
        on = next((p for p in parts.values() if not p.view.cut and p.view.axis(s.cut[0]) is not None and np.abs(p.view.stand @ s.stand) < 0.5), None)
        if on:
            on.sections.append(s)
            on.cut_ends += [(on.view.axis(s.cut[0]), side) for side in (-1, 1)]
    chosen = _choose(views, items, known)
    show_hidden = spec.get("hidden", not any(v.cut for v in views))
    for name, those in chosen.items():
        part = parts[name]
        dims = []
        for what, item in those:
            if what != "dim":
                continue
            across = part.view.axis(item["i"])
            item["side"] = 1 if across == 0 else -1
            if item["kind"] == "diameter" and item["hollow"] and across == 0:  # a bore: on the side it opens to
                up = part.view.way(item["round"])
                box = known["box"]
                item["side"] = -1 if abs((item["to"] if up > 0 else item["from"]) - box[1 if up > 0 else 0][item["round"]]) < 1e-3 else 1
            elif item["kind"] == "diameter":  # at the end of the part it is nearer to
                i, box = item["round"], known["box"]
                low = item["from"] - box[0][i] <= box[1][i] - item["to"]
                item["side"] = (-1 if low else 1) * int(part.view.way(i)) * (1 if across == 1 else -1)
            if item["kind"] == "linear" and item["feature"]:
                src = next((h for h in items if h["kind"] in ("hole", "diameter") and h["feature"] == item["feature"]), None)
                if src and part.view.axis("xyz".index(src["axis"])) is None:
                    item["spot"] = lambda model, src=src, i=item["i"], part=part, across=across, side=item["side"]: next(
                        iter(sorted((float(part.put(part.view.flat(p))[1 - across]) for p in src["at"] if abs(p[i] - model) < 1e-3), key=lambda v: -v * side)), None)
            dims.append(item)
        dimension(part, dims)
        for s in part.sections:
            _cut_line(part, s)
    for it in items:
        if it["kind"] == "linear":
            it["view"] = next(n for n, those in chosen.items() if any(w == "dim" and o["kind"] == "linear" and (o["axis"], o["a"], o["b"]) == (it["axis"], it["a"], it["b"]) for w, o in those))
            whole = known["box"]["xyz".index(it["axis"]) * 0], known["box"][1]
            i = "xyz".index(it["axis"])
            it["pair"] = not (abs(it["a"] - whole[0][i]) < 1e-3 and abs(it["b"] - whole[1][i]) < 1e-3)
    for name, those in chosen.items():
        part = parts[name]
        part.back = [part.put(p) for p in part.view.hidden] if show_hidden and not part.view.cut else []
        part.hatch, part.threads = _hatch(part), _threads(part, items, show_hidden)
        part.strokes += [shapely.LineString(p) for p in part.back if len(p) > 1 and np.ptp(p, 0).max() > 1e-6]
        part.strokes += [shapely.LineString([tuple(map(float, q.split(","))) for q in t[1:].split(" L")]) for t in part.threads]
        part.strokes += [shapely.make_valid(shapely.Polygon(part.put(r[0]), [part.put(q) for q in r[1:]])) for r in part.view.faces]
        _centres(part, known, items, show_hidden and not part.view.cut)
        middle = ((part.box[0] + part.box[2]) / 2, (part.box[1] + part.box[3]) / 2)
        for what, item in sorted((t for t in those if t[0] == "note"), key=lambda t: -len(t[1]["said"])):
            if not note(part, _tips(part, item), item["said"], middle):
                raise RuntimeError(f"no room for the note {item['said'][0]!r}")
        box = part.all()
        if part.view.cut:
            x, y = (part.box[0] + part.box[2]) / 2, box[1] - 4
            part.names.append(f'<text x="{x:.3f}" y="{y:.3f}">{escape(part.view.title)}</text>')
            part.taken.append((x - 9, y - 4, x + 9, y + 1))
    return parts


def _fit(parts, first_angle, picture):
    """Where each view's middle goes, and how much paper that takes: ({name: (x, y)}, width, height)"""
    spots = _place([p.view for p in parts.values()], first_angle)
    boxes = {n: p.all() for n, p in parts.items()}
    if picture:
        cols, lines = sorted({x for x, _ in spots.values()}), sorted({y for _, y in spots.values()})
        free = [(x, y) for y in lines for x in cols[::-1] if (x, y) not in spots.values()]
        spots["picture"] = free[0] if free else (cols[-1] + 1, lines[0])
        side = 0.62 * max(max(p.box[2] - p.box[0], p.box[3] - p.box[1]) for p in parts.values())
        lo, hi = picture.box()
        small = side / max(hi - lo)
        boxes["picture"] = np.array([-(hi - lo)[0], -(hi - lo)[1], (hi - lo)[0], (hi - lo)[1]]) * small / 2
    else:
        small = None
    xs, ys, at = {}, {}, 0.0
    for c in sorted({x for x, _ in spots.values()}):
        those = [boxes[n] for n, s in spots.items() if s[0] == c]
        xs[c] = at - min(b[0] for b in those)
        at = xs[c] + max(b[2] for b in those) + GAP
    w, at = at - GAP, 0.0
    for r in sorted({y for _, y in spots.values()}):
        those = [boxes[n] for n, s in spots.items() if s[1] == r]
        ys[r] = at - min(b[1] for b in those)
        at = ys[r] + max(b[3] for b in those) + GAP
    return {n: (xs[x], ys[y]) for n, (x, y) in spots.items()}, w, at - GAP, small


def said_scale(k):
    return f"{k:g}:1" if k >= 1 else f"1:{1 / k:g}"


def _title(x0, y0, x1, y1, fields, first_angle):
    top, left = y1 - TITLE_H, max(x0, x1 - TITLE_W)
    out = [f'<path class="frame" d="{d([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], True)}"/>', f'<path class="frame" d="{d([(left, y1), (left, top), (x1, top)])}"/>']

    def cell(x, y, w, key, label, size=2.8):
        value = str(fields.get(key, ""))
        size = min(size, (w - 3) / max(EACH * len(value), 1e-9))
        out.append(f'<text class="label" x="{x + 1.5:.2f}" y="{y + 2.8:.2f}">{label}</text>')
        if value:
            out.append(f'<text style="font-size: {size:.2f}px" data-field="{key}" x="{x + 1.5:.2f}" y="{y + 6.7:.2f}">{escape(value)}</text>')
    w = x1 - left
    for i in range(1, 4):
        out.append(f'<path d="{d([(left, top + 8 * i), (x1 - 26, top + 8 * i)])}"/>')
    lines = [[("part", "Part", 0.62), ("number", "Number", 0.38)], [("material", "Material", 0.62), ("mass", "Mass", 0.38)],
             [("general_tolerance", "General tolerances", 0.36), ("finish", "Surface finish, all over unless noted", 0.36), ("edges", "Sharp edges", 0.28)],
             [("drawn_by", "Drawn by", 0.26), ("checked_by", "Checked by", 0.26), ("date", "Date", 0.2), ("revision", "Rev.", 0.12), ("sheet", "Sheet", 0.16)]]
    for i, line in enumerate(lines):
        x = left
        for j, (key, label, share) in enumerate(line):
            if j:
                out.append(f'<path d="{d([(x, top + 8 * i), (x, top + 8 * i + 8)])}"/>')
            cell(x, top + 8 * i, share * (w - 26), key, label)
            x += share * (w - 26)
    a = x1 - 26
    out.append(f'<path d="{d([(a, top), (a, y1)])}"/><path d="{d([(a, top + 12), (x1, top + 12)])}"/>')
    cell(a, top, 26, "scale", "Scale", 4.5)
    out.append(f'<text class="label" x="{a + 1.5:.2f}" y="{top + 14.8:.2f}">Projection, sizes in mm</text>')
    # the projection sign: a cone from its side and from its small end
    y, cone, rings = top + 23, a + (7.5 if first_angle else 18), a + (18.5 if first_angle else 7)
    turn = np.linspace(0, 2 * math.pi, 37)
    out.append(f'<path d="{d([(cone - 4, y - 2), (cone + 4, y - 4), (cone + 4, y + 4), (cone - 4, y + 2)], True)}"/>')
    out += [f'<path d="{d(np.stack([rings + r * np.cos(turn), y + r * np.sin(turn)], 1))}"/>' for r in (2, 4)]
    return "".join(out)


def sheet(solid, job, edges, mass=None):
    """(the sheet as SVG text, what isn't given a size on it, {"scale", "paper", "views"}). Raises ValueError with what the job must change."""
    spec = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    known = partsizes.facts(solid)
    chosen = partsizes.choose(job["features"], known, edges)
    left = [i["feature"] for i in chosen if i["kind"] == "left out"]
    views = [partviews.view(solid, n) for n in spec.get("views", ["front", "top"])]
    views += [partviews.section(solid, s["name"], s["across"], s.get("at_mm", 0)) for s in spec.get("sections", [])]
    first_angle = spec.get("projection", "first") == "first"
    look = partviews.picture(solid, first_angle) if spec.get("picture", True) else None
    sizes = [spec["paper"]] if spec.get("paper") in PAPER else list(PAPER)
    given = [dict(t) for t in spec.get("tolerances", [])]
    wanted = None
    if spec.get("scale"):
        a, b = (float(v) for v in spec["scale"].split(":"))
        wanted = [a / b]
    longest = max(max(hi - lo) for lo, hi in (v.box() for v in views))
    made, cramped = {}, None
    for paper in sizes:
        pw, ph = PAPER[paper]
        room = pw - 2 * (BORDER + PAD), ph - 2 * (BORDER + PAD) - TITLE_H
        for k in wanted or SCALES:
            if k * longest > max(room) or (not wanted and k * longest < SMALLEST and paper != sizes[-1]):
                continue
            if k not in made:
                items = [{**i, "said": list(i["said"])} for i in chosen if i["kind"] != "left out"]
                _tolerance(items, given)
                try:
                    parts = draw(views, known, items, k, spec)
                    made[k] = (parts, *_fit(parts, first_angle, look))
                except RuntimeError as exc:
                    made[k], cramped = None, str(exc)
            if made[k] and made[k][2] <= room[0] and made[k][3] <= room[1]:
                loose = [t["of"] for t in given if not t.get("used")]
                if loose:
                    raise ValueError(f"tolerances: {', '.join(loose)} has no such size on the drawing (sizes: {', '.join(sorted({i['feature'] + ' ' + i['kind'] for i in chosen if i['feature']}))})")
                return _svg(job, spec, made[k], k, paper, look, left, mass, first_angle), left, {"scale": said_scale(k), "paper": paper, "views": [v.title for v in views]}
    raise ValueError("the drawing doesn't fit " + (f"{spec['paper']}" if len(sizes) == 1 else "A0") + (f" at {spec['scale']}" if wanted else "") + (f" ({cramped})" if cramped else "")
                     + ": use larger paper, a smaller scale or fewer views")


def _moved(markup, x, y):
    """The same drawing, its middle moved to x, y on the paper."""
    pair = lambda m: f"{float(m[1]) + x:.3f},{float(m[2]) + y:.3f}"  # noqa: E731
    markup = re.sub(r' d="([^"]*)"', lambda m: ' d="' + re.sub(r"(-?[\d.]+),(-?[\d.]+)", pair, m[1]) + '"', markup)
    markup = re.sub(r'(<text[^>]*?) x="(-?[\d.]+)" y="(-?[\d.]+)"', lambda m: f'{m[1]} x="{float(m[2]) + x:.3f}" y="{float(m[3]) + y:.3f}"', markup)
    return re.sub(r"rotate\(-90 (-?[\d.]+) (-?[\d.]+)\)", lambda m: f"rotate(-90 {float(m[1]) + x:.3f} {float(m[2]) + y:.3f})", markup)


def _svg(job, spec, made, k, paper, look, left, mass, first_angle):
    parts, spots, w, h, small = made
    pw, ph = PAPER[paper]
    dx, dy = BORDER + PAD + (pw - 2 * (BORDER + PAD) - w) / 2, BORDER + PAD + (ph - 2 * (BORDER + PAD) - TITLE_H - h) / 2
    # the group says how paper becomes real mm, so the DXF is drawn at the part's true size
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns" width="{pw:.3f}mm" height="{ph:.3f}mm" viewBox="0 0 {pw} {ph}"><style><![CDATA[{CSS}]]></style>'
           f'<rect x="0" y="0" width="{pw}" height="{ph}" fill="#fff"/>'
           f'<g class="projection" ifc:plane="[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]" ifc:matrix3="[[{1000 * k},0,0],[0,{1000 * k},{ph}],[0,0,1]]">']
    move = lambda name: (spots[name][0] + dx, spots[name][1] + dy)  # noqa: E731
    for name, p in parts.items():
        x, y = move(name)
        out.append(f'<g class="blender-mcp-part-view" data-view="{escape(name)}" data-at="{x:.4f} {y:.4f}">')
        for cls, inner in (("hatch", "".join(f'<path d="{q}"/>' for q in p.hatch)), ("hidden", "".join(f'<path d="{d(q)}"/>' for q in p.back)),
                           ("lines", "".join(f'<path d="{d(q)}"/>' for q in p.lines)), ("thread", "".join(f'<path d="{q}"/>' for q in p.threads)), ("centre", "".join(p.centres)), ("cut", "".join(p.cuts)),
                           ("dims", "".join(p.dims)), ("notes", "".join(p.notes)), ("names", "".join(p.names))):
            if inner:
                out.append(f'<g class="blender-mcp-part-{cls}">{_moved(inner, x, y)}</g>')
        out.append("</g>")
    if look:
        x, y = move("picture")
        lo, hi = look.box()
        m = (lo + hi) / 2
        out.append('<g class="blender-mcp-part-picture blender-mcp-part-lines">'
                   + "".join(f'<path style="stroke-width:0.3" d="{d((p - m) * [small, -small] + [x, y])}"/>' for p in look.shown) + "</g>")
    out.append("</g>")
    part = job["part"]
    fields = {"part": part["name"], "number": part.get("number", ""), "material": (part.get("material") or {}).get("name", ""), "mass": f"{mass:.3g} kg" if mass else "",
              "general_tolerance": spec.get("general_tolerance", ""), "finish": spec.get("finish", ""), "edges": spec.get("edges", ""), "scale": said_scale(k), "sheet": "1 of 1", "date": date.today().isoformat(),
              **{n: v for n, v in (spec.get("title_block") or {}).items()}}
    out.append(f'<g class="blender-mcp-title">{_title(BORDER, BORDER, pw - BORDER, ph - BORDER, fields, first_angle)}</g>')
    if left:
        out.append(f'<text class="blender-mcp-note" x="{BORDER + 2}" y="{ph - BORDER - 2}">Not all sizes of {escape(", ".join(left))} are given here: take them from the STEP file.</text>')
    return "".join(out) + "</svg>"
