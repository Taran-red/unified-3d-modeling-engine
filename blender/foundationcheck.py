"""The verifier's own reading of the foundation plan: outlines, columns, marks, dimensions and the footing list against the footings' solids in the saved
model. Shares no code with foundationplan.py. Plain Python + numpy."""
import csv
import json
import re

import numpy as np

import drawcheck as dc
import equipnamecheck as nc
import gridcheck as gc
import isocheck
import pipeplancheck as pk

OFF = 0.06  # mm of paper a line may be beside its place
TYPES = {"PAD_FOOTING": "Pad", "STRIP_FOOTING": "Strip", "FOOTING_BEAM": "Ground beam", "PILE_CAP": "Pile cap", "CAISSON_FOUNDATION": "Caisson"}
LONG = ("Strip", "Ground beam")


def _said(node):
    return "".join(c.data for c in node.childNodes if c.nodeType == 3)


def _points(d):
    return [np.array([float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", part)]).reshape(-1, 2) for part in d.split("M")[1:]]


def read(root):
    """What the sheet shows: "outlines", "necks", "columns" ({guid: rings on paper}), "marks" (pipeplancheck.labels()), "dims" (drawcheck.dims()), "list" ({mark: {column: words}})."""
    out = {"outlines": {}, "necks": {}, "columns": {}, "twice": []}
    for g in root.getElementsByTagName("g"):
        if g.getAttribute("data-footing"):
            if g.getAttribute("data-footing") in out["outlines"]:
                out["twice"].append(g.getAttribute("data-footing"))
            for p in g.getElementsByTagName("path"):
                out["necks" if p.getAttribute("class") == "neck" else "outlines"].setdefault(g.getAttribute("data-footing"), []).extend(_points(p.getAttribute("d")))
        elif g.getAttribute("data-column"):
            out["columns"][g.getAttribute("data-column")] = [r for p in g.getElementsByTagName("path") for r in _points(p.getAttribute("d"))]
    out["list"] = {g.getAttribute("data-mark"): {t.getAttribute("data-col"): _said(t) for t in g.getElementsByTagName("text")}
                   for g in root.getElementsByTagName("g") if g.getAttribute("class") in ("blender-mcp-footing-row", "blender-mcp-total")}
    return {**out, "marks": pk.labels(root, "footing"), "dims": dc.dims(root)}


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return [{"mark": r["Mark"], "type": r["Type"], "size": (int(r["Size_a_mm"]), int(r["Size_b_mm"])), "depth": int(r["Depth_mm"]), "top": int(r["Top_mm"]),
                 "pedestal": tuple(int(r[f"Pedestal_{k}_mm"]) for k in ("a", "b", "height")) if r["Pedestal_a_mm"] else None, "quantity": int(r["Quantity"]),
                 "concrete": float(r["Concrete_m3"]), "guids": r["GlobalIds"].split()} for r in csv.DictReader(fh)]


def placing(root):
    """World mm -> paper, as the plan's own group says it lies."""
    g = next(g for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-foundations")
    plane, page = np.array(json.loads(g.getAttribute("ifc:plane")), float), np.array(json.loads(g.getAttribute("ifc:matrix3")), float)

    def place(p):
        away = np.asarray(p, float)[..., :2] / 1000 - plane[:2, 3]
        return np.stack([page[0, 2] + away[..., 0] * page[0, 0], page[1, 2] - away[..., 1] * page[1, 1]], -1)
    return place, plane, page


# ---- a footing from its solid

def _area(tri):
    a, b = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    return np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2


def solid(verts, faces, kind):
    """{"tri" (all of it from above), "high" (its top face), "way", "size", "neck", "depth", "top", "volume", "type"} in mm."""
    t = np.asarray(verts, float)[np.asarray(faces, int).reshape(-1, 3)]
    flat, z = t[:, :, :2], t[:, :, 2]
    keep = _area(flat) > 1
    level = keep & (np.ptp(z, axis=1) < 0.5)
    top, low = z.max(), z.min()
    high = flat[level & (z.min(1) > top - 0.5)]
    pts, sides = flat[keep].reshape(-1, 2), (flat[keep] - np.roll(flat[keep], 1, 1)).reshape(-1, 2)
    sides = sides[np.linalg.norm(sides, axis=1) > 20]
    turns = np.unique(np.round(np.degrees(np.arctan2(sides[:, 1], sides[:, 0])) % 90, 3))
    spans = []
    for a in np.radians(turns):  # the narrowest rectangle round it lies along one of its sides
        spans.append((np.ptp(pts @ [np.cos(a), np.sin(a)]) * np.ptp(pts @ [-np.sin(a), np.cos(a)]), a))
    a = min(spans, key=lambda s: round(s[0]))[1]
    ways = [np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])]
    kind = TYPES.get(kind, "Pad")
    if kind in LONG:
        ways.sort(key=lambda w: -np.ptp(pts @ w))
    else:
        ways.sort(key=lambda w: -round(abs(w[0]), 6))
    size = [float(np.ptp(pts @ w)) for w in ways]
    neck, below = None, 0.0
    of = high.reshape(-1, 2)
    if len(of) and np.ptp(of @ ways[0]) * np.ptp(of @ ways[1]) < 0.98 * size[0] * size[1]:
        under = z[level & (z.max(1) < top - 0.5) & (z.min(1) > low + 0.5)]
        below = float(top - under.max()) if len(under) else 0.0
        neck = (*(float(np.ptp(of @ w)) for w in ways), below)
    e = t - t[0, 0]
    volume = abs(np.linalg.det(e).sum()) / 6
    return {"tri": flat[keep], "high": high, "way": ways[0], "size": size, "neck": neck, "depth": float(top - below - low), "top": float(top), "volume": float(volume), "type": kind}


def over(verts, faces, spot):
    """Is a spot on plan over this solid?"""
    tri = np.asarray(verts, float)[np.asarray(faces, int).reshape(-1, 3)][:, :, :2]
    return bool(_covers(tri[_area(tri) > 1], np.asarray(spot, float)[None])[0])


def _same(rings, tri):
    """Do rings on paper enclose what these triangles cover? Corners on corners, and the same places inside."""
    at, corners = np.concatenate(rings), tri.reshape(-1, 2)
    for way in ((1, 0), (0, 1), (0.8, 0.6), (-0.6, 0.8)):
        if abs((at @ way).min() - (corners @ way).min()) > OFF or abs((at @ way).max() - (corners @ way).max()) > OFF:
            return False
    near = lambda p, q: np.array([np.hypot(*(q - o).T).min() for o in p])  # noqa: E731
    if near(at, corners).max() > OFF:
        return False
    lo, hi = corners.min(0), corners.max(0)
    x, y = np.meshgrid(*(np.linspace(a, b, 24)[1:-1] for a, b in zip(lo, hi)))
    spots = np.stack([x.ravel(), y.ravel()], 1)
    pieces = np.concatenate([np.stack([r, np.roll(r, -1, 0)], 1) for r in rings])
    return float(np.mean(nc.within(spots, pieces) != _covers(tri, spots))) < 0.03


def _covers(tri, spots):
    a, b, c = tri[None, :, 0], tri[None, :, 1], tri[None, :, 2]
    p = np.asarray(spots, float)[:, None]
    turn = lambda u, v, w: (v - u)[..., 0] * (w - u)[..., 1] - (v - u)[..., 1] * (w - u)[..., 0]  # noqa: E731
    s = np.stack([turn(a, b, p), turn(b, c, p), turn(c, a, p)])
    return ((s >= -1e-6).all(0) | (s <= 1e-6).all(0)).any(1)


# ---- what is wrong

def problems(root, rows, real, columns, grid, scale, left_out=()):
    """rows: read_csv(); real: {guid: {"kind", "verts", "faces" (world mm), "name"}} of the footings that have to be on the sheet; columns: {guid: [points, world mm]} of
    those that stand on one; grid: gridcheck.measure(); left_out: guids recorded as without room for a mark."""
    shown, (place, plane, page) = read(root), placing(root)
    name = lambda g: real[g].get("name") or g if g in real else g  # noqa: E731
    own = {g: solid(r["verts"], r["faces"], r["kind"]) for g, r in real.items()}
    out = [f"{name(g)} is drawn twice" for g in shown["twice"]] + [f"{g} is drawn, but is no footing of this sheet" for g in shown["outlines"] if g not in real]
    for g, m in own.items():
        if g not in shown["outlines"]:
            out.append(f"{name(g)} isn't on it")
        elif not _same(shown["outlines"][g], place(m["tri"])):
            out.append(f"the outline of {name(g)} isn't what its solid covers")
        if (g in shown["necks"]) != (m["neck"] is not None):
            out.append(f"{name(g)} has {'a' if m['neck'] else 'no'} pedestal, the sheet shows {'none' if m['neck'] else 'one'}")
        elif m["neck"] and not _same(shown["necks"][g], place(m["high"])):
            out.append(f"the pedestal of {name(g)} is drawn in the wrong place or size")
    for g, pts in columns.items():
        at, want = shown["columns"].get(g), place(np.concatenate(pts))
        if not at:
            out.append(f"the column {g} that stands on a footing isn't on it")
        elif np.abs(np.concatenate(at).min(0) - want.min(0)).max() > OFF or np.abs(np.concatenate(at).max(0) - want.max(0)).max() > OFF:
            out.append(f"the column {g} isn't drawn in its place")
    out += [f"a column {g} is drawn that stands on none of the footings" for g in shown["columns"] if g not in columns]
    return out + _listed(shown["list"], rows, own, name) + _marks(shown, rows, own, place, left_out) + _dimensions(shown["dims"], own, name, place, scale) + \
        _grid(root, shown, grid, plane, page, scale, np.concatenate([place(m["tri"]).reshape(-1, 2) for m in own.values()]) if own else np.zeros((1, 2)))


def _listed(printed, rows, own, name):
    out, seen = [], {}
    for r in rows:
        concrete = 0.0
        for g in r["guids"]:
            if g in seen:
                out.append(f"{name(g)} is in the list twice")
            seen[g] = r["mark"]
            if g not in own:
                out.append(f"{r['mark']} lists {g}, which is no footing of this sheet")
                continue
            m = own[g]
            concrete += m["volume"] / 1e9
            wrong = [k for k, a, b in (("size", r["size"], m["size"]), ("depth", [r["depth"]], [m["depth"]]), ("top", [r["top"]], [m["top"]])) if np.abs(np.subtract(a, b)).max() > 1]
            if (r["pedestal"] is None) != (m["neck"] is None) or m["neck"] and np.abs(np.subtract(r["pedestal"], m["neck"])).max() > 1:
                wrong.append("pedestal")
            if r["type"] != m["type"]:
                wrong.append("type")
            if wrong:
                out.append(f"{r['mark']} in the list isn't {name(g)}: {', '.join(wrong)} differ")
        if r["quantity"] != len(r["guids"]):
            out.append(f"{r['mark']}: the list says {r['quantity']} of them, there are {len(r['guids'])}")
        if abs(r["concrete"] - concrete) > 0.0051 + 1e-4 * concrete:
            out.append(f"{r['mark']}: the list says {r['concrete']:.2f} m3 of concrete, their solids have {concrete:.2f}")
        said = printed.get(r["mark"])
        want = {"mark": r["mark"], "type": r["type"], "size": " x ".join(map(str, r["size"])), "depth": str(r["depth"]), "top": f"{r['top'] / 1000:+.3f}",
                "quantity": str(r["quantity"]), "concrete": f"{r['concrete']:.2f}", **({"pedestal": " x ".join(map(str, r["pedestal"]))} if r["pedestal"] else {})}
        if said is None:
            out.append(f"{r['mark']} isn't in the list on the sheet")
        elif said != want:
            out.append(f"{r['mark']}: the sheet says {', '.join(repr(said.get(k)) for k in {**want, **said} if said.get(k) != want.get(k))}, footings.csv something else")
    out += [f"{name(g)} is not in the list" for g in own if g not in seen]
    plain = [tuple(r[k] for k in ("type", "size", "depth", "pedestal", "top")) + (round(r["concrete"] / max(r["quantity"], 1), 2),) for r in rows]
    out += [f"{rows[i]['mark']} and {rows[plain.index(p)]['mark']} are the same" for i, p in enumerate(plain) if plain.index(p) != i]
    total = printed.get("Total", {})
    if total.get("quantity") != str(sum(r["quantity"] for r in rows)) or abs(float(total.get("concrete", "nan")) - sum(r["concrete"] for r in rows)) > 0.006:
        out.append("the last line of the list isn't its total")
    return out + [f"the sheet lists {m}, footings.csv doesn't" for m in printed if m != "Total" and m not in {r["mark"] for r in rows}]


def _marks(shown, rows, own, place, left_out):
    of = {g: r["mark"] for r in rows for g in r["guids"]}
    want = {g: {"text": of.get(g, "?"), "seen": place(m["tri"]), "wanted": g not in left_out} for g, m in own.items()}
    dims = shown["dims"]
    return pk.label_problems(shown["marks"], want, None, None, None, [d["box"] for d in dims], [p for d in dims for p in zip(d["line"], d["line"][1:])])


def _dimensions(dims, own, name, place, scale):
    out, ways = [], []
    for d in dims:
        long = np.linalg.norm(d["b"] - d["a"])
        if d["mm"] is None or abs(d["mm"] - long * scale) > 0.02 * scale + 0.6:
            out.append(f"a dimension says {d['mm']}, its line is {long * scale:.0f} mm long")
        way = (d["b"] - d["a"]) / long
        mates = next((w for w in ways if abs(w[0] @ way) > 1 - 1e-6), None)
        if mates is None:
            ways.append(mates := (way, set()))
        mates[1].update((float(d["a"] @ mates[0]), float(d["b"] @ mates[0])))
    if len(own) > 1 and len(ways) > 2 or len(ways) == 2 and abs(ways[0][0] @ ways[1][0]) > 1e-3:
        return out + ["its dimensions don't run in two directions square to each other"]
    places = {g: place(m["tri"]) for g, m in own.items()}
    if not ways and len(own) > 1:
        return out + ["it has no dimension"]
    if len(ways) == 1:
        ways.append((np.array([-ways[0][0][1], ways[0][0][0]]), set()))
    for g, m in own.items():
        run = place(m["way"] * 1000) - place([0.0, 0.0])
        run = run / np.linalg.norm(run)
        for way, breaks in ways:
            at = np.array(sorted(breaks)) if breaks else None
            spots = places[g].reshape(-1, 2) @ way
            on = lambda v: at is not None and np.abs(at - v).min() < OFF  # noqa: B023,E731
            if m["type"] in LONG and abs(run @ way) > 0.99999:
                middle = np.array([(places[g].reshape(-1, 2) @ w).min() + (places[g].reshape(-1, 2) @ w).max() for w in (run, [-run[1], run[0]])]) / 2
                half = m["size"][0] / scale / 2 + 2 / scale
                tips = [run * (middle[0] + s * half) + np.array([-run[1], run[0]]) * middle[1] for s in (-1, 1)]
                good = on(spots.min()) and on(spots.max()) or all(any(_covers(t, [p])[0] for o, t in places.items() if o != g) for p in tips)
            else:
                good = on((spots.min() + spots.max()) / 2)
            alone = at is None and all(abs((t.reshape(-1, 2) @ way).min() + (t.reshape(-1, 2) @ way).max() - spots.min() - spots.max()) < 2 * OFF for t in places.values())
            if not good and not alone:
                out.append(f"no dimension leads to {name(g)}")
                break
    return out


def _grid(root, shown, grid, plane, page, scale, pts):
    words = [[c + way * w * i + np.array([-way[1], way[0]]) * h * j for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
             for c, w, h, way in [d["box"] for d in shown["dims"]] + [t["box"] for t in shown["marks"]]]
    return gc.problems(root, gc.on_paper(grid, "plan", plane, page, scale), scale, (*pts.min(0), *pts.max(0)), words)


def unseen(root, gray, px):
    """What of the outlines, columns, marks and the list can't be seen on the rendered sheet."""
    shown, out = read(root), []
    for g, rings in shown["outlines"].items():
        spots = np.concatenate([r + (np.roll(r, -1, 0) - r) * f for r in rings for f in (0.2, 0.5, 0.8)])
        if pk.ink(gray, px, spots) < 0.9:
            out.append(f"the outline of {g} can't be seen on the rendered sheet")
    out += [f"the column {g} isn't filled in on the rendered sheet" for g, rings in shown["columns"].items() if pk.ink(gray, px, np.concatenate(rings)) < 0.5]
    return out + [f"the mark {t['text']!r} can't be read on the rendered sheet" for t in shown["marks"]
                  if pk.word_ink(gray, px, t["box"]) <= 0.04 or isocheck.shade(gray, px, t["box"]) < 0.4]
