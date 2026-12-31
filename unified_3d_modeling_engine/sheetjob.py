"""Sheet metal jobs (document_type "sheet_metal"): the JSON schema, then the numbers a schema can't give: how much metal a bend takes, where each wall may begin and
end beside its neighbours, the notches that keep a bend from tearing, and where every panel lies on the flat sheet.

A panel has coordinates of its own (u, v). A wall's u is the coordinate its parent has along the edge, its v runs away from the parent, 0 at the outside corner. What leaves
prepare() has numbers only, so the maker, the checker and the job's hash see the same part.
"""
import json
import math
from functools import lru_cache

import shapely
from jsonschema import Draft202012Validator
from shapely import affinity

from . import partjob
from .state import ROOT

SMALL = 1e-6
NAMED = ("bottom", "right", "top", "left")


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "sheet.schema.json").read_text(encoding="utf-8")))


def neutral(r, t, k=None):
    """How far the line that keeps its length lies from the inside of a bend. DIN 6935: half the thickness times 0.65 + 0.5 log10(r / t), 1 at most."""
    return t * (k if k is not None else min(0.65 + 0.5 * math.log10(r / t), 1) / 2)


def shapes(s):
    """A cut as areas, one for each of its places."""
    if "circle_mm" in s:
        one = shapely.Point(0, 0).buffer(s["circle_mm"] / 2, 32)
    elif "rect_mm" in s:
        (w, h), c = s["rect_mm"], s.get("corner_mm", 0)
        one = shapely.box(c - w / 2, c - h / 2, w / 2 - c, h / 2 - c)
        one = one.buffer(c, 16) if c else one
    elif "slot_mm" in s:
        long, wide = s["slot_mm"]
        one = shapely.LineString([((wide - long) / 2, 0), ((long - wide) / 2, 0)]).buffer(wide / 2, 16)
    elif "hexagon_mm" in s:
        r = s["hexagon_mm"] / math.sqrt(3)
        one = shapely.Polygon([(r * math.cos(math.radians(60 * i)), r * math.sin(math.radians(60 * i))) for i in range(6)])
    else:
        one = shapely.Polygon(partjob._outline(s))
    one = affinity.rotate(one, s.get("turn_deg", 0), origin=(0, 0))
    at = partjob.places(s) if "ring" in s or "grid" in s else [s.get("at_mm", (0, 0))]
    return [affinity.translate(one, *p) for p in at]


class Edge:
    """A side of a panel: a point on it is origin + along * s, for s from lo to hi; away points off the panel."""

    def __init__(self, origin, along, away, lo, hi):
        self.origin, self.along, self.away, self.lo, self.hi = origin, along, away, lo, hi

    def at(self, s, w):
        return tuple(o + a * s + m * w for o, a, m in zip(self.origin, self.along, self.away))

    def band(self, a, b, deep, out=0.0):
        """The strip along the edge from a to b, from `deep` inside to `out` outside."""
        return shapely.Polygon([self.at(a, -deep), self.at(b, -deep), self.at(b, out), self.at(a, out)])


def _edge(parent, which):
    ring = parent["outline_mm"]
    if parent.get("numbered"):
        if not isinstance(which, (int, float)) or which != int(which) or not 1 <= which <= len(ring):
            return None
        a, b = ring[int(which) - 1], ring[int(which) % len(ring)]
        long = math.dist(a, b)
        along = tuple((q - p) / long for p, q in zip(a, b))
        turned = 1 if shapely.Polygon(ring).exterior.is_ccw else -1
        return Edge(tuple(a), along, (along[1] * turned, -along[0] * turned), 0.0, long)
    if which not in NAMED or ("on" in parent and which == "bottom"):
        return None
    (x0, y0), (x1, y1) = ring[0], ring[2]
    return {"bottom": Edge((0, y0), (1, 0), (0, -1), x0, x1), "top": Edge((0, y1), (1, 0), (0, 1), x0, x1),
            "left": Edge((x0, 0), (0, 1), (-1, 0), y0, y1), "right": Edge((x1, 0), (0, 1), (1, 0), y0, y1)}[which]


def _bend(p, sheet, what):
    """The numbers of a wall's bend, and what is wrong with them."""
    t, r, a = sheet["thickness_mm"], p.setdefault("bend_mm", sheet["bend_mm"]), p.setdefault("angle_deg", 90)
    p.setdefault("turn", "up")
    if r <= 0:
        return [f"{what}: bend_mm, the radius inside the bend, must be more than 0"]
    if not 5 <= a <= 135:
        return [f"{what}: angle_deg is how far the wall is bent up from flat, 5 to 135"]
    turn = math.radians(a)
    p["setback_mm"] = (r + t) * math.tan(turn / 2)
    p["allowance_mm"] = turn * (r + neutral(r, t, sheet.get("k_factor")))
    if p["length_mm"] <= p["setback_mm"] + 0.1:
        return [f"{what}: length_mm is from the outside corner to the free edge; the bend alone takes {p['setback_mm']:.2f} mm of it"]
    return []


def _spans(line):
    return [g for g in getattr(line, "geoms", [line]) if g.geom_type == "LineString" and g.length > SMALL]


def _areas(shape):
    return [g for g in getattr(shape, "geoms", [shape]) if g.geom_type == "Polygon" and g.area > SMALL]


def _along(e, p):
    return sum((c - o) * a for c, o, a in zip(p, e.origin, e.along))


def _place(parent, core, walls, relief):
    """Where the walls on one parent begin and end, and their notches. Returns the problems; the parent's own flat area goes to parent["core"]."""
    out, bands = [], {}
    own = parent.get("setback_mm")  # the parent's own bend ends here
    edges = {w["name"]: _edge(parent, w["edge"]) for w in walls}
    for w in walls:
        e = edges[w["name"]]
        bands[w["name"]] = e.band(w.get("from_mm", e.lo), w.get("to_mm", e.hi), w["setback_mm"], SMALL)
    for w in walls:
        e, deep, name = edges[w["name"]], w["setback_mm"], w["name"]
        for o in walls:
            if o is not w and o["edge"] == w["edge"] and o["name"] > name and bands[name].intersection(bands[o["name"]]).area > SMALL:
                return [f"{name} and {o['name']} are on the same edge ({w['edge']}) of {parent['name']} and overlap: give each its from_mm and to_mm"]
        free = core.difference(shapely.unary_union([bands[o["name"]] for o in walls if o is not w])) if len(walls) > 1 else core
        spans = []
        for g in _spans(free.intersection(shapely.LineString([e.at(e.lo, -deep - SMALL), e.at(e.hi, -deep - SMALL)]))):
            ends = sorted(_along(e, p) for p in g.coords)
            a, b = ends[0], ends[-1]
            if own is not None and abs(e.at(a, 0)[1] - own) < 1e-4:  # beside its parent's bend: a notch between the two
                a += relief
            if b - a > SMALL:
                spans.append((a, b))
        if not spans:
            out.append(f"{name}: there is no room for its bend on {parent['name']}: a bend there takes {deep:.2f} mm off the edge")
            continue
        a, b = max(spans, key=lambda s: s[1] - s[0])
        if "from_mm" in w or "to_mm" in w:
            f, g = w.get("from_mm", a), w.get("to_mm", b)
            if not any(p - 1e-4 <= f < g <= q + 1e-4 for p, q in spans):
                out.append(f"{name}: from_mm to to_mm must lie within {' or '.join(f'{p:.2f} to {q:.2f}' for p, q in spans)} on this edge; it is {f:g} to {g:g}")
                continue
            a, b = f, g
        w["from_mm"], w["to_mm"] = a, b
        w["edge_mm"] = {"origin": list(e.origin), "along": list(e.along), "away": list(e.away)}
        bands[name] = e.band(a, b, deep, SMALL)
    if out:
        return out
    left = core.difference(shapely.unary_union(list(bands.values()))) if walls else core
    cut = []
    for w in walls:
        w["notches_mm"] = []
    for g in _areas(left):  # a corner that two bends cut off
        for w in walls:
            e = edges[w["name"]]
            if e.band(e.lo - 1, e.hi + 1, w["setback_mm"] + 1e-5, 1e-3).contains(g) and len(_areas(left)) > 1:
                along = [_along(e, p) for p in g.exterior.coords]
                w["notches_mm"].append([min(along), max(along), w["setback_mm"]])
                left = left.difference(e.band(*w["notches_mm"][-1], SMALL))
                break
    for w in walls:
        e, deep = edges[w["name"]], w["setback_mm"]
        for s, way in ((w["from_mm"], -1), (w["to_mm"], 1)):
            far = s + way * 1e4
            beside = left.intersection(e.band(min(s, far), max(s, far), deep, SMALL))
            foot = shapely.LineString([e.at(s, -deep), e.at(s, 0)])
            piece = [g for g in _areas(beside) if g.distance(foot) < 1e-4]
            if not piece:
                continue
            reach = max(abs(_along(e, p) - s) for g in piece for p in g.exterior.coords)
            wide, down = (reach, deep) if reach <= 2.5 * relief else (relief, deep + relief)
            w["notches_mm"].append([min(s, s + way * wide), max(s, s + way * wide), down])
            cut.append(e.band(*w["notches_mm"][-1], SMALL))
    left = shapely.set_precision(left.difference(shapely.unary_union(cut)) if cut else left, SMALL)
    if left.geom_type != "Polygon" or left.is_empty:
        return [f"{parent['name']}: its walls and their notches leave it in pieces, or nothing of it"]
    for w in walls:
        e = edges[w["name"]]
        if not left.buffer(2e-5).covers(shapely.LineString([e.at(w["from_mm"], -w["setback_mm"]), e.at(w["to_mm"], -w["setback_mm"])])):
            out.append(f"{w['name']}: the notch beside another wall cuts into its bend: move them apart")
    parent["core"] = left
    return out


def _exact(p, walls):
    """The panel's flat outline, its corners exactly on the lines where bends begin: a bend and its panels have to share whole faces."""
    out = [list(c) for c in shapely.remove_repeated_points(p["core"].simplify(0), 1e-5).exterior.coords[:-1]]
    for c in out:
        for w in walls:
            e, off = w["edge_mm"], [c[i] - w["edge_mm"]["origin"][i] for i in (0, 1)]
            s, deep = sum(x * y for x, y in zip(off, e["along"])), -sum(x * y for x, y in zip(off, e["away"]))
            if abs(deep - w["setback_mm"]) < 5e-6:
                deep = w["setback_mm"]
                s = next((x for x in (w["from_mm"], w["to_mm"]) if abs(x - s) < 5e-6), s)
                c[:] = [e["origin"][i] + e["along"][i] * s - e["away"][i] * deep for i in (0, 1)]
        if "on" in p:
            c[0] = next((x for x in (p["from_mm"], p["to_mm"]) if abs(x - c[0]) < 5e-6), c[0])
            c[1] = next((x for x in (p["setback_mm"], p["length_mm"]) if abs(x - c[1]) < 5e-6), c[1])
    return out


def _cuts(p, walls):
    out, got, bends = [], [], [_edge(p, w["edge"]).band(w["from_mm"], w["to_mm"], w["setback_mm"]) for w in walls]
    if "on" in p:
        bends.append(shapely.box(p["from_mm"], 0, p["to_mm"], p["setback_mm"]))
    for n, s in enumerate(p.get("cuts", []), 1):
        what = f"{p['name']}: cut {n}"
        wrong = partjob._shape(s, what)
        if wrong:
            out += wrong
            continue
        for area in shapes(s):
            if any(area.distance(b) < 1e-4 for b in bends):
                out.append(f"{what} runs into a bend: keep it on the flat metal")
            elif not p["core"].contains(area) or p["core"].exterior.distance(area) < 0.01:
                out.append(f"{what} reaches over the edge of its panel: draw that as part of the outline")
            elif any(area.distance(o) < 0.01 for o in got):
                out.append(f"{what} runs into another cut of this panel: cuts keep clear of each other")
            else:
                got.append(area)
                continue
            break
    return out


def _flat(panels):
    """Where each panel lies on the flat sheet: a point (u, v) of it is at + along * u + away * v."""
    for p in panels:
        if "on" not in p:
            p["flat"] = {"at": [0.0, 0.0], "along": [1.0, 0.0], "away": [0.0, 1.0]}
            continue
        f, e = next(q for q in panels if q["name"] == p["on"])["flat"], p["edge_mm"]
        way = lambda d: [f["along"][i] * d[0] + f["away"][i] * d[1] for i in (0, 1)]  # noqa: E731
        along, away, more = way(e["along"]), way(e["away"]), p["allowance_mm"] - 2 * p["setback_mm"]
        p["flat"] = {"at": [f["at"][i] + way(e["origin"])[i] + away[i] * more for i in (0, 1)], "along": along, "away": away}


def on_sheet(p, area):
    f = p["flat"]
    return affinity.affine_transform(area, [f["along"][0], f["away"][0], f["along"][1], f["away"][1], *f["at"]])


def _overlaps(panels):
    lie = [(p["name"], on_sheet(p, shapely.union(p["core"], shapely.box(p["from_mm"], p["setback_mm"] - p["allowance_mm"], p["to_mm"], p["setback_mm"])) if "on" in p else p["core"]))
           for p in panels]
    return [f"{a} and {b} lie over each other on the flat pattern, so they can't be cut from one sheet: make them shorter or join two parts"
            for i, (a, x) in enumerate(lie) for b, y in lie[i + 1:] if x.intersection(y).area > 1e-3]


def prepare(job):
    """(the job in plain numbers, problems). Only a job without problems may be made."""
    problems = [w for err in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in partjob._said(err)]
    if problems:
        return None, problems
    env = {}
    for name, value in job.get("parameters", {}).items():
        env[name] = partjob._numbers(value, env, f"parameters/{name}", problems)
    out = {**json.loads(json.dumps(job)), "parameters": env}
    for key in ("part", "sheet", "panels", "outputs", "validation"):
        if key in out:
            out[key] = partjob._numbers(out[key], env, key, problems)
    if problems:
        return out, problems
    sheet, panels, names = out["sheet"], out["panels"], [p["name"] for p in out["panels"]]
    t = sheet["thickness_mm"]
    relief = sheet.setdefault("relief_mm", t)
    if not 0.2 <= t <= 25 or relief <= 0 or not 0 <= sheet.get("k_factor", 0.4) <= 0.5:
        return out, ["sheet: thickness_mm is 0.2 to 25, relief_mm more than 0, k_factor 0 to 0.5"]
    problems += [f"two panels are called {n!r}" for n in dict.fromkeys(names) if names.count(n) > 1]
    problems += [f"{p['name']}: only the first panel lies by itself; say which panel it is on" for p in panels[1:] if "on" not in p]
    if "on" in panels[0]:
        problems.append(f"{names[0]}: the first panel is the one the others stand on: give it rect_mm or outline_mm")
    for i, p in enumerate(panels[1:], 1):
        if "on" in p and p["on"] not in names[:i]:
            problems.append(f"{p['name']}: there is no panel {p['on']!r} before it")
    if problems:
        return out, problems
    base = panels[0]
    if "rect_mm" in base:
        w, h = base["rect_mm"]
        if min(w, h) <= 0:
            return out, [f"{names[0]}: rect_mm must be more than 0"]
        base["outline_mm"] = [[0, 0], [w, 0], [w, h], [0, h]]
    else:
        base["numbered"] = True
        area = shapely.Polygon(base["outline_mm"])
        if not area.is_valid or area.area < 1e-3 or min(math.dist(a, b) for a, b in zip(base["outline_mm"], base["outline_mm"][1:] + base["outline_mm"][:1])) < 1e-3:
            return out, [f"{names[0]}: its outline crosses itself, has no area, or names a corner twice"]
    for p in panels:  # parents come before their walls
        walls = [w for w in panels if w.get("on") == p["name"]]
        core = shapely.Polygon(p["outline_mm"])
        if "on" in p:
            core = shapely.box(p["from_mm"], p["setback_mm"], p["to_mm"], p["length_mm"])
        for w in walls:
            if _edge(p, w["edge"]) is None:
                problems.append(f"{w['name']}: {p['name']} has no edge {w['edge']!r} to bend: " + (f"1 to {len(p['outline_mm'])}, 1 from its first corner to its second" if p.get("numbered") else
                                "left, right or top" if "on" in p else "left, right, top or bottom"))
            problems += _bend(w, sheet, w["name"])
        problems = problems or _place(p, core, walls, relief) or _cuts(p, walls)
        if problems:
            return out, problems
        for w in walls:
            a, b, long = w["from_mm"], w["to_mm"], w["length_mm"]
            w["outline_mm"] = [[a, 0], [b, 0], [b, long], [a, long]]
    _flat(panels)
    problems = _overlaps(panels)
    for p in panels:
        p["core_mm"] = _exact(p, [w for w in panels if w.get("on") == p["name"]])
    for p in panels:
        del p["core"]
    return out, problems
