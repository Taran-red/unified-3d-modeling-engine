"""Checks a drafting job's files in a fresh process: `python -I check_draft.py <attempt folder>`. Reads the DXF, the pictures, the list of changes and the DWG
back and writes evidence.json."""
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path
from xml.dom import minidom

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_electrical  # noqa: E402
import draftcheck  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parent.parent / "blender"))
import drawcheck  # noqa: E402

LIMIT = 60000  # points looked at on one page
COLOURS = {"now": lambda r, g, b: (g > r + 0.12) & (g > b + 0.05), "was": lambda r, g, b: (r > g + 0.12) & (r > b + 0.12), "same": lambda r, g, b: (abs(r - g) < 0.12) & (abs(g - b) < 0.12)}


def _parts(e, deep=0):
    """The plain lines and curves that a thing is drawn with, with the layer that decides how they look."""
    t = e.dxftype()
    if t in ("INSERT", "DIMENSION") and deep < 8:
        for x in e.virtual_entities():
            if x.dxf.layer == "0":
                x.dxf.layer = e.dxf.layer
            yield from _parts(x, deep + 1)
    elif t in ("LWPOLYLINE", "POLYLINE"):
        for x in e.virtual_entities():
            x.dxf.layer = e.dxf.layer
            yield x
    elif t in ("LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
        yield e


def _points(e, doc, step, dashed=False):
    """Points along everything of a thing that must show, as a whole line or, dashed, in part."""
    out = []
    for x in _parts(e):
        layer = doc.layers.get(x.dxf.layer) if x.dxf.layer in doc.layers else None
        kind = x.dxf.get("linetype", "BYLAYER").upper()
        kind = layer.dxf.linetype.upper() if kind == "BYLAYER" and layer else kind
        if x.dxf.get("invisible", 0) or layer is not None and (layer.is_off() or layer.is_frozen()) or (kind not in ("CONTINUOUS", "BYLAYER", "BYBLOCK")) != dashed:
            continue
        try:
            pts = [x.dxf.start, x.dxf.end] if x.dxftype() == "LINE" else list(x.flattening(step / 20))
        except (ValueError, ZeroDivisionError):
            continue
        for a, b in zip(pts, pts[1:]):
            n = max(1, min(400, math.ceil((b - a).magnitude / step)))
            out += [((a.x + (b.x - a.x) * k / n), (a.y + (b.y - a.y) * k / n)) for k in range(n + 1)]
    return out


def _seen(rgb, to_px, pts, colour=None):
    """Which points have ink within a pixel; with a colour, ink of that colour."""
    x, y = to_px(np.asarray(pts, float).T)
    h, w, _ = rgb.shape
    inside = (x > 1) & (y > 1) & (x < w - 2) & (y < h - 2)
    x, y, out = np.clip(np.rint(x).astype(int), 1, w - 2), np.clip(np.rint(y).astype(int), 1, h - 2), np.zeros(len(pts), bool)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            r, g, b = (rgb[y + dy, x + dx, k] for k in range(3))
            out |= (np.minimum(np.minimum(r, g), b) < 0.93) & (colour(r, g, b) if colour else True)
    return out & inside


def pictures(folder, now, was, asked):
    """What is wrong with the pages: things that don't show, or in the changes in another colour than they should have."""
    from PIL import Image
    if (folder / "render_error.json").is_file():
        return ["rendering failed: " + json.loads((folder / "render_error.json").read_text(encoding="utf-8"))["error"]], {}
    if not (folder / "drawings.png").is_file() or not (folder / "drawings.pdf").is_file():
        return ["drawings.png or drawings.pdf is missing"], {}
    views = json.loads((folder / "native.json").read_text(encoding="utf-8"))["drawings"]["views"]
    layout, wrong, looked = json.loads((folder / "sheet_layout.json").read_text(encoding="utf-8")), [], 0
    files = {}

    def part(name, k):
        if name not in files:
            files[name] = np.asarray(Image.open(folder / name).convert("RGB"), np.float32) / 255
        return files[name][..., k]
    red, boxes, _ = drawcheck.stack(layout, lambda name: part(name, 0))
    rgb = np.dstack([red, *(drawcheck.stack(layout, lambda name, k=k: part(name, k))[0] for k in (1, 2))])
    want = {("drawing", s.name) for s in now.layouts if any(e.dxftype() != "VIEWPORT" and (_points(e, now, 1e9) or _points(e, now, 1e9, True)) for e in s)}
    if asked is not None:
        want |= {("changes", s) for s in asked["where"]}
    wrong += [f"there is no page of {'the changes in ' if kind == 'changes' else ''}{name}" for kind, name in sorted(want - {(v["kind"], v["layout"]) for v in views})][:12]
    for v in views:
        root = minidom.parse(str(folder / v["file"])).documentElement
        scale, x0, y0 = map(float, root.getAttribute("data-place").split())
        left, top, wide, _ = boxes[v["file"]]
        px = wide / float(root.getAttribute("width").removesuffix("mm"))
        place = lambda p, left=left, top=top, px=px, scale=scale, x0=x0, y0=y0: (left + (x0 + p[0] * scale) * px, top + (y0 - p[1] * scale) * px)  # noqa: E731
        things = [(e, now, "now" if asked and e.dxf.handle in asked["new"] else "same") for e in now.layouts.get(v["layout"]) if e.dxftype() != "VIEWPORT"]
        if v["kind"] == "changes":
            things = [(e, was, "was") for e in was.layouts.get(v["layout"]) if e.dxf.handle in asked["old"]] + things
        step, found = 1.5 / (scale * px), []
        for e, doc, kind in things:
            for dashed in (False, True):
                if pts := _points(e, doc, step, dashed):
                    found.append((e, kind, pts[::max(1, len(pts) * len(things) // LIMIT)] or pts[:1], 0.1 if dashed else 0.85))
        other = {}  # a pixel that several kinds go through has the colour of the last
        if v["kind"] == "changes":
            for _, kind, pts, _ in found:
                x, y = place(np.asarray(pts, float).T)
                for q in set(zip(np.rint(x / 3).astype(int).tolist(), np.rint(y / 3).astype(int).tolist())):
                    other.setdefault(q, set()).add(kind)
        hidden = []
        for e, kind, pts, part in found:
            shows = _seen(rgb, place, pts, COLOURS[kind] if v["kind"] == "changes" else None)
            if v["kind"] == "changes":
                x, y = place(np.asarray(pts, float).T)
                alone = np.array([all(other.get((a + i, b + j), {kind}) == {kind} for i in (-1, 0, 1) for j in (-1, 0, 1)) for a, b in zip(np.rint(x / 3).astype(int).tolist(), np.rint(y / 3).astype(int).tolist())])
                if alone.sum() < 5:
                    continue
                shows = shows[alone]
            looked += len(shows)
            if shows.mean() < part:
                hidden.append(f"{v['name']}: the {e.dxftype()} {e.dxf.handle} on layer {e.dxf.layer} " + (f"isn't shown {({'now': 'green', 'was': 'red', 'same': 'grey'})[kind]}" if v["kind"] == "changes" else "doesn't show"))
        wrong += hidden
    return wrong, {"pages": len(views), "points": looked}


def changed_list(folder, was, now, asked):
    """Does changes.csv name what changed, and nothing else?"""
    file = folder / "changes.csv"
    if not file.is_file():
        return ["changes.csv is missing"], {}
    with file.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    got = Counter((r["Change"], r["Handle"]) for r in rows)
    want = Counter([("deleted", h) for h in asked["deleted"]] + [("changed", h) for h in asked["changed"]] + [("added", h) for h in asked["added"]])
    wrong = [f"changes.csv says that {h} was {what}" for what, h in (got - want)] + [f"changes.csv doesn't say that {h} was {what}" for what, h in (want - got)]
    for r in rows:
        e = (was if r["Change"] == "deleted" else now).entitydb.get(r["Handle"])
        if e is not None and (e.dxftype(), e.dxf.layer) != (r["Type"], r["Layer"]):
            wrong.append(f"changes.csv says that {r['Handle']} is a {r['Type']} on layer {r['Layer']}")
        if e is not None and e.dxftype() == "TEXT" and (r["Said before"] if r["Change"] == "deleted" else r["Says now"]) != draftcheck._words(e):
            wrong.append(f"changes.csv gives {r['Handle']} other words than it has")
    return wrong, {"rows": len(rows)}


def difference(was, now, renamed):
    """What is another in two files whose things keep their handles: {"old": handles to look for in the first, "new": in the second, ...}."""
    names, out = {k.lower(): v.lower() for k, v in renamed.items()}, {"added": set(), "changed": set(), "deleted": set(), "where": set()}
    a, b = ({e.dxf.handle: (s.name, e) for s in d.layouts for e in s if e.dxftype() != "VIEWPORT"} for d in (was, now))

    def called(x):  # with its layers' new names
        kind, numbers = x
        swap = lambda w: tuple(swap(v) if isinstance(v, tuple) else names.get(v, v) if i == 1 else v for i, v in enumerate(w))  # noqa: E731
        return swap(kind), numbers
    for h in a.keys() | b.keys():
        what = "added" if h not in a else "deleted" if h not in b else None if draftcheck.same(called(draftcheck.look(a[h][1])), draftcheck.look(b[h][1])) else "changed"
        if what:
            out[what].add(h)
            out["where"].add((a.get(h) or b.get(h))[0])
    return out | {"old": out["deleted"] | out["changed"], "new": out["added"] | out["changed"]}


NOT_IN_DWG = {"dimfxl", "dimfxlon", "dimtfill", "dimtfillclr", "dimltype", "dimltex1", "dimltex2", "dimarcsym", "dimjogang", "dimtxtdirection", "dimldrblk", "dimblk", "dimblk1",
              "dimblk2", "dimfit", "dimunit"}  # newer than AutoCAD 2000, or arrows, which show in the dimension's picture


def _differs(now, again):
    """What a drawing says that the other doesn't, thing by thing and in their order."""
    wrong = []

    def layer(d, name):
        x = d.layers.get(name)
        return abs(x.color), x.is_off(), x.is_frozen(), x.is_locked(), x.dxf.linetype.upper(), x.dxf.get("lineweight", -3), x.dxf.get("plot", 1)
    for x in now.layers:
        name = x.dxf.name
        if not again.layers.has_entry(name) or layer(now, name) != layer(again, name):
            wrong.append(f"the DWG has the layer {name} in another way")

    def rows(d):
        out = {"the model": list(d.modelspace()), "the paper": [e for s in d.layouts if s.name != "Model" for e in s]}
        return out | {f"the block {b.name}": list(b) for b in d.blocks if not b.name.lower().startswith(("*model_space", "*paper_space", "$model_space", "$paper_space"))}
    a, b = rows(now), rows(again)
    for where in {k.lower() for k in a} ^ {k.lower() for k in b}:
        wrong.append(f"only one of the DXF and the DWG has {where}")
    b = {k.lower(): v for k, v in b.items()}
    for where, things in a.items():
        ours, theirs = ([e for e in x if e.dxftype() != "VIEWPORT"] for x in (things, b.get(where.lower(), [])))
        if len(ours) != len(theirs):
            wrong.append(f"the DWG has {len(theirs)} things in {where}, not {len(ours)}")
        wrong += [f"the DWG has a {x.dxftype()} in {where} on layer {x.dxf.layer} in another way" for x, y in zip(ours, theirs) if not draftcheck.same(_look(x), _look(y)) or _more(x) != _more(y)]
    for style in {e.dxf.dimstyle.lower() for things in a.values() for e in things if e.dxftype() == "DIMENSION"}:
        if not now.dimstyles.has_entry(style):
            continue
        if not again.dimstyles.has_entry(style):
            wrong.append(f"the DWG has no dimension style {style}")
            continue
        x, y = now.dimstyles.get(style).dxf, again.dimstyles.get(style).dxf
        for k, v in now.dimstyles.get(style).dxfattribs().items():
            if k.startswith("dim") and k not in NOT_IN_DWG and not k.endswith("_handle"):
                w = y.get(k)
                if (abs(v - w) > 1e-6 if isinstance(v, (int, float)) and isinstance(w, (int, float)) else str(v).lower() != str(w).lower()):
                    wrong.append(f"the DWG has {k} {w} in the dimension style {style}, not {x.get(k)}")
    return wrong


def _look(e):
    """As draftcheck.look, without the fourth point that some old files give to straight dimensions, which have only three."""
    d = e.dxf
    if e.dxftype() != "DIMENSION" or d.dimtype & 15 > 1 or not d.hasattr("defpoint4"):
        return draftcheck.look(e)
    kept = d.defpoint4
    d.discard("defpoint4")
    out = draftcheck.look(e)
    d.defpoint4 = kept
    return out


def _more(e):
    """What a dimension or a leader says besides how it looks."""
    d, t = e.dxf, e.dxftype()
    if t == "LEADER":
        return d.dimstyle.lower(), d.get("path_type", 0), d.get("has_arrowhead", 1)
    if t != "DIMENSION":
        return None
    points = [d.get("defpoint5")] if d.dimtype & 7 in (2, 3, 4, 5) else []
    return d.dimstyle.lower(), round(d.get("actual_measurement", 0), 6), d.dimtype & 71, round(d.get("leader_length", 0), 6), [tuple(round(c, 6) + 0.0 for c in p) for p in points if p]


def dwg(folder, name, now):
    """What is wrong with the DWG, by what it says when the converter turns it back."""
    if (folder / "dwg_error.json").is_file():
        return ["writing the DWG failed: " + json.loads((folder / "dwg_error.json").read_text(encoding="utf-8"))["error"]], {}
    back = folder / "dwg_readback" / name
    if not (folder / name).with_suffix(".dwg").is_file() or not back.is_file():
        return ["there is no DWG"], {}
    data = back.read_bytes()
    again, _ = draftcheck.load(data)
    if b"999" in data[-90:].split():  # by this project's own reader, which keeps all there is; other converters change this and that
        return _differs(now, again), {}
    count = lambda d: Counter((s.name == "Model", e.dxftype(), e.dxf.layer.lower()) for s in d.layouts for e in s if e.dxftype() != "VIEWPORT")  # noqa: E731
    a, b = count(now), count(again)
    wrong = [f"the DWG has {b[k]} {k[1]} on layer {k[2]}, not {a[k]}" for k in a | b if a[k] != b[k]]
    places = lambda d: sorted((e.dxftype(), *(round(c, 4) for v in draftcheck._spots(e) or () for c in (v[0], v[1]))) for e in d.modelspace() if e.dxftype() in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE", "INSERT", "TEXT"))  # noqa: E731
    if not wrong and (x := places(now)) != (y := places(again)):
        far = max((abs(p - q) for s, t in zip(x, y) if len(s) == len(t) for p, q in zip(s[1:], t[1:])), default=math.inf)
        if far > 1e-3:
            wrong.append("the DWG has things in other places")
    return wrong, {}


def check(folder, job, reader=None):
    data = (folder / job["outputs"]["model"]).read_bytes()
    was, asked = None, None
    if "base" in job:
        old = (folder / "inputs" / f"{job['base']}.dxf").read_bytes()
        out = draftcheck.changes(old, data, job)
        if out["opens" if "opens" in out else "changes"][0]:
            return out
        was = draftcheck.load(old)[0]
    else:
        out = draftcheck.made(data, job)
        if out["opens"][0]:
            return out
    now = draftcheck.load(data)[0]
    if was is not None:
        asked = difference(was, now, {f["from"]: f["to"] for f in job["features"] if f["op"] == "rename_layer"})
        if draftcheck.has_handles(old):
            out["list"] = changed_list(folder, was, now, asked)
        else:  # the numbers in it are the reader's own
            asked = None
            out["list"] = ([] if (folder / "changes.csv").is_file() else ["changes.csv is missing"], {})
    out["picture"] = pictures(folder, now, was, asked)
    if job["outputs"].get("dwg"):
        out["dwg"] = dwg(folder, job["outputs"]["model"], now)
    return out


if __name__ == "__main__":
    raise SystemExit(check_electrical.main(Path(sys.argv[1]), check))
