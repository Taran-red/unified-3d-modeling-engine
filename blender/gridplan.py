"""Grid lines on the drawings: thin chain lines across the building, each ending in a circle with its name outside the dimensions, with the bay
sizes and the whole length between them. Numbers stand above, letters on the left; a turned grid keeps its own directions. The lines are read
from the model, so those of other programs show too. The verifier reads the sheets back in gridcheck.py, which shares no code with this."""
import math

import numpy as np

import dimensions
import pipeplan

R, HIGH, LETTER = 4.0, 3.2, 0.62  # mm of paper: a circle's radius, its name's size, how wide a letter is (of its size)
PAST, GAP, CLEAR = 3.0, 3.0, 0.5  # how far a line runs past the building, dimensions to bay sizes, round a word
SAME = 0.9999999  # cosine between directions that are one
CSS = (".blender-mcp-grid path { fill: none; stroke: #000; stroke-width: 0.13; }\n"
       ".blender-mcp-grid path.axis { stroke-width: 0.18; stroke-dasharray: 6 1 0.8 1; }\n"
       ".blender-mcp-grid path.tick { stroke-width: 0.35; }\n"
       ".blender-mcp-grid circle { fill: #fff; stroke: #000; stroke-width: 0.25; }\n"
       f".blender-mcp-grid text {{ font-size: {HIGH}px; font-family: Arial, sans-serif; text-anchor: middle; fill: #000; stroke: none; }}\n"
       f".blender-mcp-grid-dim text {{ font-size: {dimensions.TEXT}px; }}\n")


def _ends(curve, unit):
    """The two ends of a straight axis in its grid's own plane, mm; None for a curved one."""
    if curve.is_a("IfcPolyline"):
        pts = [p.Coordinates for p in curve.Points]
    elif curve.is_a("IfcIndexedPolyCurve") and all(s.is_a("IfcLineIndex") for s in curve.Segments or ()):
        pts = curve.Points.CoordList
    elif curve.is_a("IfcTrimmedCurve") and curve.BasisCurve.is_a("IfcLine"):
        line, pts = curve.BasisCurve, []
        way = np.array(line.Dir.Orientation.DirectionRatios, float)[:2]
        way *= line.Dir.Magnitude / np.linalg.norm(way)
        for trim in (curve.Trim1, curve.Trim2):
            point = next((t.Coordinates for t in trim if t.is_a("IfcCartesianPoint")), None)
            pts.append(point or np.array(line.Pnt.Coordinates, float)[:2] + way * trim[0].wrappedValue)
    else:
        return None
    pts = np.array([p[:2] for p in pts], float) * unit
    run = pts[-1] - pts[0]
    size = np.linalg.norm(run)
    if len(pts) < 2 or size < 1 or np.abs((pts - pts[0]) @ np.array([-run[1], run[0]]) / size).max() > 1:
        return None
    return pts[0], pts[-1]


def collect(ifc, model):
    """[{"name", "guid", "a", "b" (its ends, world mm, 3D)}] of every straight grid line, once."""
    import ifcopenshell.util.placement as up
    out = []
    for grid in ifc.by_type("IfcGrid"):
        m = np.array(up.get_local_placement(grid.ObjectPlacement)) if grid.ObjectPlacement else np.eye(4)
        m[:3, 3] *= model.unit
        for axis in (*grid.UAxes, *grid.VAxes, *(grid.WAxes or ())):
            ends = _ends(axis.AxisCurve, model.unit)
            if ends is None or not (axis.AxisTag or "").strip():
                continue
            a, b = ((m @ [*p, 0, 1])[:3] for p in ends)
            way = (b - a) / np.linalg.norm(b - a)
            if not any(o["name"] == axis.AxisTag.strip() and all(np.linalg.norm(np.cross(p - o["a"], way)[2:]) < 1 for p in (o["a"], o["b"])) and
                       abs(np.cross(a - o["a"], way)[2]) < 1 for o in out):
                out.append({"name": axis.AxisTag.strip(), "guid": grid.GlobalId, "a": a, "b": b})
    return out


def on_view(lines, kind, spot, plane):
    """The lines as a view shows them, on paper: all of them on a plan, on an elevation or a section those that run straight into it."""
    out = []
    for n in lines:
        if kind == "plan":
            out.append({**n, "a": spot(n["a"]), "b": spot(n["b"])})
        else:
            way = (n["b"] - n["a"]) / np.linalg.norm(n["b"] - n["a"])
            if abs(sum(way[i] * plane[i][2] for i in range(3))) > SAME:
                x, y = spot(n["a"])
                out.append({**n, "a": (x, y), "b": (x, y - 10)})
    return out


def _outside(a, b, quads):
    """The pieces of a line that lie in none of the four-cornered shapes, each made CLEAR larger."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    size = np.linalg.norm(b - a)
    way, hidden = (b - a) / size, []
    for q in quads:
        q = np.asarray(q, float)
        lo, hi = 0.0, size
        for p, r in zip(q, np.roll(q, -1, 0)):
            side = np.array([-(r - p)[1], (r - p)[0]])
            long = np.linalg.norm(side)
            if long < 1e-9:
                continue
            side = side / long * (1 if (q.mean(0) - p) @ side > 0 else -1)
            start, rate = (a - p) @ side + CLEAR, way @ side
            if abs(rate) < 1e-9:
                lo, hi = (lo, hi) if start > 0 else (1.0, 0.0)
            elif rate > 0:
                lo = max(lo, -start / rate)
            else:
                hi = min(hi, -start / rate)
        if hi > lo:
            hidden.append((lo, hi))
    at, out = 0.0, []
    for lo, hi in sorted(hidden) + [(size, size)]:
        if lo - at > 1.0:
            out.append((a + way * at, a + way * lo))
        at = max(at, hi)
    return out


def _corners(box):
    x0, y0, x1, y1 = box
    return np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float)


def drawn(doc, lines, box, bare, scale, words):
    """The grid of one view as a group, or None. lines: [{"name", "a", "b"}] on paper; box: the view with everything round it; bare: the building
    alone; words: the outlines of what a line may not run through."""
    families, middle = [], _corners(bare).mean(0)
    for n in lines:
        a, b = np.asarray(n["a"], float), np.asarray(n["b"], float)
        way = (b - a) / np.linalg.norm(b - a)
        if way[1] > 1e-6 if abs(way[1]) >= abs(way[0]) - 1e-9 else way[0] > 0:
            way = -way  # up the sheet, or to its left
        side = np.array([-way[1], way[0]])
        if side[0] < -1e-9 or abs(side[0]) <= 1e-9 and side[1] < 0:
            side = -side
        reach = _corners(bare) @ side
        if not reach.min() - 1 <= a @ side <= reach.max() + 1:
            continue
        mates = next((f for f in families if f["way"] @ way > SAME), None)
        if mates is None:
            families.append(mates := {"way": way, "side": side, "lines": []})
        mates["lines"].append((float(a @ mates["side"]), n))
    if not families:
        return None
    group = pipeplan._node(doc, "g", cls="blender-mcp-grid")
    for f in families:
        way, side = f["way"], f["side"]
        own = sorted(f["lines"], key=lambda e: e[0])
        out, start = float((_corners(box) @ way).max()) + GAP, float((_corners(bare) @ way).min()) - PAST
        places = [own[0][0]] + [v for (u, _), (v, _) in zip(own, own[1:]) if v - u > 1 / scale]
        breaks = [(v * scale, None) for v in places]
        for row in ([breaks] if len(breaks) > 2 else []) + ([[breaks[0], breaks[-1]]] if len(breaks) > 1 else []):
            size = dimensions.height(row, scale)
            dimensions.row(doc, group, row, (0.0, 0.0), side, way, out, scale, out - 1.0, cls="blender-mcp-grid-dim")
            out += size
        sizes = words_of(group)
        rows = []  # the circles' distances out: [last place taken]
        for at, n in own:
            tier = next((i for i, last in enumerate(rows) if at - last > 2 * R + 0.6), len(rows))
            rows[tier:tier + 1] = [at]
            centre = side * at + way * (out + R + tier * (2 * R + 0.6))
            g = pipeplan._node(doc, "g", cls="blender-mcp-axis", data_axis=n["name"], data_grid=n.get("guid", ""))
            for p, q in _outside(side * at + way * start, centre - way * R, [*words, *sizes]):
                g.appendChild(pipeplan._node(doc, "path", cls="axis", d=f"M{p[0]:.4f},{p[1]:.4f} L{q[0]:.4f},{q[1]:.4f}"))
            high = min(HIGH, (2 * R - 1.4) / (LETTER * len(n["name"])))
            g.appendChild(pipeplan._node(doc, "circle", cx=float(centre[0]), cy=float(centre[1]), r=R))
            text = pipeplan._node(doc, "text", x=float(centre[0]), y=float(centre[1] + 0.36 * high), style=f"font-size: {high:.2f}px")
            text.appendChild(doc.createTextNode(n["name"]))
            g.appendChild(text)
            group.appendChild(g)
    return group


def words_of(group, cls="blender-mcp-grid-dim"):
    """The outlines of the sizes written so far, of one kind."""
    out = []
    for t in group.getElementsByTagName("text"):
        if t.parentNode.getAttribute("class") != cls:
            continue
        x, y, turn = float(t.getAttribute("x")), float(t.getAttribute("y")), t.getAttribute("transform")
        a = math.radians(float(turn[7:].split()[0])) if turn else 0.0
        half, high = 0.556 * dimensions.TEXT * len(t.firstChild.data) / 2, 0.72 * dimensions.TEXT
        out.append([(x + u * math.cos(a) - v * math.sin(a), y + u * math.sin(a) + v * math.cos(a)) for u, v in ((-half, 0), (half, 0), (half, -high), (-half, -high))])
    return out


def extent(group):
    """The paper box of a grid: its circles and its lines."""
    pts = []
    for c in group.getElementsByTagName("circle"):
        x, y, r = (float(c.getAttribute(k)) for k in ("cx", "cy", "r"))
        pts += [(x - r, y - r), (x + r, y + r)]
    for p in group.getElementsByTagName("path"):
        v = [float(x) for x in p.getAttribute("d").replace("M", " ").replace("L", " ").replace(",", " ").split()]
        pts += list(zip(v[::2], v[1::2]))
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)
