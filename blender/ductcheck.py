"""Ducts and cable trays measured in their finished meshes: cut across every so often along the way that the job asks for. Shares no code with
ducting.py, which makes the numbers, or ductwork.py, which makes the solids."""
import numpy as np

import gatecheck as gc

UP = np.array([0.0, 0, 1])
FAR = 600.0  # from an end of a level stretch to its first hanger at most


def _u(v):
    return v / np.linalg.norm(v)


class Way:
    """The line down the middle: straights and arcs, by distance from its start."""

    def __init__(self, points, width, height, radius):
        pts = [np.asarray(points[0], float)]
        for p in points[1:]:
            if np.linalg.norm(np.asarray(p, float) - pts[-1]) > 0.5:
                pts.append(np.asarray(p, float))
        legs = [_u(q - p) for p, q in zip(pts, pts[1:])]
        level = [_u(np.cross(UP, t)) if abs(t[2]) < 1 - 1e-9 else None for t in legs]
        for i, side in enumerate(level):  # a plumb leg lies as its neighbour does
            if side is None:
                level[i] = next((level[j] for j in (*range(i - 1, -1, -1), *range(i + 1, len(legs))) if level[j] is not None), np.array([0, 1.0, 0]))
        self.parts, at, start = [], 0.0, pts[0]
        for i, t in enumerate(legs):
            stop, arc = pts[i + 1], None
            if i + 1 < len(legs) and np.linalg.norm(np.cross(t, legs[i + 1])) > 1e-6:
                axis, turn = _u(np.cross(t, legs[i + 1])), float(np.arccos(np.clip(t @ legs[i + 1], -1, 1)))
                r = radius + (width if abs(axis[2]) > 0.7 else height) / 2
                back = r * np.tan(turn / 2)
                stop = pts[i + 1] - t * back
                arc = {"s": 0.0, "long": r * turn, "centre": stop + np.cross(axis, t) * r, "axis": axis, "r": r, "from": stop, "t": t, "side": level[i]}
            long = float((stop - start) @ t)
            if long > 0.5:
                self.parts.append({"s": at, "long": long, "from": start, "t": t, "side": level[i]})
                at += long
            start = stop
            if arc:
                arc["s"] = at
                self.parts.append(arc)
                at += arc["long"]
                start = pts[i + 1] + legs[i + 1] * back
        self.long = at

    def place(self, part, s):
        """(middle, direction, across, up) at a distance along one part."""
        if "r" not in part:
            t, side, p = part["t"], part["side"], part["from"] + part["t"] * s
        else:
            a, k = s / part["r"], part["axis"]
            spin = lambda v: v * np.cos(a) + np.cross(k, v) * np.sin(a) + k * (k @ v) * (1 - np.cos(a))  # noqa: E731
            t, side, p = spin(part["t"]), spin(part["side"]), part["centre"] + spin(part["from"] - part["centre"])
        return p, t, side, np.cross(t, side)

    def along(self, points):
        """(distance along, distance off the middle line) of points, each by the part it is nearest to. Before the start and past the end count on."""
        best_s, best_d = np.zeros(len(points)), np.full(len(points), np.inf)
        for i, part in enumerate(self.parts):
            if "r" not in part:
                q = (points - part["from"]) @ part["t"]
                lo, hi = -np.inf if i == 0 else -0.01, np.inf if i == len(self.parts) - 1 else part["long"] + 0.01
                d = np.linalg.norm(points - part["from"] - q[:, None] * part["t"], axis=1)
            else:
                v, k = points - part["centre"], part["axis"]
                x = _u(part["from"] - part["centre"])
                q = np.arctan2(v @ part["t"], v @ x) * part["r"]
                lo, hi = -0.01 - (1e9 if i == 0 else 0), part["long"] + 0.01 + (1e9 if i == len(self.parts) - 1 else 0)
                d = np.hypot(np.hypot(v @ x, v @ part["t"]) - part["r"], v @ k)
            ok = (q >= lo) & (q <= hi) & (d < best_d - 1e-6)
            best_s[ok], best_d[ok] = part["s"] + q[ok], d[ok]
        return best_s, best_d


def _cut(tri, p, n):
    """Where a plane cuts triangles: segments (m, 2, 3)."""
    h = (tri - p) @ n
    h = np.where(np.abs(h) < 1e-7, 1e-7, h)
    out = []
    for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):  # corner i on its own side
        on = (h[:, i] > 0) & (h[:, j] < 0) & (h[:, k] < 0) | (h[:, i] < 0) & (h[:, j] > 0) & (h[:, k] > 0)
        a, b, c = tri[on, i], tri[on, j], tri[on, k]
        ha, hb, hc = (h[on, x][:, None] for x in (i, j, k))
        out.append(np.stack([a + (b - a) * ha / (ha - hb), a + (c - a) * ha / (ha - hc)], axis=1))
    return np.concatenate(out)


def _through(seg, i, at):
    """Where segments on a section cross the line coordinate i = at: the other coordinate, sorted, doubles out."""
    a, b = seg[:, 0], seg[:, 1]
    on = (a[:, i] - at) * (b[:, i] - at) < 0
    a, b = a[on], b[on]
    v = np.sort(a[:, 1 - i] + (b[:, 1 - i] - a[:, 1 - i]) * (at - a[:, i]) / (b[:, i] - a[:, i]))
    return v[np.append(True, np.diff(v) > 0.02)] if len(v) else v


def _section(way, part, s, tri, reach):
    p, t, side, up = way.place(part, s)
    seg = _cut(tri, p + t * 0.013, t) - p
    seg = np.stack([seg @ side, seg @ up], axis=2)
    return seg[(np.abs(seg) < reach).all(axis=(1, 2))]


def measure(meshes, hangers, want):
    """meshes, hangers: [(verts, faces)] in world mm. want: kind ("duct", "round duct" or "tray"), points, width, height, radius (inside a bend), sheet;
    for a tray also rungs (at most this far apart); hang_from and spacing when it hangs. {"length_mm", "pieces", "hangers", "widest_gap_mm", "problems"}."""
    w, h = want["width"], want["height"]
    way, problems = Way(want["points"], w, h, want["radius"]), []
    out = {"length_mm": round(way.long), "pieces": len(meshes), "hangers": len(hangers), "widest_gap_mm": None, "problems": problems}
    if not meshes:
        problems.append("nothing of it is there")
        return out
    spans = []
    for v, _ in meshes:
        s, d = way.along(np.asarray(v, float))
        if d.max() > np.hypot(w, h) / 2 + 30:
            problems.append(f"part of it is {d.max():.0f} mm from its middle line")
        spans.append((float(s.min()), float(s.max())))
    spans.sort()
    if spans[0][0] < -2 or max(b for _, b in spans) > way.long + 2:
        problems.append(f"it goes on beyond its ends, by {max(-spans[0][0], max(b for _, b in spans) - way.long):.0f} mm")
    here = 0.0
    for a, b in [*spans, (way.long, way.long)]:
        if a > here + 2:
            problems.append(f"it is missing from {here:.0f} to {a:.0f} mm along")
        elif a < here - 2 and b > a:
            problems.append(f"two of its pieces share the place from {a:.0f} to {min(here, b):.0f} mm along")
        here = max(here, b)
    tri = np.concatenate([np.asarray(v, float)[np.asarray(f, int)] for v, f in meshes])
    said = set()

    def say(what, text):
        if what not in said:
            said.add(what)
            problems.append(text)
    for part in way.parts:
        steps = np.linspace(0, part["long"], max(3, int(part["long"] // 500) + 2))
        slack = 1.0 + 0.004 * part.get("r", 0)
        for s in np.clip(steps, 1.0, max(1.0, part["long"] - 1.0)):
            seg, where = _section(way, part, s, tri, np.hypot(w, h) / 2 + 60), f"{part['s'] + s:.0f} mm along"
            if not len(seg):
                continue  # said above as missing
            lo, hi = seg.min(axis=(0, 1)), seg.max(axis=(0, 1))
            size, mid = hi - lo, (hi + lo) / 2
            if abs(size[0] - w) > slack or abs(size[1] - h) > slack:
                edge = ", so it lies on its edge" if abs(size[0] - h) <= slack and abs(size[1] - w) <= slack else ""
                say("size", f"it is {size[0]:.0f} x {size[1]:.0f} mm at {where}, not {w:.0f} x {h:.0f}{edge}")
            elif np.abs(mid).max() > slack:
                say("off", f"it runs {np.abs(mid).max():.0f} mm off its line at {where}")
            walls = [_through(seg, 1, 0.137), _through(seg, 0, 0.137)] if want["kind"] != "tray" else [_through(seg, 1, h / 2 - 2.137)]
            if any(len(x) < 4 for x in walls):
                say("solid", f"it is solid or open at {where}, not a hollow duct" if want["kind"] != "tray" else f"it has no two side rails at {where}")
            elif "r" not in part:
                thick = [t for x in walls for t in (x[1] - x[0], x[-1] - x[-2])]
                worst = max(thick, key=lambda t: abs(t - want["sheet"]))
                if abs(worst - want["sheet"]) > 0.06:
                    say("sheet", f"its sheet is {worst:.1f} mm thick at {where}, not {want['sheet']:.1f}")
    if want["kind"] == "tray":
        _rungs(way, tri, want, out)
    if want.get("hang_from") is not None:
        _hung(way, hangers, want, out)
    elif hangers:
        problems.append("it has hangers that the job doesn't ask for")
    return out


def _rungs(way, tri, want, out):
    """The gaps between the rungs, from what crosses the middle of the tray."""
    at = []
    for part in way.parts:
        if "r" in part and abs(part["axis"][2]) > 0.7:
            side = np.hypot(*(np.moveaxis((tri - part["centre"]), 2, 0)[:2])) - part["r"]
        else:
            side = (tri - part["from"]) @ part["side"]
        for i, j in ((0, 1), (1, 2), (2, 0)):
            on = side[:, i] * side[:, j] < 0
            a, b = tri[on, i], tri[on, j]
            p = a + (b - a) * (side[on, i] / (side[on, i] - side[on, j]))[:, None]
            s, d = way.along(p)
            at.append(s[(d < want["height"] / 2 + 5) & (s > part["s"] - 1) & (s < part["s"] + part["long"] + 1)])
    at = np.sort(np.concatenate(at))
    groups = np.split(at, np.where(np.diff(at) > 60)[0] + 1) if len(at) else []
    middles = [0.0, *[(g[0] + g[-1]) / 2 for g in groups], way.long]
    gaps = np.diff(middles)
    out["rungs"] = len(groups)
    if gaps.max() > want["rungs"] + 3:
        out["problems"].append(f"its rungs are up to {gaps.max():.0f} mm apart, {want['rungs']:.0f} at most were asked for")


def inside(verts, faces, want):
    """How far along (mm) another solid reaches into the run's own space, the air or the cables in it too, by more than a touch; else None."""
    w, h = want["width"], want["height"]
    way, tri, around = Way(want["points"], w, h, want["radius"]), np.asarray(faces, int), (np.hypot(w, h) / 2 if want["kind"] != "round duct" else w / 2)
    verts = np.asarray(verts, float)
    if not len(tri):
        return None
    lo, hi = verts.min(0), verts.max(0)
    for part in way.parts:
        many = 1 if "r" not in part else max(2, int(np.ceil(part["long"] / part["r"] / 0.1)))  # a bend in short straight pieces
        for a, b in zip(np.linspace(0, part["long"], many + 1), np.linspace(0, part["long"], many + 1)[1:]):
            p, t, side, up = way.place(part, (a + b) / 2)
            ends = np.array([way.place(part, a)[0], way.place(part, b)[0]])
            if (hi < ends.min(0) - around).any() or (lo > ends.max(0) + around).any():
                continue
            long = (b - a) / 2
            boxes = [(0.0, w / 2, h / 2)]
            if want["kind"] == "round duct":  # thin slabs across its middle, turned step by step, fill the circle to within 1 %
                boxes = [(k * np.pi / 12, w / 2 * np.cos(np.pi / 24), w / 2 * np.sin(np.pi / 24)) for k in range(12)]
            for turn, x, y in boxes:
                u, v = np.cos(turn) * side + np.sin(turn) * up, np.cos(turn) * up - np.sin(turn) * side
                if gc.blocked([([-long, -x, -y], [long, x, y])], (verts - p) @ np.stack([t, u, v], axis=1), tri):
                    return float(part["s"] + (a + b) / 2) if many > 1 else float(part["s"] + np.clip(((lo + hi) / 2 - p) @ t + long, 0, part["long"]))
    return None


def length(mesh, want):
    """How long one piece is along the run."""
    return float(np.ptp(Way(want["points"], want["width"], want["height"], want["radius"]).along(np.asarray(mesh[0], float))[0]))


def _level(way, part):
    return all(abs(way.place(part, s)[1][2]) < 1e-3 for s in (0, part["long"]))


def _hung(way, hangers, want, out):
    """Each hanger under the duct and up to what holds it, and no level stretch left without."""
    problems, at, h = out["problems"], [], want["height"]
    for v, f in hangers:
        v = np.asarray(v, float)
        mid = (v.min(0) + v.max(0)) / 2
        flat = []
        for part in way.parts:
            if _level(way, part):
                if "r" in part:
                    d = mid - part["centre"]
                    s = np.arctan2(d @ part["t"], d @ _u(part["from"] - part["centre"])) * part["r"]
                else:
                    s = (mid - part["from"]) @ part["t"]
                q = way.place(part, float(np.clip(s, 0, part["long"])))
                off = float(np.linalg.norm((mid - q[0])[:2]))
                if off < 50:
                    flat.append((off, part["s"] + float(np.clip(s, 0, part["long"])), q))
        if not flat:
            problems.append(f"a hanger stands at {mid[0]:.0f}, {mid[1]:.0f}, where no level stretch passes")
            continue
        _, s, (p, t, side, up) = min(flat, key=lambda x: x[0])
        at.append(s)
        if abs(v[:, 2].max() - want["hang_from"]) > 2:
            problems.append(f"the hanger {s:.0f} mm along reaches up to {v[:, 2].max():.0f} mm, not {want['hang_from']:.0f}")
        seg = _cut(v[np.asarray(f, int)], p, side) - p
        bar = float((seg @ up).max()) if len(seg) else None
        if bar is None or abs(bar + h / 2) > 1.5:
            problems.append(f"the hanger {s:.0f} mm along doesn't touch its underside" + ("" if bar is None else f", it is {abs(bar + h / 2):.0f} mm off"))
        a = (v - p) @ side
        high = (v - p) @ up > -h / 2 + 2
        if high.any() and np.abs(a[high]).min() < want["width"] / 2 - 1:
            problems.append(f"the rods of the hanger {s:.0f} mm along go through it")
    at, stretches, gap = np.array(sorted(at)), [], 0.0
    for part in way.parts:
        level = _level(way, part)
        if level and stretches and abs(stretches[-1][1] - part["s"]) < 1:
            stretches[-1][1] = part["s"] + part["long"]
        elif level:
            stretches.append([part["s"], part["s"] + part["long"]])
    for a, b in stretches:
        mine = at[(at > a - 1) & (at < b + 1)]
        if not len(mine):
            problems.append(f"it has no hangers from {a:.0f} to {b:.0f} mm along")
            continue
        if max(mine[0] - a, b - mine[-1]) > FAR + 2:
            problems.append(f"its nearest hanger is {max(mine[0] - a, b - mine[-1]):.0f} mm from its end")
        gap = max(gap, float(np.diff(mine).max()) if len(mine) > 1 else 0.0)
    out["widest_gap_mm"] = round(gap)
    if gap > want["spacing"] + 2:
        problems.append(f"its hangers are up to {gap:.0f} mm apart, {want['spacing']:.0f} at most were asked for")


def _said(run):
    want = run["want"]
    return " ".join(run["name"].split())[:34] + (f" {want['width']:g} dia" if want["kind"] == "round duct" else f" {want['width']:g} x {want['height']:g}")


def _band(want):
    """The room that a run takes up as one solid mesh, from what was asked: a ladder's outline goes round it, across the air between its rails at the ends."""
    way, a, b = Way(want["points"], want["width"], want["height"], want["radius"]), want["width"] / 2, want["height"] / 2
    rings = []
    for part in way.parts:
        for s in np.linspace(0, part["long"], 2 if "r" not in part else max(3, int(part["long"] / part["r"] / 0.03))):
            p, _, side, up = way.place(part, s)
            rings.append([p + i * a * side + j * b * up for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    faces = [(4 * n + i, 4 * n + (i + 1) % 4, 4 * n + k) for n in range(len(rings) - 1) for i in range(4) for k in ((i + 1) % 4 + 4, )]
    faces += [(4 * n + i, 4 * n + (i + 1) % 4 + 4, 4 * n + i + 4) for n in range(len(rings) - 1) for i in range(4)]
    last = 4 * (len(rings) - 1)
    return np.array(rings).reshape(-1, 3), np.array([*faces, (0, 2, 1), (0, 3, 2), (last, last + 1, last + 2), (last, last + 2, last + 3)])


def _level_stretches(want, meshes):
    """[(height of the underside, [the straight pieces on it])] of the stretches that stay at one height."""
    way, out, last = Way(want["points"], want["width"], want["height"], want["radius"]), [], None
    spans = [(way.along(np.asarray(v, float))[0], (v, f)) for v, f in meshes]
    for part in way.parts:
        if not _level(way, part):
            last = None
            continue
        if last is None:
            last = (float(way.place(part, 0)[0][2]) - want["height"] / 2, [])
            out.append(last)
        if "r" not in part:
            last[1].extend(m for s, m in spans if s.min() > part["s"] - 2 and s.max() < part["s"] + part["long"] + 2)
    return [(z, ms) for z, ms in out if ms]


def list_problems(rows, runs):
    """What ducts.csv says against the model. rows: its rows; runs: {name: {"want" (as for measure()), "pieces": meshes, "hangers": how many}}."""
    problems = [f"ducts.csv lists {n}, which isn't in the model" for n in sorted({r["Run"] for r in rows} - set(runs))]
    for name, run in runs.items():
        want, mine = run["want"], [r for r in rows if r["Run"] == name]
        size = _said({"name": name, "want": want}).split(" ", len(name.split()))[-1]
        way = Way(want["points"], want["width"], want["height"], want["radius"])
        real, bends = [], []
        for part in way.parts:
            if "r" in part:
                bends.append(f"Bend {np.degrees(part['long'] / part['r']):.0f} deg{'' if abs(part['axis'][2]) > 0.7 else ' up or down'}")
        for v, _ in run["pieces"]:
            s = way.along(np.asarray(v, float))[0]
            if any("r" not in p and s.min() > p["s"] - 2 and s.max() < p["s"] + p["long"] + 2 for p in way.parts):
                real.append(float(np.ptp(s)))
        odd = sorted({r["Size"] for r in mine} - {size})
        problems += [f"{name}: ducts.csv says {o}, the job {size}" for o in odd]
        straight = [r for r in mine if r["Item"] == "Straight"]
        cuts = sorted(float(c) for r in straight for c in r["Cut lengths (mm)"].split(";") if c.strip())
        if len(cuts) != len(real) or any(abs(a - b) > 2 for a, b in zip(cuts, sorted(real))):
            problems.append(f"{name}: ducts.csv cuts it to {'; '.join(f'{c:.0f}' for c in cuts)} mm, the model has {'; '.join(f'{c:.0f}' for c in sorted(real))}")
        total = sum(float(r["Quantity"]) for r in straight)
        if abs(total - sum(real) / 1000) > 0.003 * max(1, len(real)):
            problems.append(f"{name}: ducts.csv says {total:g} m of it, the model has {sum(real) / 1000:.3f} m")
        said = {r["Item"]: int(r["Quantity"]) for r in mine if r["Item"] != "Straight"}
        there = {**{b: bends.count(b) for b in bends}, **({"Hanger": run["hangers"]} if run["hangers"] else {})}
        problems += [f"{name}: ducts.csv lists {said.get(k, 0)} x {k}, the model has {there.get(k, 0)}" for k in sorted({*said, *there}) if said.get(k, 0) != there.get(k, 0)]
    return problems


def _not_asked(root, guid, run, floor, kind):
    """What the labels of a run may say that this job didn't make: its name and some size; the undersides of its pieces."""
    import pipeplancheck as pk
    if kind == "duct":
        said = next((t["text"] for t in pk.labels(root, "duct") if t["text"].startswith(" ".join(run["name"].split())[:34] + " ") and t["line"] == guid), "")
        return [{"text": said, "meshes": run["meshes"], "wanted": False}]
    word = "BOT" if run["tray"] else "BOD"
    return [{"text": f"{word} {round(float(np.asarray(v)[:, 2].min()) - floor)}", "meshes": [(v, f)], "wanted": False} for v, f in run["meshes"]]


def on_plan(root, runs, cut, floor, top, place, words, lines=(), kept=(), named=True):
    """What is wrong with the ducts and trays on one plan. runs: {guid: {"name", "meshes", "want" (as for measure(), None for one that the job didn't make, then with "tray")}}, all of the model's; words, lines: of
    other things, which no label may cover; kept: [guid, text] of the heights that the drawing says it had no room for."""
    import pipeplancheck as pk
    problems, seen, names, heights = [], {"overduct": set(), "overtray": set()}, {}, {}
    for cls in seen:
        drawn = pk.beams(root, cls, "line")
        for g, r in runs.items():
            tray = r["want"]["kind"] == "tray" if r["want"] else r["tray"]
            if tray == (cls == "overtray"):
                seen[cls].add(g)
                if tray and not r["want"]:
                    continue  # the air between its rails isn't known without the job
                problems += [f"{r['name']} {p}" for p in pk.outline_problems(drawn.get(g), r["meshes"] + ([_band(r["want"])] if tray else []), cut, top, place, cap=None)]
        problems += [f"a dashed outline belongs to no {'cable tray' if cls == 'overtray' else 'duct'}" for g in drawn if g not in seen[cls]]
    for g, r in runs.items():
        if not r["want"]:
            names[g], = _not_asked(root, g, r, floor, "duct")
            heights.update({(g, n): {**h, "either": [h["text"]]} for n, h in enumerate(_not_asked(root, g, r, floor, "underside"))})
            continue
        names[g] = {"text": _said(r), "meshes": r["meshes"], "wanted": named}
        for n, (z, meshes) in enumerate(_level_stretches(r["want"], r["meshes"])):
            if not floor - 1 <= z + r["want"]["height"] / 2 < top:
                continue
            paper = [np.array([place(q) for q in np.asarray(v, float)]) for v, _ in meshes]
            text = f"{'BOT' if r['want']['kind'] == 'tray' else 'BOD'} {round(z - floor)}"
            near = [f"{text[:3]} {round(z - floor + d)}" for d in (-0.1, 0.1)]  # half a millimetre may be written either way
            heights[g, n] = {"text": text, "either": near, "meshes": meshes, "wanted": named and max(np.ptp(p, axis=0).max() for p in paper) >= 10 and not any([g, t] in kept for t in near)}
    found = {k: pk.labels(root, k) for k in ("duct", "underside")}
    for t in found["underside"]:
        for h in heights.values():
            if t["text"] in h["either"]:
                h["text"] = t["text"]
    problems += pk.label_problems(found["duct"], names, floor, top, place, words, lines)
    problems += pk.label_problems(found["underside"], heights, floor, top, place, [*words, *(t["box"] for t in found["duct"])], lines)
    return problems
