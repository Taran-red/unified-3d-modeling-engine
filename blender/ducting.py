"""Ducts and cable trays in plain numbers: the straight pieces and bends along a list of points, which way up each lies, and where it hangs.
Points are the middle of the section, in mm. No Blender, no IFC."""
import math

import numpy as np

SAME = 0.5
NEAR_END = 300.0  # from either end of a straight to its first hanger; makers ask for a support within 600 mm of a joint
Z = np.array([0, 0, 1.0])


def spot(p):
    return "[" + ", ".join(f"{v:.0f}" for v in p) + "]"


def _unit(v):
    return v / np.linalg.norm(v)


def _corners(points):
    """The points without repeats and without stops in the middle of a straight."""
    out = []
    for p in (np.asarray(p, float) for p in points):
        if out and np.linalg.norm(p - out[-1]) < SAME:
            continue
        if len(out) > 1 and _unit(out[-1] - out[-2]) @ _unit(p - out[-1]) > 1 - 1e-9:
            out.pop()
        out.append(p)
    return out


def _turned(v, axis, angle):
    return v * math.cos(angle) + np.cross(axis, v) * math.sin(angle) + axis * (axis @ v) * (1 - math.cos(angle))


def _flat(way):
    """(across, up) of a section that starts along `way`: its width level."""
    across = np.cross(Z, way) if abs(way[2]) < 1 - 1e-9 else np.array([0, 1.0, 0])
    across = _unit(across)
    return across, np.cross(way, across)


def ends(piece):
    """((point, way, across, up) where it starts, the same where it ends)."""
    first = (piece["start"], piece["way"], piece["across"], piece["up"])
    if piece["kind"] == "straight":
        return first, (piece["end"], *first[1:])
    turn = lambda v: _turned(v, piece["axis"], math.radians(piece["angle"]))  # noqa: E731
    return first, (piece["end"], *(turn(v) for v in first[1:]))


def layout(points, width, height, radius, spacing=None, hang_from=None, round_=False):
    """{"pieces": straights {"kind", "start", "end", "way", "across", "up"} and bends (also "centre", "axis", "angle" in degrees, "radius" to the middle),
    "hangers": [{"at", "along", "way", "across", "rod"}] with the rod's length from the underside up to hang_from, "length"}. radius is the inside one."""
    pts = _corners(points)
    if len(pts) < 2:
        raise ValueError("it needs at least two points that are apart")
    ways = [_unit(b - a) for a, b in zip(pts, pts[1:])]
    (across, up), plain = _flat(ways[0]), abs(width - height) < SAME
    bends, cut = [], [0.0] * len(pts)
    for i, (p, q) in enumerate(zip(ways, ways[1:]), 1):
        angle = math.acos(max(-1.0, min(1.0, float(p @ q))))
        if angle > math.radians(90.01):
            raise ValueError(f"it turns back by {math.degrees(angle):.0f} degrees at {spot(pts[i])}: a bend is at most 90")
        axis = _unit(np.cross(p, q))
        if abs(axis @ up) > 1 - 1e-6:
            middle = radius + width / 2
        elif abs(axis @ across) > 1 - 1e-6:
            middle = radius + height / 2
        elif round_:
            middle = radius + width / 2
        else:
            raise ValueError(f"it turns sideways and up at once at {spot(pts[i])}: put a level leg between the two turns")
        cut[i] = middle * math.tan(angle / 2)
        bends.append({"kind": "bend", "axis": axis, "angle": math.degrees(angle), "radius": middle, "way": p, "across": across, "up": up})
        across, up = _turned(across, axis, angle), _turned(up, axis, angle)
        if not plain and abs(q[2]) < 0.7 and abs(across[2]) > 0.7:
            raise ValueError(f"after {spot(pts[i])} it would lie on its edge: turn on plan before it goes up or down, not after")
    pieces, sides, along, hangers = [], _flat(ways[0]), 0.0, []
    for i, (a, b, way) in enumerate(zip(pts, pts[1:], ways)):
        long, need = float(np.linalg.norm(b - a)), cut[i] + cut[i + 1]
        if long < need - SAME:
            raise ValueError(f"the leg from {spot(a)} to {spot(b)} is {long:.0f} mm, and its bends need {need:.0f} mm")
        start, end, run = a + way * cut[i], b - way * cut[i + 1], long - need
        if run > SAME:
            pieces.append({"kind": "straight", "start": start, "end": end, "way": way, "across": sides[0], "up": sides[1]})
            if hang_from is not None and abs(way[2]) < 1e-3:
                hangers += _hung(start, way, sides[0], run, along, height, spacing, hang_from)
            along += run
        if i < len(bends):
            bend = bends[i]
            bend.update(start=end, end=b + ways[i + 1] * cut[i + 1], centre=end + np.cross(bend["axis"], way) * bend["radius"])
            pieces.append(bend)
            along += math.radians(bend["angle"]) * bend["radius"]
            sides = ends(bend)[1][2:]
    if hang_from is not None:
        hangers = _between(hangers, pieces, height, spacing, hang_from)
    return {"pieces": pieces, "hangers": hangers, "length": along}


def _between(hangers, pieces, height, spacing, hang_from):
    """The hangers, with one more in the middle of every level bend that leaves too long a gap."""
    along, more = 0.0, []
    for p in pieces:
        long = float(np.linalg.norm(p["end"] - p["start"])) if p["kind"] == "straight" else math.radians(p["angle"]) * p["radius"]
        if p["kind"] == "bend" and abs(p["axis"][2]) > 1 - 1e-6:
            before = max((h["along"] for h in hangers if h["along"] <= along), default=None)
            after = min((h["along"] for h in hangers if h["along"] >= along + long), default=None)
            if before is not None and after is not None and after - before > spacing:
                half = math.radians(p["angle"]) / 2
                at = p["centre"] + _turned(p["start"] - p["centre"], p["axis"], half)
                more.append({"at": at, "along": along + long / 2, "way": _turned(p["way"], p["axis"], half), "across": _turned(p["across"], p["axis"], half), "rod": hang_from - (at[2] - height / 2)})
        along += long
    return sorted(hangers + more, key=lambda h: h["along"])


def _hung(start, way, across, run, along, height, spacing, hang_from):
    """The hangers of one level straight."""
    if run <= 2 * NEAR_END:
        places = [run / 2]
    else:
        gaps = math.ceil((run - 2 * NEAR_END) / spacing - 1e-9)
        places = [NEAR_END + (run - 2 * NEAR_END) * i / gaps for i in range(gaps + 1)]
    out = []
    for s in places:
        at = start + way * s
        rod = hang_from - (at[2] - height / 2)
        if rod < height + 50:
            raise ValueError(f"at {spot(at)} it can't hang from {hang_from:.0f} mm: its top is at {at[2] + height / 2:.0f} mm, and the rods need 50 mm above it")
        out.append({"at": at, "along": along + s, "way": way, "across": across, "rod": rod})
    return out
