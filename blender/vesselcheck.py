"""Measures a tank, vessel or silo from its finished solid: how wide, long and thick it is, the shape of its ends, what it holds, where it stands, and that every
nozzle is open, of its size and in its place. Shares no code with vessels.py, which decided all that. Millimetres, in the job's own axes: 0, 0 is the vessel's
place, z up from its foot, and a lying vessel runs along x from its first tangent line."""
import math

import numpy as np

import pipecheck as pc

NEAR = 2.0  # mm
ROUND = {"dished": (1.0, 0.1), "elliptical": (0.8, 0.154)}


class Solid:
    """A mesh that lines are sent through. For each direction the triangles' outlines seen along it are kept, so a line is only tried on those it can meet."""

    def __init__(self, verts, faces):
        self.a, self.b, self.c = (np.asarray(verts, float)[np.asarray(faces, int)[:, k]] for k in range(3))
        self.seen = {}

    def hits(self, start, way):
        """Distances at which a line meets the mesh, nearest first, each once."""
        start, way = np.asarray(start, float), np.asarray(way, float)
        key = tuple(np.round(way, 9))
        if key not in self.seen:
            one = np.cross(way, [0, 0, 1.0] if abs(way[2]) < 0.9 else [1.0, 0, 0])
            flat = np.array([one / np.linalg.norm(one), np.cross(way, one / np.linalg.norm(one))]).T
            corners = np.array([self.a @ flat, self.b @ flat, self.c @ flat])
            self.seen[key] = flat, corners.min(0) - 0.01, corners.max(0) + 0.01
        flat, low, high = self.seen[key]
        at = start @ flat
        near = np.flatnonzero((low[:, 0] <= at[0]) & (at[0] <= high[:, 0]) & (low[:, 1] <= at[1]) & (at[1] <= high[:, 1]))
        a, b, c = self.a[near], self.b[near], self.c[near]
        p = np.cross(way, c - a)
        det = ((b - a) * p).sum(1)
        ok = np.abs(det) > 1e-9
        a, e1, e2, p, det = a[ok], (b - a)[ok], (c - a)[ok], p[ok], det[ok]
        s = start - a
        q = np.cross(s, e1)
        u, v, t = (s * p).sum(1) / det, (q @ way) / det, (e2 * q).sum(1) / det
        found = np.sort(t[(u > -1e-9) & (v > -1e-9) & (u + v < 1 + 1e-9) & (t > 0.01)])
        return found[np.diff(found, prepend=-9) > 0.05]


def _outside(shape, d, cone, outlet, off):
    """How far an end stands out beyond its tangent line, off its middle line by this much."""
    if shape in ROUND:
        big, small = (k * d for k in ROUND[shape])
        side = d / 2 - small
        deep = math.sqrt((big - small) ** 2 - side ** 2)
        return math.sqrt(big ** 2 - off ** 2) - deep if off <= side * big / (big - small) else math.sqrt(max(small ** 2 - (off - side) ** 2, 0))
    return min(d / 2 - off, d / 2 - outlet / 2) * math.tan(math.radians(cone)) if shape == "cone" else 0.0


def _clear(angle, nozzles, on, at=None, reach=0.0):
    """Is the shell free of nozzles in this direction (and at this height)?"""
    for n in nozzles:
        if n["on"] == on and abs((angle - n.get("angle", 0) + 180) % 360 - 180) < 40 and (at is None or abs(at - n["at"]) < reach + 200):
            return False
    return True


def measure(verts, faces, asked):
    """{"problems", ...} of one vessel. asked: diameter, shell, wall, bottom, top, cone, outlet, top_cone, lying, support (kind, height, count), nozzles, holds."""
    v, f = np.asarray(verts, float), np.asarray(faces, int)
    solid = Solid(v, f)
    d, long, wall, stand = asked["diameter"], asked["shell"], asked["wall"], asked.get("support")
    lying = bool(asked.get("lying"))
    problems = []
    first = np.array([0.0, 0.0, stand["height"] if stand else 0.0])
    along = np.array([1.0, 0, 0]) if lying else np.array([0, 0, 1.0])
    across = (np.array([0, 1.0, 0]), np.array([0, 0, 1.0])) if lying else (np.array([1.0, 0, 0]), np.array([0, 1.0, 0]))
    out = lambda deg: math.cos(math.radians(deg)) * across[0] + math.sin(math.radians(deg)) * across[1]  # noqa: E731
    ways = (100, 80, 190, 10, 350, 170, 260, 55, 125, 235, 305)
    low, high = v.min(0), v.max(0)
    if abs(low[2]) > NEAR:
        problems.append(f"its foot is {low[2]:.0f} mm above where it should stand")
    # the shell
    widths, walls = [], []
    for part in (0.12, 0.35, 0.5, 0.65, 0.88):
        for a in [a for a in ways if _clear(a, asked["nozzles"], "shell", part * long, 0.0)][:4]:
            h = solid.hits(first + along * part * long, out(a))
            if len(h) < 2:
                problems.append(f"its shell is open at {part * long:.0f} mm")
                break
            widths.append(2 * h[1])
            walls.append(h[1] - h[0])
    if widths and max(abs(w - d) for w in widths) > 2 * NEAR:
        problems.append(f"it is {np.median(widths):.0f} mm across, not {d:.0f}")
    if walls and max(abs(w - wall) for w in walls) > 0.5:
        problems.append(f"its wall is {np.median(walls):.1f} mm thick, not {wall:g}")
    # its ends, from the middle of the shell outwards along lines beside the middle one
    middle = first + along * long / 2
    for name, way, shape, cone, outlet in (("bottom", -1, asked["bottom"], asked.get("cone", 60), asked.get("outlet", 0)), ("top", 1, asked["top"], asked.get("top_cone", 15), 0)):
        for off in (0.62, 0.8, 0.93, 0.3):
            beside = next((a for a in ways if _clear(a, [n for n in asked["nozzles"] if n["on"] == name and n.get("off", 0) > 1], name)), None)
            if beside is None or off * d < outlet or any(n["on"] == name and n.get("off", 0) <= 1 and off * d / 2 < pc.PIPES[_dn(n)][0] / 2 + 40 for n in asked["nozzles"]):
                continue
            h = solid.hits(middle + out(beside) * off * d / 2, along * way)
            if shape == "open":
                if len(h):
                    problems.append(f"its {name} should be open")
                    break
                continue
            want = long / 2 + _outside(shape, d, cone, outlet, off * d / 2)
            if len(h) < 2:
                problems.append(f"its {name} is open")
                break
            if abs(h[1] - want) > NEAR:
                problems.append(f"its {name} stands {h[1] - long / 2:.0f} mm out at {off * d / 2:.0f} mm from the middle, not {want - long / 2:.0f}: not the {shape} end asked for")
                break
    # what it holds: the inside, level by level
    cuts = np.linspace(0.0, 1.0, 161)
    ends = [first - along * _outside(asked["bottom"], d, asked.get("cone", 60), asked.get("outlet", 0), 0), first + along * (long + _outside(asked["top"], d, asked.get("top_cone", 15), 0, 0))]
    side = next((a for a in ways if _clear(a, asked["nozzles"], "shell")), None)
    radii = []
    for c in (cuts[1:] + cuts[:-1]) / 2:
        at = ends[0] + (ends[1] - ends[0]) * c
        free = side if side is not None else next((a for a in ways if _clear(a, asked["nozzles"], "shell", float((at - first) @ along), 0)), ways[0])
        h = solid.hits(at, out(free))
        radii.append(h[0] if len(h) % 2 == 0 and len(h) else 0.0)  # in the wall itself there is nothing to hold
    holds = float(np.sum(math.pi * np.square(radii)) * np.linalg.norm(ends[1] - ends[0]) / (len(cuts) - 1) / 1e9)
    if asked.get("holds") and holds < asked["holds"] * 0.999:
        problems.append(f"it holds {holds:.2f} m3, not {asked['holds']:g}")
    # what it stands on
    feet = v[v[:, 2] < low[2] + 0.5]
    if stand and stand["kind"] == "legs":
        turn = np.sort(np.degrees(np.arctan2(feet[:, 1], feet[:, 0])))
        gaps = np.diff(np.append(turn, turn[0] + 360))
        count = int(np.sum(gaps > 180 / stand.get("count", 4) * 0.5))
        if count != stand.get("count", 4):
            problems.append(f"it stands on {count} legs, not {stand.get('count', 4)}")
        elif np.ptp(np.hypot(feet[:, 0], feet[:, 1])) > d:
            problems.append("its legs don't stand round the shell")
    elif stand and stand["kind"] == "skirt":
        reach = np.hypot(feet[:, 0], feet[:, 1])
        if not d / 2 <= reach.max() <= d / 2 + 300:
            problems.append(f"its skirt's foot is {2 * reach.max():.0f} mm across under a vessel of {d:.0f}")
    elif stand:
        xs = np.sort(feet[:, 0])
        split = np.argmax(np.diff(xs))
        for part, want in ((xs[:split + 1], 0.2 * long), (xs[split + 1:], 0.8 * long)):
            if not len(part) or abs((part[0] + part[-1]) / 2 - want) > NEAR:
                problems.append(f"a saddle stands {(part[0] + part[-1]) / 2:.0f} mm from the first tangent line, not {want:.0f}")
    # its nozzles
    open_ = pc.mouths(v, f)
    seen, used = [], set()
    for n in asked["nozzles"]:
        turn = out(n.get("angle", 0))
        if n["on"] == "shell":
            facing, at = turn, first + along * n["at"] + turn * (d / 2 + n["out"])
        else:
            way = -1 if n["on"] == "bottom" else 1
            shape, cone, outlet = (asked["bottom"], asked.get("cone", 60), asked.get("outlet", 0)) if way < 0 else (asked["top"], asked.get("top_cone", 15), 0)
            facing, at = along * way, first + along * (long if way > 0 else 0) + along * way * (_outside(shape, d, cone, outlet, 0) + n["out"]) + turn * n.get("off", 0)
        near = [(float(np.linalg.norm(m["at"] - at)), i) for i, m in enumerate(open_) if i not in used and m["facing"] @ facing > 0.999]
        if not near or min(near)[0] > 60:
            problems.append(f"nozzle {n['name']} isn't there, or isn't open")
            continue
        gap, i = min(near)
        used.add(i)
        m, (across_, circle, bolts) = open_[i], pc.FACES[n["flange"]][_dn(n)]
        if gap > NEAR:
            problems.append(f"nozzle {n['name']} is {gap:.0f} mm from its place")
        if abs(m["od"] - across_) > 1 or not m["bolts"] or m["bolts"][1] != bolts or abs(m["bolts"][0] - circle) > 1:
            problems.append(f"nozzle {n['name']} hasn't the flange of a {n['size']} {n['flange']}")
        h = solid.hits(m["at"] + facing * 5, -facing)
        through = n["out"] + 5 + min(100.0, d / 5)
        if len(h) and h[0] < through and not (n["on"] != "shell" and h[0] > n["out"] + 5 + d):
            problems.append(f"nozzle {n['name']} is shut {h[0] - 5:.0f} mm in")
        seen.append({"name": n["name"], "size": n["size"], "face_mm": [round(float(c), 1) for c in m["at"]]})
    return {"problems": problems, "diameter_mm": round(float(np.median(widths)), 1) if widths else None, "wall_mm": round(float(np.median(walls)), 1) if walls else None,
            "holds_m3": round(holds, 2), "over_all_mm": [round(float(x), 1) for x in high - low], "nozzles": seen}


def _dn(n):
    return int("".join(c for c in str(n["size"]) if c.isdigit()))
