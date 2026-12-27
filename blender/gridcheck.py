"""The verifier's own reading of grid lines: in the saved model against the job, and on the sheets against the model. Shares no code with
gridplan.py. Plain Python + numpy."""
import re

import numpy as np

NUM = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")
OFF = 0.06  # mm of paper a line may be beside its place
GRIDS = "blender-mcp-grid"


def _pieces(node):
    out = []
    for p in node.getElementsByTagName("path"):
        v = np.array([float(x) for x in NUM.findall(p.getAttribute("d"))]).reshape(-1, 2, 2)
        out += [(s, p.getAttribute("class")) for s in v]
    return out


def _said(node):
    return "".join(c.data for t in node.getElementsByTagName("text") for c in t.childNodes if c.nodeType == 3)


def _groups(root, cls):
    return [g for g in root.getElementsByTagName("g") if g.getAttribute("class") == cls]


def read(root):
    """[{"name" (the words in its circle), "circle": (x, y, r), "text": (x, y), "pieces": [2 x 2]}] of the grid lines on a sheet."""
    out = []
    for g in _groups(root, "blender-mcp-axis"):
        ring, words = g.getElementsByTagName("circle"), g.getElementsByTagName("text")
        out.append({"name": _said(g), "circle": tuple(float(ring[0].getAttribute(k)) for k in ("cx", "cy", "r")) if ring else None,
                    "text": tuple(float(words[0].getAttribute(k)) for k in ("x", "y")) if words else None, "pieces": [s for s, _ in _pieces(g)]})
    return out


def bays(root):
    """[{"mm" (as written), "a", "b" (paper)}] of the sizes between grid lines."""
    out = []
    for g in _groups(root, "blender-mcp-grid-dim"):
        line = next(s for s, c in _pieces(g) if c == "line")
        out.append({"mm": float(_said(g) or "nan"), "a": line[0], "b": line[1]})
    return out


def _through(piece, quad):
    """Does a line run through a four-cornered shape?"""
    q, (a, b) = np.asarray(quad, float), piece
    t = np.linspace(0, 1, max(3, int(np.linalg.norm(b - a) / 0.1)))[:, None]
    pts, turn = a + (b - a) * t, []
    for p, r in zip(q, np.roll(q, -1, 0)):
        turn.append((r - p)[0] * (pts[:, 1] - p[1]) - (r - p)[1] * (pts[:, 0] - p[0]))
    turn = np.array(turn)
    return bool(np.any(np.all(turn > 1e-6, 0) | np.all(turn < -1e-6, 0)))


def shown(lines, bare):
    """The lines that cross the building a view draws (bare: its paper box)."""
    x0, y0, x1, y1 = bare
    box, out = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float), []
    for n in lines:
        run = (n["b"] - n["a"]) / np.linalg.norm(n["b"] - n["a"])
        off = (box - n["a"]) @ np.array([-run[1], run[0]])
        if off.min() <= 1 and off.max() >= -1:
            out.append((n, run, -off.min() > 1.5 and off.max() > 1.5 or min(abs(off.min()), abs(off.max())) < 0.5))
    return out


def problems(root, lines, scale, bare, words):
    """What is wrong with a sheet's grid. lines: [{"name", "a", "b"}] of the model as they lie on this paper (a line seen end on: two points above
    each other); words: outlines of the other words on the sheet."""
    found, out, matched = read(root), [], []
    want = shown(lines, bare)
    left = list(found)
    for n, run, sure in want:
        side = np.array([-run[1], run[0]])
        beside = lambda p: abs((np.asarray(p, float) - n["a"]) @ side)  # noqa: E731
        mine = next((f for f in left if f["name"] == n["name"] and f["circle"] and beside(f["circle"][:2]) < OFF), None)
        if mine is None:
            if sure:
                out.append(f"grid line '{n['name']}' isn't on it, or isn't in its place")
            continue
        left.remove(mine)
        matched.append((n, run, side))
        if not mine["pieces"] or max(beside(p) for s in mine["pieces"] for p in s) > OFF:
            out.append(f"grid line '{n['name']}' is drawn beside its place")
            continue
        x, y, r = mine["circle"]
        ends = np.array([p @ run for s in mine["pieces"] for p in s])
        reach = np.array([(a, b) for a in (bare[0], bare[2]) for b in (bare[1], bare[3])], float) @ run
        if ends.min() > reach.min() + 0.1 or ends.max() < reach.max() - 0.1:
            out.append(f"grid line '{n['name']}' stops before the building does")
        if abs(np.abs(ends - np.array([x, y]) @ run).min() - r) > OFF:
            out.append(f"the circle of grid line '{n['name']}' isn't at its end")
        if mine["text"] is None or abs(mine["text"][0] - x) > 0.1 or not 0.2 < mine["text"][1] - y < 0.4 * r:
            out.append(f"the name of grid line '{n['name']}' isn't in the middle of its circle")
        if any(_through(s, w) for s in mine["pieces"] for w in words):
            out.append(f"grid line '{n['name']}' runs through a word")
        if any(np.hypot(*np.clip(np.array([x, y]), *(np.asarray(w, float).min(0), np.asarray(w, float).max(0))) - [x, y]) < r for w in words):
            out.append(f"the circle of grid line '{n['name']}' lies over a word")
    out += [f"a grid line '{f['name']}' that the model doesn't have there" for f in left]
    rings = [f for f in found if f["circle"]]
    out += [f"the circles '{f['name']}' and '{o['name']}' touch" for i, f in enumerate(rings) for o in rings[:i]
            if np.hypot(f["circle"][0] - o["circle"][0], f["circle"][1] - o["circle"][1]) < f["circle"][2] + o["circle"][2]]
    return out + _bay_problems(bays(root), matched, scale)


def _bay_problems(sizes, matched, scale):
    out, families, used = [], [], set()
    for n, run, side in matched:
        mates = next((f for f in families if abs(f[0] @ side) > 1 - 1e-9), None)
        if mates is None:
            families.append(mates := (side, []))
        mates[1].append(float(n["a"] @ mates[0]))
    for side, places in families:
        places = sorted(places)
        places = [p for i, p in enumerate(places) if not i or p - places[i - 1] > 1 / scale]
        need = [*zip(places, places[1:]), *([(places[0], places[-1])] if len(places) > 2 else [])]
        for lo, hi in need:
            mine = [i for i, d in enumerate(sizes) if i not in used and np.abs(np.sort([d["a"] @ side, d["b"] @ side]) - [lo, hi]).max() < OFF
                    and abs((d["b"] - d["a"]) @ side) > 0.999 * np.linalg.norm(d["b"] - d["a"])]
            if not mine:
                out.append(f"no size between grid lines {(hi - lo) * scale:.0f} mm apart")
                continue
            used.add(mine[0])
            if not abs(sizes[mine[0]]["mm"] - (hi - lo) * scale) < 0.02 * scale + 0.6:
                out.append(f"it says {sizes[mine[0]]['mm']:.0f} between grid lines {(hi - lo) * scale:.0f} mm apart")
    return out + [f"the size {d['mm']:.0f} isn't between two grid lines" for i, d in enumerate(sizes) if i not in used]


# ---- the model itself

def _placed(place):
    """The matrix of an IfcLocalPlacement, its numbers as the file has them."""
    if place is None:
        return np.eye(4)
    m, rel = np.eye(4), place.RelativePlacement
    z = np.array(rel.Axis.DirectionRatios if getattr(rel, "Axis", None) else (0, 0, 1), float)
    x = np.array(rel.RefDirection.DirectionRatios if getattr(rel, "RefDirection", None) else (1, 0, 0), float)
    x = np.array([*x, 0.0])[:3]
    z /= np.linalg.norm(z)
    x = x - z * (x @ z)
    x /= np.linalg.norm(x)
    m[:3, 0], m[:3, 1], m[:3, 2] = x, np.cross(z, x), z
    m[:3, 3] = [*rel.Location.Coordinates, 0.0][:3]
    return _placed(getattr(place, "PlacementRelTo", None)) @ m


def measure(ifc):
    """[{"name", "a", "b" (world mm, 3D), "grid" (its GlobalId)}] of the straight grid lines in a model."""
    import ifcopenshell.util.unit as uu
    unit, out = uu.calculate_unit_scale(ifc) * 1000, []
    for grid in ifc.by_type("IfcGrid"):
        m = _placed(grid.ObjectPlacement)
        for axis in [a for of in (grid.UAxes, grid.VAxes, grid.WAxes) for a in of or ()]:
            curve = axis.AxisCurve
            if curve.is_a("IfcPolyline"):
                pts = [p.Coordinates for p in curve.Points]
            elif curve.is_a("IfcIndexedPolyCurve") and not any(s.is_a("IfcArcIndex") for s in curve.Segments or ()):
                pts = curve.Points.CoordList
            elif curve.is_a("IfcTrimmedCurve") and curve.BasisCurve.is_a("IfcLine"):
                foot, way = curve.BasisCurve.Pnt.Coordinates, curve.BasisCurve.Dir.Orientation.DirectionRatios
                pts = [foot[:2], np.array(foot[:2]) + np.array(way[:2], float)]
            else:
                continue
            pts = np.array([[*p[:2], 0.0, 1.0] for p in pts], float) @ m.T
            pts = pts[:, :3] * unit
            run = pts[-1] - pts[0]
            if np.linalg.norm(run) > 1e-6 and np.linalg.norm(np.cross(pts - pts[0], run / np.linalg.norm(run)), axis=1).max() < 1:
                out.append({"name": (axis.AxisTag or "").strip(), "a": pts[0], "b": pts[-1], "grid": grid.GlobalId})
    return out


def model_problems(found, x, y):
    """The model's lines against the job's: x, y: {"names", "at_mm"}."""
    out, left = [], list(found)
    for k, axis in enumerate((x, y)):
        for name, at in zip(axis["names"], axis["at_mm"]):
            mine = next((n for n in left if n["name"] == name), None)
            if mine is None:
                out.append(f"the model has no grid line '{name}'")
                continue
            left.remove(mine)
            off = max(abs(mine["a"][k] - at), abs(mine["b"][k] - at))
            if off > 0.1:
                out.append(f"grid line '{name}' is {off:.0f} mm from its place")
    return out + [f"the model has a grid line '{n['name']}' that the job doesn't ask for" for n in left]


def columns(middles, lines, near=300.0):
    """({column: "B/4"} of those on a crossing, {column: how far it is off} of those near one). middles: {column: (x, y)}."""
    on, off, one = {}, {}, []
    for n in lines:  # the same line on every storey counts once
        a, b = np.asarray(n["a"], float)[:2], np.asarray(n["b"], float)[:2]
        way = (b - a) / np.linalg.norm(b - a)
        if not any(o[0] == n["name"] and abs(o[2] @ way) > 1 - 1e-9 and abs((a - o[1]) @ np.array([-way[1], way[0]])) < 1 for o in one):
            one.append((n["name"], a, way))
    for column, p in middles.items():
        away = sorted(((abs((np.asarray(p, float) - a) @ np.array([-w[1], w[0]])), i) for i, (_, a, w) in enumerate(one)))
        pair = next(((d, i, e, j) for d, i in away[:1] for e, j in away[1:] if abs(one[i][2] @ one[j][2]) < 0.1), None)
        if pair is None or max(pair[0], pair[2]) > near:
            continue
        names = sorted((one[pair[1]], one[pair[3]]), key=lambda o: abs(o[2][1]))  # the line that runs along X first
        crossing = "/".join(o[0] for o in names)
        if max(pair[0], pair[2]) <= 1:
            on[column] = crossing
        else:
            off[column] = f"{np.hypot(pair[0], pair[2]):.0f} mm from {crossing}"
    return on, off


def on_paper(lines, kind, plane, page, scale):
    """The model's lines as they lie on a view's paper; on elevations and sections only those that run straight into it."""
    out, (u, w, n), o = [], plane[:3, :3].T, plane[:3, 3] * 1000
    at = lambda q: np.array([page[0][2] + (q - o) @ u / scale, page[1][2] - (q - o) @ w / scale])  # noqa: E731
    for g in lines:
        if not g["name"]:
            continue
        run = (g["b"] - g["a"]) / np.linalg.norm(g["b"] - g["a"])
        if kind == "plan":
            a, b = at(g["a"]), at(g["b"])
        elif abs(run @ n) > 1 - 1e-7:
            a = at(g["a"])
            b = a - [0, 10]
        else:
            continue
        side = np.array([-(b - a)[1], (b - a)[0]]) / np.linalg.norm(b - a)
        if not any(e["name"] == g["name"] and max(abs((a - e["a"]) @ side), abs((b - e["a"]) @ side)) < 1 / scale and abs((e["b"] - e["a"]) @ side) < 0.01 for e in out):
            out.append({"name": g["name"], "a": a, "b": b})
    return out


def bare(group):
    """The paper box of what a view draws of the building."""
    pts = []
    for p in group.getElementsByTagName("path"):
        d = p.getAttribute("d")
        if not re.search("[AaHhVvCcQq]", d):
            v = [float(x) for x in NUM.findall(d)]
            pts += list(zip(v[::2], v[1::2]))
    pts = np.array(pts, float)
    return (*pts.min(0), *pts.max(0))
