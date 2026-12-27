"""The foundation plan: the footings seen from above, before the floor is on them. Every pad, strip and ground beam has its outline (and its pedestal's), the
columns that stand on them are filled in, and a mark beside each one leads to the footing list on the same sheet with sizes, tops, quantities and concrete.
Dimensions and grid lines say where each one's middle is. The verifier reads the sheet back in foundationcheck.py, which shares no code with this."""
import csv
import json
import math

import numpy as np
import shapely

import dimensions
import footings
import gridplan
import pipeplan
import schedule

PREFIX = {"PAD_FOOTING": "F", "STRIP_FOOTING": "SF", "FOOTING_BEAM": "GB", "PILE_CAP": "PC", "CAISSON_FOUNDATION": "CF"}
TYPES = {"F": "Pad", "SF": "Strip", "GB": "Ground beam", "PC": "Pile cap", "CF": "Caisson"}
COLUMNS = (("mark", "Mark", 14), ("type", "Type", 24), ("size", "Size", 28), ("depth", "Depth", 14), ("pedestal", "Pedestal on it", 34), ("top", "Top at (m)", 18),
           ("quantity", "Quantity", 16), ("concrete", "Concrete (m³)", 24))
WIDE = float(sum(c[2] for c in COLUMNS))
CSV_HEAD = ["Mark", "Type", "Size_a_mm", "Size_b_mm", "Depth_mm", "Pedestal_a_mm", "Pedestal_b_mm", "Pedestal_height_mm", "Top_mm", "Quantity", "Concrete_m3", "GlobalIds"]
NOTE = ("Dimensions in mm, between the grid lines and the middles of the footings; a strip that stands alone, to its ends. "
        "Sizes: pads from left to right x up the sheet, strips and beams length x width. Columns are filled in. No ground or strength calculation.")
HALF, TALL = 0.56, 0.75  # mm of paper: half of what a letter of a mark takes, and half of its height
CLEAR, FAR = 0.5, 5.0  # round a mark; how far one goes from its footing before it gets a line to it
CSS = (".blender-mcp-footing path { fill: none; stroke: #000; stroke-width: 0.35; }\n"
       ".blender-mcp-footing path.neck { stroke-width: 0.18; }\n"
       ".blender-mcp-standing path { fill: #000; stroke: none; }\n"
       ".blender-mcp-footing-label path { fill: none; stroke: #000; stroke-width: 0.13; }\n"
       f".blender-mcp-footing-label text {{ font-size: 2px; font-weight: bold; font-family: Arial, sans-serif; text-anchor: middle; }}\n")


# ---- what there is

def _flat(verts, faces):
    tri = np.asarray(verts, float)[np.asarray(faces, int).reshape(-1, 3)]
    p, q, r = tri[:, 0, :2], tri[:, 1, :2], tri[:, 2, :2]
    area = np.abs((q - p)[:, 0] * (r - p)[:, 1] - (q - p)[:, 1] * (r - p)[:, 0]) / 2
    return tri, area


def _way(shape, long):
    """The direction a shape is measured along: its longer side, or the side that runs most from left to right."""
    corners = np.array(shapely.minimum_rotated_rectangle(shape).exterior.coords)[:3]
    sides = np.diff(corners, axis=0)
    if long:
        side = max(sides, key=np.linalg.norm)
    else:
        side = min(sides, key=lambda s: round(abs((round(math.degrees(math.atan2(s[1], s[0])), 2) + 90) % 180 - 90), 2))
    way = side / np.linalg.norm(side)
    return -way if way[0] < -1e-9 or abs(way[0]) <= 1e-9 and way[1] < 0 else way


def _sizes(shape, way):
    pts = shapely.get_coordinates(shape)
    along, across = pts @ way, pts @ np.array([-way[1], way[0]])
    middle = way * (along.min() + along.max()) / 2 + np.array([-way[1], way[0]]) * (across.min() + across.max()) / 2
    return middle, (float(np.ptp(along)), float(np.ptp(across)))


def measured(guid, name, kind, verts, faces):
    """One footing from its solid, mm: its outline, the outline of a pedestal on it, sizes, top and volume."""
    tri, area = _flat(verts, faces)
    whole = pipeplan._whole(shapely.polygons(tri[area > 1][:, :, :2]))
    prefix = PREFIX.get(kind, "F")
    way = _way(whole, prefix in ("SF", "GB"))
    middle, size = _sizes(whole, way)
    z = tri[:, :, 2]
    low, top = float(z.min()), float(z.max())
    level = (np.ptp(z, axis=1) < 0.5) & (area > 1)
    highest = pipeplan._whole(shapely.polygons(tri[level & (z.max(1) > top - 0.5)][:, :, :2]))
    neck, neck_size, neck_height = None, None, 0.0
    if not highest.is_empty and highest.area < 0.98 * whole.area:
        steps = [v for v in z.max(1)[level] if low + 0.5 < v < top - 0.5]
        neck, neck_size, neck_height = highest, _sizes(highest, way)[1], top - max(steps) if steps else 0.0
    volume = abs(float(np.einsum("ij,ij->", tri[:, 0] - tri[0, 0], np.cross(tri[:, 1] - tri[0, 0], tri[:, 2] - tri[0, 0])))) / 6
    return {"guid": guid, "name": name, "prefix": prefix, "shape": whole, "neck": neck, "way": way, "middle": middle, "size": size, "neck_size": neck_size,
            "neck_height": neck_height, "depth": top - neck_height - low, "top": top, "volume": volume}


def marked(items):
    """The footings with a mark each: equal ones share it, the largest is number 1 of its type."""
    groups = []  # [(type, its sizes, what is as large)]
    for m in sorted(items, key=lambda m: (list(TYPES).index(m["prefix"]), -m["volume"], m["name"], m["guid"])):
        sizes = [*m["size"], m["depth"], *(m["neck_size"] or (0, 0)), m["neck_height"], m["top"]]
        same = next((g for g in groups if g[0] == m["prefix"] and max(abs(a - b) for a, b in zip(g[1], sizes)) < 1 and abs(g[2][0]["volume"] / m["volume"] - 1) < 0.005), None)
        if same is None:
            groups.append(same := (m["prefix"], sizes, []))
        same[2].append(m)
    count = {}
    for prefix, _, same in groups:
        n = count[prefix] = count.get(prefix, 0) + 1
        for m in same:
            m["mark"] = f"{prefix}{n}"
    return items


def rows(items):
    whole = lambda v: int(math.floor(v + 0.501))  # noqa: E731
    out = {}
    for m in items:
        r = out.setdefault(m["mark"], {"mark": m["mark"], "type": TYPES[m["prefix"]], "size": tuple(map(whole, m["size"])), "depth": whole(m["depth"]),
                                       "pedestal": (*map(whole, m["neck_size"]), whole(m["neck_height"])) if m["neck_size"] else None, "top": whole(m["top"]),
                                       "quantity": 0, "concrete": 0.0, "guids": [], "order": (list(TYPES).index(m["prefix"]), int(m["mark"][len(m["prefix"]):]))})
        r["quantity"] += 1
        r["concrete"] += m["volume"] / 1e9
        r["guids"].append(m["guid"])
    return [{**{k: v for k, v in r.items() if k != "order"}, "concrete": round(r["concrete"], 2)} for r in sorted(out.values(), key=lambda r: r["order"])]


def write_csv(path, listed):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_HEAD)
        for r in listed:
            w.writerow([r["mark"], r["type"], *r["size"], r["depth"], *(r["pedestal"] or ("", "", "")), r["top"], r["quantity"], f"{r['concrete']:.2f}", " ".join(r["guids"])])


def collect(ifc, model, every=False):
    """(the footings this job made, or all there are, with their marks; {guid: the outlines of a column that stands on one of them})."""
    import ifcopenshell.util.element as ue
    items = []
    for el in ifc.by_type("IfcFooting"):
        if (every or el.GlobalId in footings.BUILT) and el.Representation:
            verts, faces = model.mesh(el)
            if len(faces):
                items.append(measured(el.GlobalId, el.Name or "Footing", ue.get_predefined_type(el), verts, faces))
    standing = {}
    tree = shapely.STRtree([m["shape"] for m in items]) if items else None
    for el in ifc.by_type("IfcColumn") if items else ():
        verts, faces = model.mesh(el) if el.Representation else ((), ())
        if not len(faces):
            continue
        v = np.array(verts, float)
        foot = shapely.Point((v[:, :2].min(0) + v[:, :2].max(0)) / 2)
        if any(-1 < v[:, 2].min() - items[i]["top"] < 300 for i in tree.query(foot, predicate="within")):
            plane = np.eye(4)
            plane[2, 3] = (v[:, 2].min() + min(10.0, np.ptp(v[:, 2]) / 2)) / 1000
            standing[el.GlobalId] = [np.array(r, float) for r in dimensions.cut_rings(verts, faces, plane)]
    return marked(items), standing


# ---- the sheet

def _rings(shape):
    return [np.array(r.coords)[:-1] for p in shapely.get_parts(shape) for r in (p.exterior, *p.interiors)]


def _d(rings, place):
    return " ".join("M" + " L".join(f"{x:.4f},{y:.4f}" for x, y in place(r)) + " Z" for r in rings)


def _box(at, way, half, high):
    side = np.array([-way[1], way[0]])
    return shapely.Polygon([at + way * half * i + side * high * j for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def _spots(m, place):
    """Where a mark may stand, best place first: [(its middle, the direction it reads in, needs it a line to the footing?)]."""
    way = m["way"] * [1, -1]  # on paper
    side = np.array([-way[1], way[0]])
    middle, (along, across), half = place(m["middle"]), m["paper"], HALF * len(m["mark"])
    out = []
    if m["prefix"] in ("SF", "GB"):
        a = math.radians(dimensions._upright(way))
        read = np.array([math.cos(a), math.sin(a)])
        for off in (across / 2 + CLEAR + TALL + 0.2, across / 2 + FAR - 1):
            out += [(middle + way * along * f + side * off * s, read, False) for f in (0, 0.1, -0.1, 0.2, -0.2, 0.3, -0.3, 0.4, -0.4) for s in (-1, 1)]
    level = np.array([1.0, 0.0])
    reach = lambda w: half * abs(w[0]) + TALL * abs(w[1]) + CLEAR + 0.4  # noqa: E731  (how far the words come from their middle, that way)
    for inside, more in ((-1, 0.0), (1, 0.0), (1, 2.5), (1, 6.0), (1, 11.0), (1, 18.0)):
        for i, j in ((1, -1), (-1, -1), (1, 1), (-1, 1)):
            u, v = along / 2 + inside * reach(way) + more, across / 2 + inside * reach(side) + more
            if inside > 0:
                out += [(middle + way * i * u + side * j * max(across / 2 - reach(side), 0), level, more > 2), (middle + way * i * max(along / 2 - reach(way), 0) + side * j * v, level, more > 2)]
            elif min(u, v) > 0:
                out.append((middle + way * i * u + side * j * v, level, False))
    return out


def _names(doc, items, standing, lines, place):
    """The marks as a group, their boxes, and the guids of footings without room for one."""
    shapes = [shapely.Polygon(place(r)) for m in items for r in _rings(m["shape"])[:1]]
    edges = [shapely.LinearRing(place(r)).buffer(0.3) for m in items for s in (m["shape"], m["neck"]) if s is not None for r in _rings(s)]
    filled = [shapely.Polygon(place(r)).buffer(0.3) for rings in standing.values() for r in rings if len(r) > 2]
    solid = shapely.STRtree(edges + filled)
    over, across = shapely.STRtree(shapes), shapely.STRtree([shapely.LineString([n["a"], n["b"]]) for n in lines])
    group, boxes, none, taken = pipeplan._node(doc, "g", cls="blender-mcp-footing-labels"), [], [], []
    for i in sorted(range(len(items)), key=lambda k: shapes[k].area):
        m, best = items[i], None
        for lenient in (False, True):  # first a place that no grid line runs through
            for at, way, far in _spots(m, place):
                box = _box(at, way, HALF * len(m["mark"]) + 0.2, TALL + 0.2)
                if len(solid.query(box, predicate="intersects")) or any(k != i for k in over.query(box, predicate="intersects")) or not lenient and len(across.query(box, predicate="intersects")):
                    continue
                line = None
                if far:
                    end = shapely.get_coordinates(shapely.shortest_line(shapes[i].buffer(-0.4), box))
                    line = shapely.LineString(end)
                    if any(k != i for k in over.query(line, predicate="intersects")):
                        continue
                if any(box.intersects(t) or line is not None and line.intersects(t) for t in taken):
                    continue
                best = (at, way, box, line)
                break
            if best:
                break
        if not best:
            none.append(m["guid"])
            continue
        at, way, box, line = best
        taken += [box] if line is None else [box, line.buffer(0.2)]
        boxes.append(np.array(box.exterior.coords)[:4])
        g = pipeplan._node(doc, "g", cls="blender-mcp-footing-label", data_line=m["guid"])
        if line is not None:
            (x0, y0), (x1, y1) = line.coords
            g.appendChild(pipeplan._node(doc, "path", d=f"M{x1:.4f},{y1:.4f} L{x0:.4f},{y0:.4f}"))
        foot = at + np.array([-way[1], way[0]]) * 0.72
        text = pipeplan._node(doc, "text", x=float(foot[0]), y=float(foot[1]))
        angle = math.degrees(math.atan2(way[1], way[0]))
        if abs(angle) > 1e-6:
            text.setAttribute("transform", f"rotate({angle:.4f} {foot[0]:.4f} {foot[1]:.4f})")
        text.appendChild(doc.createTextNode(m["mark"]))
        g.appendChild(text)
        group.appendChild(g)
    return group, boxes, none


def _breaks(items, lines, ex, ey, origin):
    """What the dimensions run between, along ex and along ey: the middles of the footings, the ends of a strip that stands alone, and the grid lines."""
    tree = shapely.STRtree([m["shape"] for m in items])
    out = ([], [])
    for i, m in enumerate(items):
        ends = None
        if m["prefix"] in ("SF", "GB"):
            tips = [m["middle"] + m["way"] * (m["size"][0] / 2 + 2) * s for s in (-1, 1)]
            ends = [any(k != i for k in tree.query(shapely.Point(t), predicate="within")) for t in tips]
        for row, along in zip(out, (ex, ey)):
            at, half = float((m["middle"] - origin) @ along), m["size"][0] / 2
            if ends is None or abs(m["way"] @ along) < 0.99999:
                row.append(at)
            elif not all(ends):
                row += [at - half, at + half]
    for n in lines:
        a, b = (np.asarray(n[k], float)[:2] - origin for k in ("a", "b"))
        for row, along in zip(out, (ex, ey)):
            if abs((b - a) @ along) < 0.5 and row:
                row.append(float(a @ along))
    apart = lambda row: [v for i, v in enumerate(sorted(row)) if not i or v - sorted(row)[i - 1] > 0.5]  # noqa: E731
    return [apart(r) for r in out]


def lay_out(doc, items, standing, grid, scale):
    """The sheet's drawing: {"groups", "box" (paper, all of it), "bare" (paper, the footings alone), "no_mark" (guids), "plan" (the group that says where it lies)}.
    standing: {guid: outlines} of the columns; grid: gridplan.collect()."""
    corners = np.concatenate([shapely.get_coordinates(m["shape"]) for m in items])
    origin, high = corners.min(0), max(m["top"] for m in items)
    place = lambda p: (np.asarray(p, float)[..., :2] - origin) / scale * [1, -1]  # noqa: E731
    for m in items:
        m["paper"] = (m["size"][0] / scale, m["size"][1] / scale)
    plan = pipeplan._node(doc, "g", cls="blender-mcp-foundations")
    plan.setAttribute("ifc:plane", json.dumps([[1, 0, 0, origin[0] / 1000], [0, 1, 0, origin[1] / 1000], [0, 0, 1, high / 1000], [0, 0, 0, 1]]))
    plan.setAttribute("ifc:matrix3", json.dumps([[1000 / scale, 0, 0], [0, 1000 / scale, 0], [0, 0, 1]]))
    for m in items:
        g = pipeplan._node(doc, "g", cls="blender-mcp-footing", data_footing=m["guid"], data_mark=m["mark"])
        g.appendChild(pipeplan._node(doc, "path", cls="outline", d=_d(_rings(m["shape"]), place)))
        if m["neck"] is not None:
            g.appendChild(pipeplan._node(doc, "path", cls="neck", d=_d(_rings(m["neck"]), place)))
        plan.appendChild(g)
    for guid, rings in standing.items():
        g = pipeplan._node(doc, "g", cls="blender-mcp-standing", data_column=guid)
        g.appendChild(pipeplan._node(doc, "path", d=_d(rings, place)))
        plan.appendChild(g)
    paper = place(corners)
    bare = (*paper.min(0), *paper.max(0))
    lines = gridplan.on_view(grid, "plan", place, None)
    marks, words, none = _names(doc, items, standing, lines, place)

    a = math.radians(dimensions.main_angle([(*p, *q) for m in items for r in _rings(m["shape"]) for p, q in zip(r, np.roll(r, -1, 0))]))
    ex, ey = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
    dims, reach = dimensions.group(doc), [paper, *words]
    for breaks, along, out in zip(_breaks(items, grid, ex, ey, origin), (ex, ey), (-ey, ex)):
        if len(breaks) < 2:
            continue
        along, out = along * [1, -1], out * [1, -1]
        start = float((np.concatenate([paper, *words]) @ out).max())
        row = [(v, None) for v in breaks]
        size = dimensions.height(row, scale)
        dimensions.row(doc, dims, row, (0.0, 0.0), along, out, start + 6 + (size - dimensions.ROW), scale, start + 1.5)
        reach.append(np.array([along * v / scale + out * (start + 8 + size) for v in (breaks[0], breaks[-1])]))
    reach = np.concatenate(reach)
    box = (*reach.min(0), *reach.max(0))
    groups = [plan, dims]
    drawn = gridplan.drawn(doc, lines, box, bare, scale, [*words, *gridplan.words_of(dims, "blender-mcp-dim")]) if lines else None
    if drawn:
        around = gridplan.extent(drawn)
        box = (min(box[0], around[0]), min(box[1], around[1]), max(box[2], around[2]), max(box[3], around[3]))
        groups.append(drawn)
    groups.append(marks)
    listed = rows(items)
    deep, wide, gap = tall(listed), box[2] - box[0], 10.0
    beside, under = (wide + gap + WIDE, max(box[3] - box[1], deep)), (max(wide, WIDE), box[3] - box[1] + gap + deep)
    if max(beside[0] / 1.5, beside[1]) <= max(under[0] / 1.5, under[1]):  # whichever fills a sheet better
        at = (box[2] + gap, box[1])
    else:
        at = (box[0], box[3] + gap)
    groups.append(table(doc, listed, *at))
    box = (box[0], box[1], max(box[2], at[0] + WIDE), max(box[3], at[1] + deep))
    return {"groups": groups, "plan": plan, "box": tuple(map(float, box)), "bare": tuple(map(float, bare)), "no_mark": none}


def tall(listed):
    return schedule.HEIGHT["heading"] + schedule.HEIGHT["head"] + schedule.HEIGHT["row"] * (len(listed) + 1)


def table(doc, listed, x0, y0):
    """The footing list, its top left corner at (x0, y0), with the whole of the concrete in its last line."""
    g, y = schedule._el(doc, "g", cls="blender-mcp-schedule"), y0 + schedule.HEIGHT["heading"]
    g.appendChild(schedule._words(doc, x0, y - 2.2, "Footings", cls="heading"))
    total = {"mark": "Total", "quantity": sum(r["quantity"] for r in listed), "concrete": sum(r["concrete"] for r in listed)}
    for r in [None, *listed, total]:
        y += schedule.HEIGHT["row" if r else "head"]
        kind = "head" if r is None else "total" if r is total else "footing-row"
        one, x = schedule._el(doc, "g", cls=f"blender-mcp-{kind}", **({"data_mark": r["mark"]} if r else {})), x0
        for key, heading, wide in COLUMNS:
            v = heading if r is None else r.get(key)
            if r and v is not None:
                v = " x ".join(map(str, v)) if key in ("size", "pedestal") else f"{v / 1000:+.3f}" if key == "top" else f"{v:.2f}" if key == "concrete" else str(v)
            if v is not None:
                one.appendChild(schedule._words(doc, x + 1, y - 1.8, schedule.fit(v, 2.5 if r else 2.0, wide - 1.5), data_col=key, **({} if r else {"cls": "head"})))
            x += wide
        one.appendChild(schedule._el(doc, "path", d=f"M{x0:.3f},{y:.3f} L{x:.3f},{y:.3f}", **({} if r else {"cls": "head"})))
        g.appendChild(one)
    return g
