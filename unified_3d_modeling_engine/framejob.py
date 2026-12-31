"""Welded frames (document_type "welded_frame"): the JSON schema, then the numbers a schema can't give: where every bar is cut, which bars are the same piece, and the cut list.

A bar has axes of its own: u across its width, v in its depth (upwards; along y for an upright bar), d from its start to its end. A cut is a plane; along the bar it is
s = at + k . (u, v). What leaves prepare() has numbers only, so the maker, the checker and the job's hash see the same frame.
"""
import importlib.util
import json
import math
from functools import lru_cache

import numpy as np
import shapely
from jsonschema import Draft202012Validator

from . import partjob
from .state import ROOT

SAME = 0.01  # mm: ends that meet, pieces that are alike
GAP = 1.0  # mm of air under the middle of a bar that stands on a round corner
SHARP = 15.0  # degrees between two bars: less than this is no joint a saw can cut
WAYS = {f"{c}{s}": np.eye(3)[i] * (1 if s == "+" else -1) for i, c in enumerate("xyz") for s in "+-"}


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "frame.schema.json").read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _framing():
    spec = importlib.util.spec_from_file_location("unified_3d_framing", ROOT / "blender" / "framing.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def section(profile):
    """A profile worked out: name, shape, width, depth, area_mm2 and what else its shape has. Its middle is the middle of the box around it."""
    if isinstance(profile, dict) and profile["shape"] == "angle":
        s = {k[:-3]: float(v) for k, v in profile.items() if k != "shape"}
        if set(s) != {"width", "depth", "wall"} or min(s.values()) <= 0:
            raise ValueError("an angle profile needs width_mm, depth_mm, wall_mm, all more than 0, and nothing else")
        if s["wall"] >= min(s["width"], s["depth"]):
            raise ValueError("the angle is thicker than its leg is long")
        return {"name": "Angle {width:g} x {depth:g} x {wall:g}".format(**s), "shape": "angle", **s, "area_mm2": s["wall"] * (s["width"] + s["depth"] - s["wall"])}
    plain = profile if isinstance(profile, str) else {k.removesuffix("_mm"): v for k, v in profile.items() if k != "corner_mm"}
    s = _framing().section(plain)
    w, d, t = s["width"], s["depth"], s.get("wall", 0)
    if s["shape"] == "box":
        usual = t * (2 if t <= 6 else 2.5 if t <= 10 else 3)  # EN 10219-2, cold formed: the outside corner; inside it is one thickness less
        r = s["corner"] = profile.get("corner_mm", min(usual, w / 2, d / 2))
        if not 0 <= r <= min(w, d) / 2:
            raise ValueError(f"corner_mm of {r:g} doesn't fit: 0 to {min(w, d) / 2:g}")
        inner = max(r - t, 0)
        area = w * d - (w - 2 * t) * (d - 2 * t) - (4 - math.pi) * (r * r - inner * inner)
    elif s["shape"] in ("pipe", "circle"):
        area = math.pi / 4 * (w * w - (w - 2 * t) ** 2 * (s["shape"] == "pipe"))
    elif s["shape"] == "i":
        area = 2 * w * s["flange"] + (d - 2 * s["flange"]) * s["web"] + (4 - math.pi) * s["radius"] ** 2
    else:
        area = w * d
    return {**s, "area_mm2": area}


def corners(s):
    """The corners of the section's outline (u, v); of a round one the box around it."""
    w, d = s["width"] / 2, s["depth"] / 2
    if s["shape"] == "angle":
        t = s["wall"]
        return np.array([[-w, -d], [w, -d], [w, t - d], [t - w, t - d], [t - w, d], [-w, d]])
    if s["shape"] == "i":
        f, b = d - s["flange"], s["web"] / 2
        return np.array([[-w, -d], [w, -d], [w, -f], [b, -f], [b, f], [w, f], [w, d], [-w, d], [-w, f], [-b, f], [-b, -f], [-w, -f]])
    return np.array([[-w, -d], [w, -d], [w, d], [-w, d]])


def reach(s, k):
    """The largest k . (u, v) in the section."""
    if s["shape"] in ("pipe", "circle"):
        return float(np.hypot(*k)) * s["width"] / 2
    r = s.get("corner", 0)
    return float((corners(s) @ k).max() - r * (abs(k[0]) + abs(k[1]) - np.hypot(*k)))


def axes(m):
    """(start, 3 x 3 with u, v, d as columns, length) of a member."""
    a, b = np.array(m["from_mm"], float), np.array(m["to_mm"], float)
    long = float(np.linalg.norm(b - a))
    d = (b - a) / long
    up = np.eye(3)[1 if abs(d[2]) > 0.999 else 2]
    v = up - (up @ d) * d
    v /= np.linalg.norm(v)
    u = np.cross(v, d)
    c, s = math.cos(math.radians(m.get("turn_deg", 0))), math.sin(math.radians(m.get("turn_deg", 0)))
    return a, np.column_stack([c * u + s * v, c * v - s * u, d]), long


def _mitre(a, b, end, bars):
    """The plane between two bars that share a corner: (a point, the way into bar a)."""
    p, into = bars[a]["ends"][end], bars[a]["into"][end]
    there = [i for i in (0, 1) if np.linalg.norm(bars[b]["ends"][i] - p) < SAME]
    if not there:
        raise ValueError(f"{a}: its {('start', 'end')[end]} and {b} don't meet in one point")
    if bars[b]["said"][there[0]] != {"mitre": a}:
        raise ValueError(f"{a} is mitred with {b}, and {b} isn't with {a} at that corner")
    other = bars[b]["into"][there[0]]
    between = math.degrees(math.acos(max(-1.0, min(1.0, float(into @ other)))))
    if between > 180 - 0.05:
        raise ValueError(f"{a} and {b} are in one line: there is nothing to mitre")
    if between < SHARP:
        raise ValueError(f"{a} and {b}: the corner is too sharp to mitre, {between:.1f} degrees; {SHARP:g} or more")
    n = (into - other) / np.linalg.norm(into - other)
    mirrored = (corners(bars[a]["section"]) @ bars[a]["axes"][:, :2].T) @ (np.eye(3) - 2 * np.outer(n, n))
    want = corners(bars[b]["section"]) @ bars[b]["axes"][:, :2].T
    round_ = {bars[x]["section"]["shape"] in ("pipe", "circle") for x in (a, b)}
    alike = {k: v for k, v in bars[a]["section"].items() if k not in ("name", "width", "depth")} == {k: v for k, v in bars[b]["section"].items() if k not in ("name", "width", "depth")}
    meets = bars[a]["section"]["width"] == bars[b]["section"]["width"] if round_ == {True} else len(want) == len(mirrored) and all(np.linalg.norm(want - q, axis=1).min() < SAME for q in mirrored)
    if not alike or not meets:
        raise ValueError(f"{a} and {b}: their sections don't meet in the mitre; the same profile, turned so that they mirror each other, does")
    return p, n


def _against(a, b, end, bars):
    """The face of bar b that bar a runs into: (a point, the way into bar a)."""
    p, into, other, name = bars[a]["ends"][end], bars[a]["into"][end], bars[b], ("start", "end")[end]
    s, (u, v, d) = other["section"], other["axes"].T
    between = math.degrees(math.acos(min(1.0, abs(float(into @ d)))))
    if between < 0.05:
        raise ValueError(f"{a} runs along {b}: it can't be cut against it")
    if between < SHARP:
        raise ValueError(f"{a} meets {b} at {between:.1f} degrees: too sharp to cut; {SHARP:g} or more")
    if s["shape"] in ("pipe", "circle"):
        raise ValueError(f"{a} against {b}: a round bar needs a saddle cut, which isn't here yet")
    off = p - other["ends"][0]
    far = max(abs(off @ u) - s["width"] / 2, abs(off @ v) - s["depth"] / 2)
    if far > SAME:
        raise ValueError(f"{a}: its {name} is {far:.1f} mm away from {b}; end it on the middle line of {b} or at least inside it")
    past = max(-(off @ d), off @ d - other["long"])
    if past > max(s["width"], s["depth"]):
        raise ValueError(f"{a}: its {name} is {past:.1f} mm past the end of {b}")
    faces = sorted((float((h - off @ n) / (n @ into)), i, n, h) for i, (n, h) in enumerate([(u, s["width"] / 2), (-u, s["width"] / 2), (v, s["depth"] / 2), (-v, s["depth"] / 2)])
                   if n @ into > 1e-9)  # how far along bar a until it is out of bar b on each side: the first is where it comes out
    if len(faces) > 1 and faces[1][0] - faces[0][0] < 1e-6:
        raise ValueError(f"{a} meets an edge of {b}, not a face: turn one of them")
    far, i, n, h = faces[0]
    beside, half = (v, s["depth"] / 2) if i < 2 else (u, s["width"] / 2)
    r = s.get("corner", 0)
    past = abs((off + into * far) @ beside) - (half - r)  # how far into the round corner the middle line comes out
    if past > 0 and (r - math.sqrt(max(r * r - past * past, 0)) > GAP or past > reach(bars[a]["section"], beside @ bars[a]["axes"][:, :2])):
        raise ValueError(f"{a} comes out of {b} at its round corner, where only half of it would touch: move its {name}, or turn one of them")
    if s["shape"] == "i" and i < 2 or s["shape"] == "angle" and i in (0, 2):
        raise ValueError(f"{a} against {b}: on this side it needs a notch to reach the metal, which isn't here yet; weld it to {'a flange' if s['shape'] == 'i' else 'the closed side'}, or put a plate there")
    return other["ends"][0] + n * h, n


def _along(bar, plane):
    """A cut along the bar: (s at its middle line, k)."""
    q, n = plane
    n = bar["axes"].T @ n
    return float((bar["axes"].T @ (q - bar["ends"][0])) @ n / n[2]), -n[:2] / n[2]


def _size(s, long, degrees):
    """What the parts list calls a bar."""
    cuts = "" if max(degrees) < 0.05 else ", " + "/".join(f"{round(d, 1):g}\u00b0" for d in degrees)
    return f"{s['name']} x {round(long, 1):g}{cuts}"


def _turns(s, a, b):
    """The ways a bar of this section can be put on itself: (what it does to (u, v), end for end?)."""
    def about(t):
        return np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])

    def flip(t):
        return np.array([[math.cos(2 * t), math.sin(2 * t)], [math.sin(2 * t), -math.cos(2 * t)]])
    if s["shape"] in ("pipe", "circle"):
        def way(k):
            return math.atan2(k[1], k[0]) if np.hypot(*k) > 1e-6 else 0.0
        yield from ((about(way(q) - way(p)), False) for p, q in zip(a, b))
        yield from ((flip((way(q) + way(-p)) / 2), True) for p, q in zip(a[::-1], b))
        return
    outline = corners(s)
    for quarter in range(4):
        for m, over in ((about(quarter * math.pi / 2), False), (flip(quarter * math.pi / 4), True)):
            if all(np.linalg.norm(outline - q, axis=1).min() < 1e-6 for q in outline @ m.T):
                yield m, over


def same_piece(s, one, two):
    """How to put piece one on piece two (turn, shift along the bar), or None. A piece: its two cuts [(at, k), (at, k)]. Never mirrored: that is another piece."""
    size = max(s["width"], s["depth"]) / 2
    for m, over in _turns(s, [k for _, k in one], [k for _, k in two]):
        there = [(-at, -(m @ k)) for at, k in reversed(one)] if over else [(at, m @ k) for at, k in one]
        shift = two[0][0] - there[0][0]
        if abs(there[1][0] + shift - two[1][0]) < SAME and all(np.abs(p[1] - q[1]).max() * size < SAME for p, q in zip(there, two)):
            turn = np.eye(3)
            turn[:2, :2], turn[2, 2] = m, -1 if over else 1
            return turn, shift
    return None


def _bars(out, sections):
    bars = {}
    for m in out["members"]:
        if m["profile"] not in sections:
            raise ValueError(f"{m['name']}: there is no profile {m['profile']!r}")
        if math.dist(m["from_mm"], m["to_mm"]) < 1:
            raise ValueError(f"{m['name']}: it has no length")
        a, turn, long = axes(m)
        bars[m["name"]] = {"ends": (a, a + turn[:, 2] * long), "into": (turn[:, 2], -turn[:, 2]), "axes": turn, "long": long, "section": sections[m["profile"]],
                           "said": (m.get("start", "square"), m.get("end", "square"))}
    return bars


def _cut(m, bars):
    name, bar = m["name"], bars[m["name"]]
    cuts = []
    for end, said in enumerate(bar["said"]):
        if said == "square":
            cuts.append((bar["ends"][end], bar["into"][end]))
            continue
        (kind, other), = said.items()
        if other == name:
            raise ValueError(f"{name}: it can't be cut against itself")
        if other not in bars:
            raise ValueError(f"{name}: there is no member {other!r}")
        cuts.append((_mitre if kind == "mitre" else _against)(name, other, end, bars))
    (s, ks), (e, ke) = bar["cuts"] = [_along(bar, c) for c in cuts]
    if e - s - reach(bar["section"], ks - ke) < 1:
        raise ValueError(f"{name}: nothing is left of it between its two cuts")
    m["cuts"] = [{"at": (bar["ends"][0] + bar["axes"][:, 2] * at).tolist(), "into": n.tolist()} for (at, _), (_, n) in zip(bar["cuts"], cuts)]
    return e + reach(bar["section"], ke) - s + reach(bar["section"], -ks)


def _way(said):
    n = WAYS[said] if isinstance(said, str) else np.array(said, float)
    if np.linalg.norm(n) < 1e-9:
        raise ValueError("a direction of no length")
    return n / np.linalg.norm(n)


def _plate(p):
    try:
        n, x = _way(p["faces"]), _way(p["along"])
    except ValueError as exc:
        raise ValueError(f"{p['name']}: {exc}") from exc
    if abs(n @ x) > 1e-6:
        raise ValueError(f"{p['name']}: along must lie in the plate, square to the way it faces")
    if p["thickness_mm"] <= 0:
        raise ValueError(f"{p['name']}: thickness_mm must be more than 0")
    whole = shapely.Polygon(p["outline_mm"])
    if not whole.is_valid or whole.area < 1:
        raise ValueError(f"{p['name']}: its outline crosses itself or has no area")
    holes, area = [], whole.area
    for i, h in enumerate(p.get("holes", []), 1):
        one = shapely.Point(h["at_mm"]).buffer(h["diameter_mm"] / 2) if h["diameter_mm"] > 0 else None
        if one is None or not whole.contains(one) or any(one.intersects(o) for o in holes):
            raise ValueError(f"{p['name']}: hole {i} has no size, runs over the edge or into another hole")
        holes.append(one)
        area -= math.pi * h["diameter_mm"] ** 2 / 4
    p["turn"], p["area_mm2"] = np.column_stack([x, np.cross(n, x), n]).tolist(), area
    return whole.difference(shapely.union_all(holes)) if holes else whole


def _same_plate(one, two):
    """How to put one plate's shape on another (3 x 3, shift in the plate), or None. A plate can be turned over."""
    for quarter in range(4):
        c, s = round(math.cos(quarter * math.pi / 2)), round(math.sin(quarter * math.pi / 2))
        for side in (1, -1):
            m = np.array([[c, -s * side], [s, c * side]])
            there = shapely.transform(one, lambda q, m=m: q @ m.T)
            shift = np.array(two.bounds[:2]) - there.bounds[:2]
            if shapely.transform(there, lambda q, by=shift: q + by).symmetric_difference(two).area < SAME * two.length:
                turn = np.eye(3)
                turn[:2, :2], turn[2, 2] = m, side
                return turn, shift
    return None


def _pieces(out, bars, longs, shapes):
    """The cut list, and for every item which piece it is and where that piece goes: the first of its kind, turned and moved."""
    pieces, kept, items = [], [], []
    for m in out["members"]:
        bar = bars[m["name"]]
        for piece, (kind, s, cuts) in zip(pieces, kept):
            found = same_piece(s, cuts, bar["cuts"]) if kind == "bar" and s == bar["section"] else None
            if found:
                break
        else:
            degrees = [math.degrees(math.atan(np.hypot(*k))) for _, k in bar["cuts"]]
            long = longs[m["name"]]
            piece, found = {"mark": str(len(pieces) + 1), "kind": "bar", "size": _size(bar["section"], long, degrees),
                            "profile": bar["section"]["name"], "length_mm": long, "cuts_deg": degrees, "first": m["name"], "qty": 0}, (np.eye(3), 0.0)
            pieces.append(piece)
            kept.append(("bar", bar["section"], bar["cuts"]))
        piece["qty"] += 1
        items.append({"name": m["name"], "mark": piece["mark"], "turn": (bar["axes"] @ found[0]).tolist(), "move": (bar["ends"][0] + bar["axes"][:, 2] * found[1]).tolist()})
    for p in out.get("plates", []):
        shape, turn, thick = shapes[p["name"]], np.array(p["turn"]), p["thickness_mm"]
        for piece, (kind, t, other) in zip(pieces, kept):
            found = _same_plate(other, shape) if kind == "plate" and t == thick else None
            if found:
                break
        else:
            x0, y0, x1, y1 = shape.bounds
            piece, found = {"mark": str(len(pieces) + 1), "kind": "plate", "size": f"Plate {thick:g} x {x1 - x0:.6g} x {y1 - y0:.6g}", "first": p["name"], "qty": 0}, (np.eye(3), np.zeros(2))
            pieces.append(piece)
            kept.append(("plate", thick, shape))
        piece["qty"] += 1
        lift = thick if found[0][2, 2] < 0 else 0.0  # turned over: its other side comes to lie where the first one was
        items.append({"name": p["name"], "mark": piece["mark"], "turn": (turn @ found[0]).tolist(), "move": (np.array(p["at_mm"], float) + turn @ np.array([*found[1], lift])).tolist()})
    seen = {}
    for piece in pieces:  # the parts list goes by names, and each has to be the only one
        seen[piece["size"]] = seen.get(piece["size"], 0) + 1
        piece["part"] = piece["size"] + (f" ({chr(64 + seen[piece['size']])})" if [p["size"] for p in pieces].count(piece["size"]) > 1 else "")
    return pieces, items


def prepare(job):
    """(the job in plain numbers, problems). Only a job without problems may be made."""
    problems = [w for err in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in partjob._said(err)]
    if problems:
        return None, problems
    env = {}
    for name, value in job.get("parameters", {}).items():
        env[name] = partjob._numbers(value, env, f"parameters/{name}", problems)
    out = {**json.loads(json.dumps(job)), "parameters": env}
    for key in ("frame", "profiles", "members", "plates", "outputs", "validation"):
        if key in out:
            out[key] = partjob._numbers(out[key], env, key, problems)
    names = [i["name"] for i in out["members"] + out.get("plates", [])]
    problems += [f"two items are called {n!r}" for n in dict.fromkeys(names) if names.count(n) > 1]
    sections = {}
    for name, profile in out["profiles"].items():
        try:
            sections[name] = section(profile)
        except ValueError as exc:
            problems.append(f"profile {name}: {exc}")
    if problems:
        return out, problems
    try:
        bars = _bars(out, sections)
    except ValueError as exc:
        return out, [str(exc)]
    longs, shapes = {}, {}
    for one, to, work in [(m, longs, lambda m: _cut(m, bars)) for m in out["members"]] + [(p, shapes, _plate) for p in out.get("plates", [])]:
        try:
            to[one["name"]] = work(one)
        except ValueError as exc:
            problems.append(str(exc))
    if problems:
        return out, list(dict.fromkeys(problems))
    out["sections"] = sections
    out["pieces"], out["items"] = _pieces(out, bars, longs, shapes)
    # The STEP file, the parts list and the drawing are those of an assembly: every piece is a part, every bar and plate an item
    out["assembly"] = {k: out["frame"][k] for k in ("name", "number") if k in out["frame"]}
    out["parts"] = {p["part"]: {"number": "", **({"material": out["frame"]["material"]} if "material" in out["frame"] else {})} for p in out["pieces"]}
    of = {p["mark"]: p["part"] for p in out["pieces"]}
    out["steps"] = [{"op": "place", "name": i["name"], "of": of[i["mark"]]} for i in out["items"]]
    if out["outputs"].get("drawing"):  # nothing comes off a welded frame, so nothing is drawn apart
        spec = out["outputs"]["drawing"]
        out["outputs"]["drawing"] = {"views": ["front", "top", "right"], **(spec if isinstance(spec, dict) else {}), "exploded": False}
    return out, []
