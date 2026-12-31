"""Part jobs (document_type "part"): the JSON schema, then parameters worked out to plain numbers, holes given their drill, and the rules a schema can't say.

What leaves prepare() has numbers only: the maker, the checker and the job's hash all see the same part.
"""
import json
import math
from functools import lru_cache

import shapely
from jsonschema import Draft202012Validator

from . import loops
from .state import ROOT

SHAPES = ("circle_mm", "rect_mm", "slot_mm", "hexagon_mm", "polygon_mm", "path_mm")
THIRD = {"xy": "z", "xz": "y", "yz": "x"}
# thread: (pitch, clearance hole close, normal, loose). Clearance: ASME B18.2.8 as listed at amesweb.info; the drill is the diameter less the coarse pitch, to 0.1 mm.
THREADS = {"M3": (0.5, 3.2, 3.4, 3.6), "M4": (0.7, 4.3, 4.5, 4.8), "M5": (0.8, 5.3, 5.5, 5.8), "M6": (1, 6.4, 6.6, 7), "M8": (1.25, 8.4, 9, 10), "M10": (1.5, 10.5, 11, 12),
           "M12": (1.75, 13, 13.5, 14.5), "M16": (2, 17, 17.5, 18.5), "M20": (2.5, 21, 22, 24), "M24": (3, 25, 26, 28), "M30": (3.5, 31, 33, 35)}
FITS = ("close", "normal", "loose")
MOST_PLACES = 2000


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "part.schema.json").read_text(encoding="utf-8")))


def _said(err):
    """A schema error in the words of the feature's own op."""
    if err.validator == "oneOf" and isinstance(err.instance, dict):
        if "op" in err.instance:
            branches = {}
            for sub in err.context:
                branches.setdefault(sub.relative_schema_path[0], []).append(sub)
            for subs in branches.values():
                if not any(list(s.relative_path) == ["op"] for s in subs):
                    return [w for s in subs for w in _said(s)]
            ops = ", ".join(b["properties"]["op"]["const"] for b in err.validator_value)
            return [f"{'/'.join(map(str, err.absolute_path))}: unknown op {err.instance['op']!r} (ops: {ops})"]
        if set(err.instance) - {"param", "expr"}:  # the kind most likely meant: the one with the fewest things wrong
            kinds = {}
            for sub in err.context:
                kinds.setdefault(sub.relative_schema_path[0], []).append(sub)
            return [w for s in min(kinds.values(), key=lambda subs: sum(1 + len(s.message) / 1e4 for s in subs)) for w in _said(s)]
        return [f"{'/'.join(map(str, err.absolute_path))}: a number, {{\"param\": name}} or {{\"expr\": \"...\"}} belongs here"]
    if err.validator == "anyOf" and isinstance(err.instance, dict):  # true or an object: what is wrong with the object
        inner = [w for s in err.context if s.validator != "type" or s.absolute_path != err.absolute_path for w in _said(s)]
        if inner:
            return inner
    return [f"{'/'.join(map(str, err.absolute_path)) or '(root)'}: {err.message[:300]}"]


def _drill(thread):
    return round(int(thread[1:]) - THREADS[thread][0] + 1e-9, 1)


def _numbers(value, env, where, problems):
    if isinstance(value, dict):
        if set(value) == {"param"}:
            if value["param"] not in env:
                problems.append(f"{where}: there is no parameter {value['param']!r}")
            return env.get(value["param"], 1.0)
        if set(value) == {"expr"}:
            try:
                out = loops.evaluate(value["expr"], env)
                if isinstance(out, str):
                    raise loops.ExprError("a number is needed, not a word")
                return out
            except loops.ExprError as exc:
                problems.append(f"{where}: {value['expr']!r}: {exc}")
                return 1.0
        return {k: _numbers(v, env, f"{where}/{k}", problems) for k, v in value.items()}
    if isinstance(value, list):
        return [_numbers(v, env, f"{where}/{i}", problems) for i, v in enumerate(value)]
    return value


def places(f):
    """The places [(u, v)] of a hole or a shape: at_mm, a ring or a grid."""
    if "ring" in f:
        r, n = f["ring"], int(f["ring"]["count"])
        (cu, cv), start = r.get("at_mm", (0, 0)), r.get("start_deg", 0)
        turn = [math.radians(start + 360 * i / n) for i in range(n)]
        return [[round(cu + r["diameter_mm"] / 2 * math.cos(a), 9), round(cv + r["diameter_mm"] / 2 * math.sin(a), 9)] for a in turn]
    if "grid" in f:
        (nu, nv), (su, sv), (cu, cv) = f["grid"]["count"], f["grid"]["step_mm"], f["grid"].get("at_mm", (0, 0))
        return [[cu + (i - (nu - 1) / 2) * su, cv + (j - (nv - 1) / 2) * sv] for j in range(int(nv)) for i in range(int(nu))]
    return f["at_mm"]


def _spots(f, what, need):
    """Problems with where something goes."""
    given = [k for k in ("at_mm", "ring", "grid") if k in f]
    if len(given) > 1 or (need and not given):
        return [f"{what}: give one of at_mm, ring and grid"]
    counts = [f["ring"]["count"]] if "ring" in f else f["grid"]["count"] if "grid" in f else []
    if any(c != int(c) or c < 1 for c in counts) or math.prod(counts) > MOST_PLACES:
        return [f"{what}: count must be a whole number of 1 or more, {MOST_PLACES} places at most"]
    return []


def _outline(s):
    """polygon_mm or path_mm as points, arcs in 24 steps, for the test that it doesn't cross itself."""
    if "polygon_mm" in s:
        return s["polygon_mm"]
    out = []
    for p in s["path_mm"]:
        if isinstance(p, dict):
            out += arc(out[-1], p["through"], p["to"], 24)[1:]
        else:
            out.append(p)
    return out


def arc(a, b, c, steps):
    """Points on the arc from a through b to c, or None when they are in line."""
    (ax, ay), (bx, by), (cx, cy) = a, b, c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    t0, t1, t2 = (math.atan2(y - uy, x - ux) for x, y in (a, b, c))
    span, mid = (t2 - t0) % math.tau, (t1 - t0) % math.tau
    if mid > span:
        span -= math.tau
    r = math.hypot(ax - ux, ay - uy)
    return [[ux + r * math.cos(t0 + span * i / steps), uy + r * math.sin(t0 + span * i / steps)] for i in range(steps + 1)]


def _shape(s, what):
    kinds = [k for k in SHAPES if k in s]
    if len(kinds) != 1:
        return [f"{what}: each of the shapes is one of {', '.join(SHAPES)}; this one has {', '.join(kinds) or 'none'}"]
    kind, out = kinds[0], _spots(s, what, False)
    if kind in ("polygon_mm", "path_mm"):
        if kind == "path_mm":
            if isinstance(s[kind][0], dict):
                return [f"{what}: path_mm starts with a point"]
            at = s[kind][0]
            for p in s[kind][1:]:
                if isinstance(p, dict) and arc(at, p["through"], p["to"], 2) is None:
                    return [f"{what}: an arc's points are in line"]
                at = p["to"] if isinstance(p, dict) else p
        ring = shapely.Polygon(_outline(s))
        if ring.area < 1e-6 or not ring.is_valid:
            out.append(f"{what}: its outline crosses itself or has no area")
        if "corner_mm" in s:
            out.append(f"{what}: corner_mm is for rect_mm; draw other corners as arcs, or fillet them")
        return out
    sizes = s[kind] if isinstance(s[kind], list) else [s[kind]]
    if min(sizes) <= 0:
        return out + [f"{what}: {kind} must be more than 0"]
    if kind == "slot_mm" and sizes[0] <= sizes[1]:
        out.append(f"{what}: slot_mm is its length over all, then its width: the length must be more")
    if "corner_mm" in s and (kind != "rect_mm" or not 0 < s["corner_mm"] < min(sizes) / 2):
        out.append(f"{what}: corner_mm is for rect_mm, more than 0 and less than half its shorter side")
    return out


def _hole(f, what):
    out = _spots(f, what, True)
    sized = [k for k in ("diameter_mm", "for", "thread") if k in f]
    if len(sized) != 1:
        return out + [f"{what}: give one of diameter_mm, for (a bolt) and thread"]
    named = f.get("for") or f.get("thread")
    if named and named not in THREADS:
        return out + [f"{what}: {named} isn't in the table ({', '.join(THREADS)}); give diameter_mm"]
    if "for" in f:
        f["diameter_mm"] = THREADS[named][1 + FITS.index(f.setdefault("fit", "normal"))]
    elif "fit" in f:
        out.append(f"{what}: fit goes with `for`")
    if "thread" in f:
        f["diameter_mm"] = _drill(named)
    if ("depth_mm" in f) == ("through" in f):
        return out + [f"{what}: give depth_mm or through"]
    d = f["diameter_mm"]
    if d <= 0 or f.get("depth_mm", 1) <= 0:
        out.append(f"{what}: diameter_mm and depth_mm must be more than 0")
    if "thread_mm" in f and ("thread" not in f or not 0 < f["thread_mm"] <= f.get("depth_mm", math.inf)):
        out.append(f"{what}: thread_mm goes with thread and is at most the hole's depth")
    if "depth_mm" in f and not 60 <= f.setdefault("point_deg", 118) <= 180:
        out.append(f"{what}: point_deg is 60 to 180")
    if "counterbore" in f and "countersink" in f:
        out.append(f"{what}: counterbore or countersink, not both")
    if "counterbore" in f and not (f["counterbore"]["diameter_mm"] > d and 0 < f["counterbore"]["depth_mm"] < f.get("depth_mm", math.inf)):
        out.append(f"{what}: the counterbore must be wider than the hole ({d:g} mm) and less deep")
    if "countersink" in f and not (f["countersink"]["diameter_mm"] > d and 30 <= f["countersink"].setdefault("angle_deg", 90) < 180):
        out.append(f"{what}: the countersink must be wider than the hole ({d:g} mm), its angle 30 to 180")
    elif "countersink" in f:
        deep = (f["countersink"]["diameter_mm"] - d) / 2 / math.tan(math.radians(f["countersink"]["angle_deg"] / 2))
        if deep >= f.get("depth_mm", math.inf):
            out.append(f"{what}: its countersink would be {deep:.1f} mm deep, the hole is only {f['depth_mm']:g}")
    return out


def _feature(f, what):
    op, out = f["op"], []
    if op in ("extrude", "loft") and not f["to_mm"] - f["from_mm"] > 1e-6:
        out.append(f"{what}: from_mm and to_mm: to_mm must be the greater")
    for i, s in enumerate(f.get("shapes", ())):
        out += _shape(s, f"{what}, shapes/{i}")
    if "shapes" in f and all(s.get("cut") for s in f["shapes"]):
        out.append(f"{what}: every one of its shapes is a cut")
    if op == "loft":
        kinds = []
        for end in ("start", "end"):
            out += _shape(f[end], f"{what}, {end}")
            kinds.append(next((k for k in SHAPES if k in f[end]), None))
            if any(k in f[end] for k in ("corner_mm", "turn_deg", "path_mm", "slot_mm")):
                out.append(f"{what}: a loft goes between circles, rectangles, hexagons or polygons, without corner_mm or turn_deg")
        if kinds[0] != kinds[1] or (kinds[0] == "polygon_mm" and len(f["start"]["polygon_mm"]) != len(f["end"]["polygon_mm"])):
            out.append(f"{what}: start and end must be the same kind of shape, polygons with as many corners")
    if op == "revolve":
        f.setdefault("axis_at_mm", 0)
        if f["axis"] not in f["on"]:
            out.append(f"{what}: the axis must lie in the plane {f['on']}")
        if not 0 < f.setdefault("angle_deg", 360) <= 360:
            out.append(f"{what}: angle_deg is more than 0 and at most 360")
    if op == "sweep":
        if f["diameter_mm"] <= 0 or not 0 < f.get("bore_mm", f["diameter_mm"] / 2) < f["diameter_mm"]:
            out.append(f"{what}: diameter_mm must be more than 0 and bore_mm less than it")
        out += _bends(f, what)
    if op == "hole":
        out += _hole(f, what)
    if op in ("fillet", "chamfer", "shell") and f[{"fillet": "radius_mm", "chamfer": "size_mm", "shell": "wall_mm"}[op]] <= 0:
        out.append(f"{what}: its size must be more than 0")
    return out


def _bends(f, what):
    path, bend, out = f["path_mm"], f.get("bend_mm", 0), []
    ways = []
    for a, b in zip(path, path[1:]):
        long = math.dist(a, b)
        if long < 1e-6:
            return [f"{what}: two points of path_mm are the same"]
        ways.append(([(q - p) / long for p, q in zip(a, b)], long))
    if len(ways) > 1 and bend < f["diameter_mm"] / 2:
        out.append(f"{what}: a path with corners needs bend_mm of at least half the diameter")
    used = [0.0] * len(ways)
    for i, ((d1, _), (d2, _)) in enumerate(zip(ways, ways[1:])):
        turn = math.acos(max(-1.0, min(1.0, sum(p * q for p, q in zip(d1, d2)))))
        if turn > math.radians(179):
            return out + [f"{what}: its path turns straight back at point {i + 2}"]
        for k in (i, i + 1):
            used[k] += bend * math.tan(turn / 2)
    return out + [f"{what}: no room for the bends between points {i + 1} and {i + 2}" for i, u in enumerate(used) if u > ways[i][1] + 1e-6]


def _strength(job):
    s, out = job.get("strength"), []
    if not s:
        return []
    m = s["material"]
    if m["e_mpa"] <= 0 or m["yield_mpa"] <= 0 or not 0 <= m["poisson"] <= 0.49:
        out.append("strength/material: e_mpa and yield_mpa must be more than 0, poisson 0 to 0.49")
    if s.get("own_weight") and "density_kg_m3" not in job["part"].get("material", {}):
        out.append("strength: own_weight needs the material's density_kg_m3")
    if not s["held"]:
        out.append("strength: say in held which faces hold the part")
    if not s["loads"] and not s.get("own_weight"):
        out.append("strength: there is no load")
    names = [q["name"] for q in s["loads"]]
    out += [f"strength: two loads are called {n!r}" for n in dict.fromkeys(names) if names.count(n) > 1]
    for q in s["loads"]:
        if ("force_n" in q) == ("pressure_mpa" in q):
            out.append(f"strength, {q['name']}: give force_n or pressure_mpa")
    for q in [*s["held"], *s["loads"]]:
        name = q["faces"].get("hole")
        if name and not any(f["op"] == "hole" and f["name"] == name for f in job["features"]):
            out.append(f"strength: there is no hole {name!r}")
    for k in ("safety", "most_move_mm"):
        if s.get(k, 1) <= 0:
            out.append(f"strength: {k} must be more than 0")
    return out


def _list(x):
    return x if isinstance(x, list) else [x]


def prepare(job):
    """(the job in plain numbers, problems). Only a job without problems may be made."""
    problems = [w for err in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in _said(err)]
    if problems:
        return None, problems
    env = {}
    for name, value in job.get("parameters", {}).items():
        env[name] = _numbers(value, env, f"parameters/{name}", problems)
    out = {**json.loads(json.dumps(job)), "parameters": env}
    for key in ("part", "features", "outputs", "validation", "strength"):
        if key in out:
            out[key] = _numbers(out[key], env, key, problems)
    if problems:
        return out, problems
    names = [f["name"] for f in out["features"]]
    problems += [f"two features are called {n!r}" for n in dict.fromkeys(names) if names.count(n) > 1]
    if out["features"][0]["op"] not in ("extrude", "revolve", "loft", "sweep") or out["features"][0].get("mode", "add") != "add":
        problems.append(f"{names[0]}: the first feature must add something to begin with: an extrude, revolve, loft or sweep")
    for f in out["features"]:
        problems += _feature(f, f["name"])
    wanted = out.get("validation", {}).get("print")
    if wanted and not out["outputs"].get("stl"):
        problems.append("validation/print: a part for a 3D printer needs its file too: say \"stl\": true in outputs")
    if isinstance(wanted, dict):
        problems += [f"validation/print: {k} must be more than 0" for k in ("nozzle_mm", "bed_mm") if k in wanted and min(_list(wanted[k])) <= 0]
    problems += _strength(out)
    asked = out["outputs"].get("drawing")
    if isinstance(asked, dict):
        problems += [f"outputs/drawing/tolerances: there is no feature {t['of']!r}" for t in asked.get("tolerances", []) if t["of"] not in names]
        cuts = [s["name"] for s in asked.get("sections", [])]
        problems += [f"outputs/drawing/sections: two are called {n}" for n in dict.fromkeys(cuts) if cuts.count(n) > 1]
    return out, problems
