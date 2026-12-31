"""Check the drawing of a bent part: its flat pattern, bend lines, numbers and sizes against the job's own unfolding (check_sheet.py), the views of the bent part against the
solid, and the bend table. Reads the SVG only; no code shared with the sheet's maker."""
import math
import re
from types import SimpleNamespace
from xml.dom import minidom

import numpy as np
import shapely

import drawingcheck as dc

VIEWS = ("front", "top", "right")


def _groups(root, name):
    return [g for g in root.getElementsByTagName("g") if g.getAttribute("class") == name]


def _number(text):
    try:
        return float(text)
    except ValueError:
        return math.nan


def _size(q, drawn):
    """One size read by its lines: (axis, from, to, what it says), or what is wrong with it."""
    paths = {c: [dc._vertices(p) for p in q.getElementsByTagName("path") if p.getAttribute("class") == c] for c in "wla"}
    texts = q.getElementsByTagName("text")
    if [len(paths[c]) for c in "wla"] != [2, 1, 2] or len(texts) != 1 or any(len(p) != 2 for p in paths["w"] + paths["l"]) or any(len(p) < 3 for p in paths["a"]):
        return "isn't whole: it needs two thin lines, a line between them, two arrows and a number"
    line = paths["l"][0]
    axis = 0 if abs(line[0][1] - line[1][1]) < 0.002 else 1
    off, at = 1 - axis, line[0][1 - axis]
    if abs(line[0][off] - line[1][off]) > 0.002 or any(abs(p[0][axis] - p[1][axis]) > 0.002 for p in paths["w"]):
        return "has a slanting line"
    ends, tips = sorted(p[0][axis] for p in paths["w"]), sorted((p[0] for p in paths["a"]), key=lambda t: t[axis])
    if max(abs(e - t[axis]) for e, t in zip(ends, tips)) > 0.01 or max(abs(t[off] - at) for t in tips) > 0.01 or min(line[:, axis]) > ends[0] + 0.01 or max(line[:, axis]) < ends[1] - 0.01:
        return "has arrows or a line that don't reach its thin lines"
    for p in paths["a"]:
        (tip, b, c), middle = p[:3], (p[1] + p[2]) / 2
        if not (abs(middle[off] - at) < 0.01 and abs(b[axis] - c[axis]) < 0.01 and 2 < abs(middle[axis] - tip[axis]) < 4 and 0.5 < abs(b[off] - c[off]) < 1.5):
            return "has a bent arrow"
    ways = [np.sign(((p[1] + p[2]) / 2 - p[0])[axis]) for p in sorted(paths["a"], key=lambda p: p[0][axis])]
    if ways not in ([1, -1], [-1, 1]):
        return "has two arrows that point the same way"
    for p in paths["w"]:
        p = p[np.argsort(abs(p[:, off] - at))]
        if (p[0][off] - at) * (p[1][off] - at) > 0 or dc._near(p[1:], drawn)[0] > 1.3:
            return "has a thin line that doesn't run from the part to beyond its line"
    box = dc._box(texts[0]).bounds
    if not -0.05 < at - box[2 + off] < 1.5 or not min(line[:, axis]) - 0.05 < (box[axis] + box[axis + 2]) / 2 < max(line[:, axis]) + 0.05 or abs(box[2] - box[0] > box[3] - box[1]) != (axis == 0) and len(dc._said(texts[0])) > 1:
        return "has its number away from its line"
    return axis, *ends, dc._said(texts[0])


def _dims(name, g, out):
    """[(axis, from, to, what it says)] on paper; what is wrong with a size goes to `out`."""
    drawn = dc._pieces([dc._vertices(p) for c in ("u3d-flat-cut", "u3d-bend-up", "u3d-bend-down", "u3d-part-lines", "u3d-part-hidden") for q in _groups(g, c) for p in q.getElementsByTagName("path")])
    found = []
    for q in _groups(g, "u3d-part-dim"):
        size = _size(q, drawn)
        if isinstance(size, str):
            words = " ".join(dc._said(t) for t in q.getElementsByTagName("text"))
            out.append(f"{name}: the size {words or 'without a number'} {size}")
        else:
            found.append(size)
    return found


def _named(name, g):
    """Its name stands over the middle of a view."""
    want = "Flat pattern" if name == "flat" else name.capitalize()
    texts = [t for q in _groups(g, "u3d-part-names") for t in q.getElementsByTagName("text")]
    lines = np.concatenate([dc._vertices(p) for c in ("u3d-flat-cut", "u3d-part-lines") for q in _groups(g, c) for p in q.getElementsByTagName("path")] or [np.zeros((1, 2))])
    if [dc._said(t) for t in texts] != [want]:
        return [f"the view {want} isn't named so"]
    box, (lo, hi) = dc._box(texts[0]).bounds, (lines.min(0), lines.max(0))
    top = min([lo[1], *(dc._box(t).bounds[1] for q in _groups(g, "u3d-bend-number") for t in q.getElementsByTagName("text"))])
    return [] if -0.05 < top - box[3] < 20 and abs((box[0] + box[2]) / 2 - (lo[0] + hi[0]) / 2) < 2.5 else [f"the name {want} doesn't stand over its view"]


def _every_edge(body, look):
    """Every sharp edge and outline of the part is drawn, in sight or dashed (dc.lines looks whether those in sight are full lines)."""
    drawn = dc._pieces(look.paths("lines") + look.paths("hidden"))
    if ("edges", look.name) not in body.sight:
        body.sight["edges", look.name] = body.edges(), body.rims(look.stand)
    all_edges, rims = body.sight["edges", look.name]
    ends = [look.flat(points) for points, sharp in all_edges if sharp] + [look.flat(p) for p in rims]
    points = np.concatenate([(q[:-1] + q[1:]) / 2 for q in ends if np.ptp(q, 0).max() >= 0.05] or [np.zeros((0, 2))])
    gap = dc._near(points, drawn)
    out, edges = [], np.concatenate([np.stack([q[:-1], q[1:]], 1) for q in [look.flat(p) for p, _ in all_edges] + [look.flat(p) for p in rims]])
    those = [q for q in look.paths("lines") + look.paths("hidden") if np.ptp(q, 0).max() > 2 * dc.ON_LINE]
    there = [dc._along([q]) for q in those]
    off = np.split(dc._near(np.concatenate(there), edges) > dc.ON_LINE, np.cumsum([len(q) for q in there])[:-1]) if there else []
    for q, loose in zip(those, off):  # dc.lines lets one point in 500 go; a whole line has to mean something, however short
        if loose.all():
            out.append(f"{look.name}: a line near ({q[0][0]:.0f}, {q[0][1]:.0f}) on the sheet is no edge of the part")
    if not (gap > dc.ON_LINE).any():
        return out
    x, y = points[gap.argmax()]
    return out + [f"{look.name}: an edge near ({x:.0f}, {y:.0f}) on the sheet is drawn neither as a full nor as a dashed line"]


def _sizes(name, dims, k, at, wanted):
    """Every wanted size {(axis, from, to) in mm of the view, x to the right and y up} once and right, and no other."""
    out, near, open_ = [], 0.006 + 0.0021 / k, list(wanted)
    for axis, a, b, words in dims:
        a, b = sorted(((v - at[axis]) / k * (1 if axis == 0 else -1)) for v in (a, b))
        hit = next((w for w in open_ if w[0] == axis and abs(w[1] - a) < near and abs(w[2] - b) < near), None)
        if hit is None:
            out.append(f"{name}: the size {words} runs from {a:.2f} to {b:.2f}, where nothing asks for one")
            continue
        open_.remove(hit)
        if not abs(_number(words) - (hit[2] - hit[1])) < 0.0051:
            out.append(f"{name}: a size says {words} where the part has {hit[2] - hit[1]:.2f}")
    return out + [f"{name}: the size {w[2] - w[1]:.2f} is missing" for w in open_]


def _flat(g, k, panels):
    from check_sheet import on_flat
    at = np.array([float(v) for v in g.getAttribute("data-at").split()])
    back = lambda q: (np.asarray(q, float) - at) / k * [1, -1]  # noqa: E731
    out, bends = [], [f for f in panels if f.parent is not None]
    rings = [np.concatenate([back(dc._vertices(p)) for p in q.getElementsByTagName("path")]) for q in _groups(g, "u3d-flat-cut") if q.getElementsByTagName("path")]
    wanted = 1 + sum(len(dc_places(c)) for f in panels for c in f.cuts)
    if len(rings) != wanted:
        out.append(f"flat pattern: {len(rings)} outlines are drawn, the part needs {wanted}")
    off = max(0.04, 0.01 / k)  # curves are drawn in short straight pieces, and paper has three decimals
    for q in rings:
        if np.linalg.norm(q[0] - q[-1]) > off:
            out.append("flat pattern: an outline isn't closed")
        a, b = q[:-1], q[1:]
        long = np.linalg.norm(b - a, axis=1)
        a, b, long = a[long > 1e-3], b[long > 1e-3], long[long > 1e-3]
        for f in (0.07, 0.29, 0.5, 0.71, 0.93):
            side = np.column_stack([-(b - a)[:, 1], (b - a)[:, 0]]) / long[:, None] * off
            there = [on_flat(panels, a + (b - a) * f + s * side) for s in (-1, 1)]
            if (there[0] == there[1]).any():
                x, y = (a + (b - a) * f)[np.flatnonzero(there[0] == there[1])[0]]
                out.append(f"flat pattern: an outline is drawn near x {x:.1f}, y {y:.1f}, where the sheet has no edge")
                break
    if not rings:
        return out
    lines = [(way, back(dc._vertices(p))) for way in ("up", "down") for q in _groups(g, f"u3d-bend-{way}") for p in q.getElementsByTagName("path")]
    ends = [np.array([f.lay @ [s, f.back - f.takes / 2] + f.flat for s in (f.lo, f.hi)]) for f in bends]
    for f, e in zip(bends, ends):
        hit = [way for way, q in lines if min(np.abs(q - e).max(), np.abs(q[::-1] - e).max()) < off]
        if hit != ["up" if f.up else "down"]:
            out.append(f"flat pattern: the line of the bend of {f.name} is missing, out of place, or drawn for the other way")
    if len(lines) != len(bends):
        out.append(f"flat pattern: {len(lines)} bend lines, the part has {len(bends)} bends")
    words = [(dc._said(t), back(np.array(dc._box(t).centroid.coords[0]))) for q in _groups(g, "u3d-bend-number") for t in q.getElementsByTagName("text")]
    for n, f in enumerate(bends, 1):
        full = f"{n} {'up' if f.up else 'down'} {round(math.degrees(f.angle), 6):g}°"
        mine = [p for t, p in words if t in (full, str(n))]
        if len(mine) != 1:
            out.append(f"flat pattern: bend {n} isn't marked {full!r} just once")
        elif min(range(len(ends)), key=lambda i: shapely.LineString(ends[i]).distance(shapely.Point(mine[0]))) != n - 1:
            out.append(f"flat pattern: the mark of bend {n} stands nearer to another bend")
    if len(words) != len(bends):
        out.append(f"flat pattern: {len(words)} bend marks for {len(bends)} bends")
    outer = shapely.unary_union([shapely.Polygon(np.column_stack([*p])) for f in panels for p in _pieces(f)]).bounds
    sizes = set()
    for axis in (0, 1):
        at_ = {round(float(e[0][axis]), 2): float(e[0][axis]) for e in ends if abs(e[0][axis] - e[1][axis]) < 1e-6}
        sizes |= {(axis, outer[axis], v) for v in [*at_.values(), outer[axis + 2]]}
    return out + _sizes("flat pattern", _dims("flat pattern", g, out), k, at, sizes)


def dc_places(cut):
    import partpoints
    return partpoints.placed(cut)


def _pieces(f):
    """A panel's metal and its bend as corners on the flat sheet, x and y."""
    rings = [np.array(f.metal.exterior.coords)]
    if f.parent is not None:
        rings.append(np.array([(f.lo, f.back - f.takes), (f.hi, f.back - f.takes), (f.hi, f.back), (f.lo, f.back)]))
    return [(r @ f.lay.T + f.flat).T for r in rings]


HEADS = ("Bend", "Panel", "Turn", "Angle, °", "Inside radius", "Length", "Wall, outside", "Allowance", "Deduction")


def _written(t):
    """Where the words of the table stand: they start at their x."""
    x, y = float(t.getAttribute("x")), float(t.getAttribute("y"))
    size = float((re.search(r"font-size:\s*([\d.]+)", t.getAttribute("style")) or [0, 1.8 if t.getAttribute("class") == "label" else 2.8])[1])
    return x, y - 0.72 * size, x + 0.5 * size * len(dc._said(t)), y


def _cells(g, left):
    """The words of a ruled table by where they stand: [[words of a cell, ...] of a row], from the lowest row up, or what is wrong with its lines."""
    ups, levels = [], []
    for p in g.getElementsByTagName("path"):
        v = dc._vertices(p)
        for a, b in zip(v, v[1:]):
            if min(abs(a - b)) > 0.002:
                return "has a slanting line"
            (ups if abs(a[0] - b[0]) < 0.002 else levels).append((*sorted((a, b), key=lambda q: tuple(q)),))
    if not ups or not levels:
        return "has no ruled lines"
    xs, ys = sorted({round(a[0], 2) for a, _ in ups}), sorted({round(a[1], 2) for a, _ in levels}, reverse=True)
    x0, x1, top, bottom = min(a[0] for a, _ in levels), max(b[0] for _, b in levels), ys[-1], max(b[1] for _, b in ups)
    if abs(x0 - left) < 0.01:
        xs = [round(left, 2)] + [x for x in xs if abs(x - left) > 0.01]
    if any(abs(a[0] - x0) > 0.01 or abs(b[0] - x1) > 0.01 for a, b in levels) or any(abs(a[1] - top) > 0.01 or min(abs(b[1] - bottom), abs(b[1] - ys[0])) > 0.01 for a, b in ups) or abs(xs[0] - x0) > 0.02 or abs(xs[-1] - x1) > 0.02:
        return "has lines that end short of its frame"
    ys = [bottom, *ys]
    grid = [[[] for _ in xs[1:]] for _ in ys[1:]]
    for t in g.getElementsByTagName("text"):
        a, b, c, d = _written(t)
        row = next((n for n in range(len(ys) - 1) if ys[n + 1] - 0.05 < b and d < ys[n] + 0.05), None)
        col = 0 if row == 0 and x0 < a and c < x1 else next((n for n in range(len(xs) - 1) if xs[n] - 0.05 < a and c < xs[n + 1] + 0.05), None)
        if row is None or col is None:
            return f"has words that don't fit their cell: {dc._said(t)!r}"
        grid[row][col].append(dc._said(t))
    return [[" ".join(c) for c in r] for r in grid]


def _table(root, panels, job):
    bends, tables = [f for f in panels if f.parent is not None], _groups(root, "u3d-bend-list")
    if len(tables) != (1 if bends else 0):
        return ["the sheet has no bend table" if bends else "a part without bends has a bend table"]
    if not bends:
        return []
    frame = next(p for q in _groups(root, "u3d-title") for p in q.getElementsByTagName("path") if p.getAttribute("class") == "frame")
    grid = _cells(tables[0], dc._vertices(frame)[:, 0].min())
    if isinstance(grid, str):
        return [f"the bend table {grid}"]
    out, (rule, heads, *rows) = [], grid
    if tuple(heads) != HEADS:
        out.append(f"the headings of the bend table are {', '.join(h or 'nothing' for h in heads)}")
    if len(rows) != len(bends):
        out.append(f"the bend table has {len(rows)} rows for {len(bends)} bends")
    for n, (row, f) in enumerate(zip(rows, bends), 1):
        want = (math.degrees(f.angle), f.r, f.hi - f.lo, f.asked["length_mm"], f.takes, 2 * f.back - f.takes)
        if row[:3] != [str(n), " ".join(f.name.split()), "up" if f.up else "down"] or len(row) != 9 or any(not abs(_number(w) - v) < 0.0051 for w, v in zip(row[3:], want)):
            out.append(f"row {n} of the bend table isn't the bend of {f.name}")
    k = job["sheet"].get("k_factor")
    if ("by DIN 6935;" if k is None else f"with K = {k:g};") not in rule[0] or f"Cut from {job['outputs']['model'].rsplit('.', 1)[0]}-flat.dxf." not in rule[0] or "dash-dot up, dashed down" not in rule[0]:
        out.append("the bend table doesn't say by which rule the allowances were worked out, which file to cut from, or which line is which")
    return out


def check(svg, solid, job, panels):
    """{"problems": [...], "views": [...]}; panels: check_sheet.unfold(job)."""
    root = minidom.parseString(svg.encode("utf-8")).documentElement
    k, groups = dc.scale(root), {g.getAttribute("data-view"): g for g in _groups(root, "u3d-part-view")}
    out = dc.titles(root, job) + [f"the view {v} isn't on the sheet" for v in ("flat", *VIEWS) if v not in groups]
    if out:
        return {"problems": out, "views": list(groups)}
    out += _flat(groups["flat"], k, panels) + _table(root, panels, job)
    if not any(g.getElementsByTagName("path") for g in _groups(groups["flat"], "u3d-flat-cut")) or any(not _groups(groups[n], "u3d-part-lines") for n in VIEWS):
        return {"problems": out + ["a view has no lines"], "views": list(groups)}
    body = solid if isinstance(solid, dc.Body) else dc.Body(solid)
    for name in VIEWS:
        look = dc.Look(groups[name], k, {})
        out += dc.lines(body, look) + _every_edge(body, look)
        lo, hi = (np.array([v @ look.right, v @ look.up]) for v in (body.lo, body.hi))
        sizes = {"front": (0, 1), "top": (1,), "right": ()}[name]
        out += _sizes(name, _dims(name, groups[name], out), k, look.at, {(i, *sorted((lo[i], hi[i]))) for i in sizes})
    out += [p for n, g in groups.items() for p in _named(n, g)]
    out += dc.readable([SimpleNamespace(name=n, g=g) for n, g in groups.items()], root) + _over_the_table(root, groups)
    return {"problems": list(dict.fromkeys(out)), "views": list(groups)}


def _over_the_table(root, groups):
    table = next(iter(_groups(root, "u3d-bend-list")), None)
    if table is None:
        return []
    box = lambda g: np.concatenate([dc._vertices(p) for p in g.getElementsByTagName("path")] + [np.array(_written(t) if g is table else dc._box(t).bounds).reshape(2, 2) for t in g.getElementsByTagName("text")])  # noqa: E731
    there = [(f"the view {n}", box(g)) for n, g in groups.items()] + [("the title block", np.concatenate([dc._vertices(p) for p in next(iter(_groups(root, "u3d-title"))).getElementsByTagName("path") if p.getAttribute("class") == "frame"][1:]))]
    picture = next((g for g in root.getElementsByTagName("g") if "u3d-part-picture" in g.getAttribute("class")), None)
    there += [("the picture", box(picture))] if picture else []
    own = box(table)
    lo, hi = own.min(0) + 0.05, own.max(0) - 0.05
    return [f"{n} runs into the bend table" for n, q in there if (q.min(0) < hi).all() and (q.max(0) > lo).all()]
