"""Tanks, vessels and silos as plain numbers in mm: the shell's outline from its middle line outwards, its ends, what it holds, its nozzles and what it stands
on. No Blender and no IFC: elements.py turns this into solids, and check_job uses it to refuse what can't be made. The verifier measures the result with
vesselcheck.py, which shares nothing with this.

In the vessel's own axes: an upright one stands at 0, 0 with z up from the floor; a lying one runs along x from its first tangent line (where the round end
begins), its middle line over y = 0. Ends: a dished one has a crown as wide as the vessel and a knuckle of a tenth of that (DIN 28011), an elliptical one 0.8 and
0.154 (DIN 28013), about a quarter of the diameter deep. Saddles stand a fifth of the length in from the tangent lines, the usual outer limit.
"""
import math

import numpy as np

import piping

ENDS = {"dished": (1.0, 0.1), "elliptical": (0.8, 0.154)}  # crown and knuckle radius by the outside diameter
SHAPES = (*ENDS, "flat", "cone", "open")
OUT = 200.0  # from the shell to a nozzle's flange face, unless the job says


def head(shape, diameter, wall):
    """A round end's outside: {"rise", "arcs": [knuckle, crown]}, each {"start", "end", "middle", "radius"}, as (from the middle line, above the tangent line)."""
    crown, knuckle = (k * diameter for k in ENDS[shape])
    out = diameter / 2 - knuckle  # the knuckle's middle, on the tangent line
    drop = math.sqrt((crown - knuckle) ** 2 - out ** 2)  # the crown's middle below it
    meet = (out * crown / (crown - knuckle), -drop + drop * crown / (crown - knuckle))
    return {"rise": crown - drop, "arcs": [{"start": (diameter / 2, 0.0), "end": meet, "middle": (out, 0.0), "radius": knuckle},
                                          {"start": meet, "end": (0.0, crown - drop), "middle": (0.0, -drop), "radius": crown}]}


def _along(arc, less=0.0, steps=24):
    """Points on an arc, less mm nearer to its middle."""
    a, b = (np.array(arc[k]) - arc["middle"] for k in ("start", "end"))
    u, v = math.atan2(a[1], a[0]), math.atan2(b[1], b[0])
    return [(arc["middle"][0] + (arc["radius"] - less) * math.cos(t), arc["middle"][1] + (arc["radius"] - less) * math.sin(t)) for t in np.linspace(u, v, steps)]


def _end(shape, diameter, wall, cone, outlet, which):
    """One end, above its tangent line: {"rise", "arcs" (or None), "outer", "inner": points from the shell to the middle line}."""
    r = diameter / 2
    if shape in ENDS:
        h = head(shape, diameter, wall)
        return {"rise": h["rise"], "arcs": h["arcs"], "outer": [p for a in h["arcs"] for p in _along(a)], "inner": [p for a in h["arcs"] for p in _along(a, wall)]}
    if shape == "flat":  # its plate is part of the shell's length
        return {"rise": 0.0, "arcs": None, "outer": [(r, 0.0), (0.0, 0.0)], "inner": [(r - wall, -wall), (0.0, -wall)]}
    if shape == "open":
        return {"rise": 0.0, "arcs": None, "outer": [(r, 0.0)], "inner": [(r - wall, 0.0)]}
    if not 10 <= cone <= 80:
        raise ValueError(f"the {which} cone's side leans {cone:g} degrees from level: give 10 to 80")
    if not (outlet == 0 or 4 * wall <= outlet < diameter):
        raise ValueError(f"an outlet of {outlet:g} mm doesn't fit the {which} cone, {diameter:g} mm wide")
    tilt = math.tan(math.radians(cone))
    high, thick = (r - outlet / 2) * tilt, wall / math.sin(math.radians(cone))  # the wall, measured level
    begin = thick - wall  # the inside of the cone starts where it meets the inside of the shell
    if outlet:
        return {"rise": high, "arcs": None, "outer": [(r, 0.0), (outlet / 2, high)], "inner": [(r - wall, -begin * tilt), (outlet / 2 - thick, high)]}
    return {"rise": high, "arcs": None, "outer": [(r, 0.0), (0.0, high)], "inner": [(r - wall, -begin * tilt), (0.0, high - thick * tilt)]}


def _holds(inner):
    """m3 inside a round body, from its inside outline (from the middle line, along it), lowest first."""
    return sum(math.pi * (b[1] - a[1]) / 3 * (a[0] ** 2 + a[0] * b[0] + b[0] ** 2) for a, b in zip(inner, inner[1:])) / 1e9


def _reach(outer, off):
    """How far along the middle line an end's outside is, this far off it (outer: from the shell inwards)."""
    r, z = np.array(outer).T
    return float(np.interp(off, r[::-1], z[::-1]))


def _nozzle(n, d, shell, ends, low, middle, lying, standard):
    name, on, out = n["name"], n["on"], float(n.get("out", OUT))
    size = piping.pipe_size(n["size"], n.get("wall"))
    flange = n.get("flange", standard)
    neck = piping.FLANGES[flange][size["dn"]][5]
    turn, off = math.radians(n.get("angle", 0.0)), float(n.get("off", 0.0))
    if out < neck + 10:
        raise ValueError(f"{name}: its flange and neck are {neck:g} mm long, so its face has to be more than {neck + 10:g} mm from the shell")
    if on == "shell":
        at = float(n["at"])
        if not size["od"] / 2 + 10 <= at <= shell - size["od"] / 2 - 10:
            raise ValueError(f"{name}: at {at:g} mm it doesn't fit on the shell, which is {shell:g} mm long")
        if size["od"] > 0.6 * d:
            raise ValueError(f"{name}: {size['name']} is too wide for a shell of {d:g} mm")
        facing, face = np.array([math.cos(turn), math.sin(turn), 0.0]), d / 2 + out
        start, mouth = facing * max(0.0, d / 2 * 0.3) + [0, 0, at], facing * face + [0, 0, at]
    else:
        end = ends[0 if on == "bottom" else 1]
        if end["shape"] == "open":
            raise ValueError(f"{name}: the {on} is open")
        if off + size["od"] / 2 > (d / 2 if end["shape"] not in ENDS else end["arcs"][1]["start"][0]) - 10:
            raise ValueError(f"{name}: {off:g} mm off the middle it doesn't fit on the {on}")
        if end["shape"] == "cone" and off < 1 and end["outer"][-1][0] == 0:
            raise ValueError(f"{name}: it can't sit on the point of a cone; give the cone an outlet of its size")
        way = -1.0 if on == "bottom" else 1.0
        facing, flat = np.array([0.0, 0.0, way]), np.array([math.cos(turn), math.sin(turn), 0.0]) * off
        tip = end["rise"]
        near = max(_reach(end["outer"], off + size["od"] / 2) if off + size["od"] / 2 > end["outer"][-1][0] else tip, 0.0)
        zero = 0.0 if on == "bottom" else shell
        start, mouth = flat + [0, 0, zero + way * (near - max(60.0, d * 0.1))], flat + [0, 0, zero + way * (tip + out)]
    if lying:  # up is where the angle is 90
        turned = lambda q: np.array([q[2], q[0], q[1]])  # noqa: E731
        facing, start, mouth = turned(facing), turned(start) + [0, 0, middle], turned(mouth) + [0, 0, middle]
    else:
        start, mouth = start + [0, 0, low], mouth + [0, 0, low]
    return {"name": name, "size": size, "standard": flange, "on": on, "facing": facing, "start": start, "face": mouth, "neck": neck}


def _touch(a, b):
    """Would the flanges or necks of two nozzles run into each other?"""
    wide = [piping.FLANGES[n["standard"]][n["size"]["dn"]][0] / 2 for n in (a, b)]
    apart = min(float(np.linalg.norm(p - q)) for p in np.linspace(a["start"], a["face"], 25) for q in np.linspace(b["start"], b["face"], 25))
    return (np.linalg.norm(a["face"] - b["face"]) < sum(wide) + 10 and a["facing"] @ b["facing"] > 0.3) or apart < (a["size"]["od"] + b["size"]["od"]) / 2


def read(value, f):
    """The arguments of layout() from a job's step. value: turns a job's number into a float."""
    s, end = f.get("support"), {k[:-4]: value(f[k]) for k in ("cone_deg", "top_cone_deg") if k in f}
    support = None
    if s:
        kind = next(k for k in ("legs", "skirt", "saddles") if k in s)
        support = {"kind": kind, "height": value(s["height_mm"]), **({"count": int(value(s["legs"]))} if kind == "legs" else {})}
    short = {"at_mm": "at", "angle_deg": "angle", "off_mm": "off", "out_mm": "out", "wall_mm": "wall"}
    return {"diameter": value(f["diameter_mm"]), "shell": value(f["shell_mm"]), "wall": value(f["wall_mm"]), "bottom": f["bottom"], "top": f["top"], "support": support,
            "lying": bool(s and "saddles" in s), "flange": f.get("flange", "PN16"), **end, **({"outlet": value(f["outlet_mm"])} if "outlet_mm" in f else {}),
            "nozzles": [{short.get(k, k): value(v) if k in short else v for k, v in n.items()} for n in f.get("nozzles", [])]}


def layout(diameter, shell, wall, bottom="dished", top="dished", support=None, nozzles=(), lying=False, cone=60.0, outlet=0.0, top_cone=15.0, flange="PN16"):
    """Everything in numbers. diameter: outside; shell: between the tangent lines (a flat end's plate is part of it); cone, top_cone: how steep, from level;
    support: {"kind": "legs", "count", "height"} | {"kind": "skirt", "height"} | {"kind": "saddles", "height"} | None (it stands on its flat bottom), where height
    is from the floor to the lower tangent line, or to a lying vessel's middle line. nozzles: [{"name", "size", "on": "shell" | "top" | "bottom", "at", "angle",
    "off", "out", "flange", "wall"}]. Of a lying vessel, bottom is the end at its start."""
    d, r = float(diameter), float(diameter) / 2
    if d < 200:
        raise ValueError(f"diameter: {d:g} mm is a pipe, not a vessel; give 200 or more")
    if not 1 <= wall < 0.2 * d:
        raise ValueError(f"wall: {wall:g} mm doesn't fit a vessel of {d:g} mm")
    if shell < max(100.0, 4 * wall):
        raise ValueError(f"shell: {shell:g} mm between its ends is too short")
    for which, shape in (("bottom", bottom), ("top", top)):
        if shape not in SHAPES:
            raise ValueError(f"{which}: {shape!r} is none of {', '.join(SHAPES)}")
    kind = support["kind"] if support else None
    if lying and kind != "saddles":
        raise ValueError("a lying vessel needs saddles to rest on")
    if not lying and kind == "saddles":
        raise ValueError("saddles are for a lying vessel: say lying, or give it legs or a skirt")
    if not support and bottom != "flat":
        raise ValueError(f"it can't stand on a {bottom} bottom: give it legs or a skirt")
    if not lying and bottom == "open":
        raise ValueError("bottom: an upright one can't be open below")
    ends = [{"shape": s, **_end(s, d, wall, c, o, w)} for s, c, o, w in ((bottom, cone, outlet, "bottom"), (top, top_cone, 0.0, "top"))]
    low = float(support["height"]) if support and not lying else 0.0
    middle = float(support["height"]) if lying else 0.0
    if kind in ("legs", "skirt") and low < ends[0]["rise"] + 100:
        raise ValueError(f"height: its bottom reaches {ends[0]['rise']:.0f} mm below the shell, so the shell has to start more than {ends[0]['rise'] + 100:.0f} mm above the floor")
    if lying and middle < r + 100:
        raise ValueError(f"height: its middle line has to be more than {r + 100:.0f} mm above the floor")
    inner = [(p[0], -p[1]) for p in ends[0]["inner"][::-1]] + [(p[0], shell + p[1]) for p in ends[1]["inner"]]
    outer = [(p[0], -p[1]) for p in ends[0]["outer"][::-1]] + [(p[0], shell + p[1]) for p in ends[1]["outer"]]
    found = [_nozzle(n, d, float(shell), ends, low, middle, lying, flange) for n in nozzles]
    names = [n["name"] for n in found]
    for i, a in enumerate(found):
        if names.count(a["name"]) > 1:
            raise ValueError(f"two nozzles are called {a['name']}")
        for b in found[i + 1:]:
            if _touch(a, b):
                raise ValueError(f"{a['name']} and {b['name']} are too near each other")
    stand = None
    if kind == "legs":
        count = int(support.get("count", 4))
        if not 3 <= count <= 12:
            raise ValueError(f"{count} legs: give 3 to 12")
        wide = float(min(max(round(d / 20 / 10) * 10, 60), 200))  # a square leg against the shell
        first = 180.0 / count
        stand = {"kind": "legs", "wide": wide, "up": low + min(0.25 * shell, 3 * wide), "plate": (1.8 * wide, 15.0), "legs": [
            {"angle": first + 360.0 * i / count, "at": (r + wide / 2) * np.array([math.cos(math.radians(first + 360.0 * i / count)), math.sin(math.radians(first + 360.0 * i / count))])}
            for i in range(count)]}
    elif kind == "skirt":
        stand = {"kind": "skirt", "outside": d, "wall": max(6.0, float(wall)), "up": low, "ring": (d + 160.0, 20.0)}
    elif kind == "saddles":
        wide = float(min(max(round(d / 8 / 10) * 10, 120), 400))
        stand = {"kind": "saddles", "wide": wide, "across": math.sqrt(3) * r, "plate": 20.0, "saddles": [{"at": 0.2 * shell}, {"at": 0.8 * shell}]}  # 120 degrees round it
    return {"diameter": d, "wall": float(wall), "lying": bool(lying), "axis": np.array([1.0, 0, 0] if lying else [0, 0, 1.0]), "middle": middle,
            "shell": {"low": low, "high": low + shell, "long": float(shell)}, "low": low - ends[0]["rise"], "high": low + shell + ends[1]["rise"], "ends": ends,
            "outer": outer, "inner": inner, "holds_m3": _holds(inner), "nozzles": found, "support": stand}
