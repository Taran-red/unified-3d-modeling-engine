"""Is a point inside the part a job describes? Plain numpy, no CAD kernel, and no code shared with the maker: the check of a finished part rests on it.

Points are n x 3 arrays in mm. Rounded and cut-off edges are left out here (check_part.py measures them by themselves).
"""
import math

import numpy as np

PLANES = {"xy": "xyz", "xz": "xzy", "yz": "yzx"}


def axes(on):
    return ["xyz".index(c) for c in PLANES[on]]


def placed(s):
    if "ring" in s:
        r = s["ring"]
        a = np.radians(r.get("start_deg", 0)) + np.arange(int(r["count"])) * 2 * np.pi / int(r["count"])
        return np.stack([np.cos(a), np.sin(a)], 1) * r["diameter_mm"] / 2 + np.asarray(r.get("at_mm", (0, 0)), float)
    if "grid" in s:
        nu, nv = map(int, s["grid"]["count"])
        i, j = np.meshgrid(np.arange(nu) - (nu - 1) / 2, np.arange(nv) - (nv - 1) / 2)
        return np.stack([i.ravel(), j.ravel()], 1) * np.asarray(s["grid"]["step_mm"], float) + np.asarray(s["grid"].get("at_mm", (0, 0)), float)
    return np.atleast_2d(np.asarray(s.get("at_mm", (0, 0)), float))


def _rounds(corners, q):
    """Is q (n x 2) inside a polygon (m x 2, or n x m x 2 when it differs from point to point)?"""
    a = np.broadcast_to(corners, (len(q), *np.shape(corners)[-2:]))
    b = np.roll(a, -1, 1)
    x, y = q[:, :1], q[:, 1:]
    over = (a[:, :, 1] > y) != (b[:, :, 1] > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        cross = a[:, :, 0] + (y - a[:, :, 1]) * (b[:, :, 0] - a[:, :, 0]) / (b[:, :, 1] - a[:, :, 1])
    return ((over & (x < cross)).sum(1) % 2).astype(bool)


def _bulge(a, m, b, q):
    """Is q between the arc a-m-b and its chord?"""
    a, m, b = (np.asarray(p, float) for p in (a, m, b))
    rows = np.array([m - a, b - a]) * 2
    middle = np.linalg.solve(rows, [m @ m - a @ a, b @ b - a @ a])
    side = lambda p: (b[0] - a[0]) * (p[..., 1] - a[1]) - (b[1] - a[1]) * (p[..., 0] - a[0])  # noqa: E731
    return (np.hypot(*(q - middle).T) <= np.hypot(*(a - middle))) & (side(q) * side(m) > 0)


def _in_one(s, q):
    if "circle_mm" in s:
        return np.hypot(*q.T) <= np.asarray(s["circle_mm"]) / 2
    if "rect_mm" in s:
        c = s.get("corner_mm", 0)
        d = np.abs(q) - (np.asarray(s["rect_mm"], float) / 2 - c)
        return np.hypot(*np.maximum(d, 0).T) + np.minimum(d.max(1), 0) <= c
    if "slot_mm" in s:
        long, wide = s["slot_mm"]
        return np.hypot(np.maximum(np.abs(q[:, 0]) - (long - wide) / 2, 0), q[:, 1]) <= wide / 2
    if "hexagon_mm" in s:
        a = np.radians([30, 90, 150])
        return np.abs(q @ np.stack([np.cos(a), np.sin(a)])).max(1) <= np.asarray(s["hexagon_mm"]) / 2
    if "polygon_mm" in s:
        return _rounds(np.asarray(s["polygon_mm"], float), q)
    points = [p["to"] if isinstance(p, dict) else p for p in s["path_mm"]]
    out = _rounds(np.asarray(points, float), q)
    for before, p in zip(points, s["path_mm"][1:]):
        if isinstance(p, dict):
            out ^= _bulge(before, p["through"], p["to"], q)
    return out


def in_shape(s, q):
    a = math.radians(s.get("turn_deg", 0))
    back = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    out = np.zeros(len(q), bool)
    for at in placed(s):
        out |= _in_one(s, (q - at) @ back)
    return out


def in_sketch(shapes, q):
    drawn, away = np.zeros(len(q), bool), np.zeros(len(q), bool)
    for s in shapes:
        if s.get("cut"):
            away |= in_shape(s, q)
        else:
            drawn |= in_shape(s, q)
    return drawn & ~away


def _between(s, e, t):
    """The section of a loft at t (n), each size and corner on the straight line between its two ends."""
    t = t[:, None]
    kind = next(k for k in ("circle_mm", "rect_mm", "hexagon_mm", "polygon_mm") if k in s)
    a, b = np.asarray(s[kind], float), np.asarray(e[kind], float)
    if kind == "polygon_mm":
        return kind, a + (b - a) * t[:, :, None]
    return kind, (a + (b - a) * t) if a.ndim else (a + (b - a) * t[:, 0])


def _in_loft(f, p):
    u, v, n = axes(f["on"])
    t = (p[:, n] - f["from_mm"]) / (f["to_mm"] - f["from_mm"])
    a, b = (np.asarray(f[k].get("at_mm", (0, 0)), float) for k in ("start", "end"))
    q = p[:, [u, v]] - (a + (b - a) * t[:, None])
    kind, size = _between(f["start"], f["end"], np.clip(t, 0, 1))
    return (t >= 0) & (t <= 1) & (_rounds(size, q) if kind == "polygon_mm" else _in_one({kind: size}, q))


def _centre_line(f):
    """[(\"line\", from, way, length) or (\"arc\", middle, first radius direction, way there, radius, angle)] of a bent bar."""
    pts, bend = [np.asarray(p, float) for p in f["path_mm"]], f.get("bend_mm", 0)
    ways = [(b - a) / np.linalg.norm(b - a) for a, b in zip(pts, pts[1:])]
    lead, out = [0.0] * (len(pts)), []
    arcs = {}
    for i in range(1, len(pts) - 1):
        turn = math.acos(np.clip(ways[i - 1] @ ways[i], -1, 1))
        if turn < 1e-6:
            continue
        lead[i] = bend * math.tan(turn / 2)
        start = pts[i] - ways[i - 1] * lead[i]
        towards = ways[i] - ways[i - 1] * (ways[i] @ ways[i - 1])
        towards /= np.linalg.norm(towards)
        arcs[i] = ("arc", start + towards * bend, -towards, ways[i - 1], bend, turn)
    for i, w in enumerate(ways):
        long = np.linalg.norm(pts[i + 1] - pts[i]) - lead[i] - lead[i + 1]
        if long > 1e-9:
            out.append(("line", pts[i] + w * lead[i], w, long))
    return out + list(arcs.values())


def _in_bar(f, p):
    out = np.zeros(len(p), bool)
    lo, hi = f.get("bore_mm", 0) / 2, f["diameter_mm"] / 2
    for kind, at, *rest in _centre_line(f):
        q = p - at
        if kind == "line":
            way, long = rest
            along = q @ way
            off, there = np.linalg.norm(q - along[:, None] * way, axis=1), (along >= 0) & (along <= long)
        else:
            first, way, radius, turn = rest
            x, y, z = q @ first, q @ way, q @ np.cross(first, way)
            angle = np.arctan2(y, x) % (2 * np.pi)
            off, there = np.hypot(np.hypot(x, y) - radius, z), angle <= turn
        out |= there & (off <= hi) & (off >= lo if lo else True)
    return out


def hole_radius(f, d):
    """How wide a hole is at each depth below the face it starts in; negative where there is none."""
    r = f["diameter_mm"] / 2
    if "through" in f:
        out = np.full(len(d), r)
    else:
        rest = f["depth_mm"] - d
        out = np.where(rest >= 0, r, r + rest * math.tan(math.radians(f["point_deg"] / 2)) if f["point_deg"] < 180 else -1.0)
    if "counterbore" in f:
        out = np.where(d <= f["counterbore"]["depth_mm"], f["counterbore"]["diameter_mm"] / 2, out)
    if "countersink" in f:
        cone = f["countersink"]["diameter_mm"] / 2 - d * math.tan(math.radians(f["countersink"]["angle_deg"] / 2))
        out = np.where(cone >= r, cone, out)
    return np.where(d >= 0, out, -1.0)


def _in_hole(f, p):
    u, v, n = axes(f["on"])
    d = (p[:, n] - f["from_mm"]) * (1 if f["into"] == "+" else -1)
    wide, out = hole_radius(f, d), np.zeros(len(p), bool)
    for at in placed(f):
        out |= np.hypot(*(p[:, [u, v]] - at).T) <= wide
    return out


def _in_turned(f, p):
    u, v, n = axes(f["on"])
    a = "xyz".index(f["axis"])
    other = v if a == u else u
    x, y = p[:, other] - f["axis_at_mm"], p[:, n]
    q = {a: p[:, a], other: f["axis_at_mm"] + np.hypot(x, y)}
    return in_sketch(f["shapes"], np.stack([q[u], q[v]], 1)) & (np.abs(np.arctan2(y, x)) <= math.radians(f["angle_deg"]) / 2 + 1e-12)


def _ways(n):
    z = 1 - 2 * (np.arange(n) + 0.5) / n
    a = np.arange(n) * np.pi * (3 - 5 ** 0.5)
    ball = np.stack([np.sqrt(1 - z * z) * np.cos(a), np.sqrt(1 - z * z) * np.sin(a), z], 1)
    return np.concatenate([ball, np.eye(3), -np.eye(3)])


WAYS, MANY_WAYS = _ways(600), _ways(20000)


def _hollow(f, before, p, ways):
    """Is a point in the hollow of a shell: in the body, and further than the wall from every face that stays closed?"""
    out = member(before, p, ways)
    here = p[out]
    ok = np.ones(len(here), bool)
    for way in ways:
        left = np.flatnonzero(ok)
        if not len(left):
            break
        q = here[left] + way * f["wall_mm"]
        for want in f["open"]:
            (axis, at), = want.items()
            i = "xyz".index(axis)
            side = np.sign(at - here[left][:, i])
            q[:, i] = np.where((q[:, i] - at) * side >= 0, at - side * 1e-6, q[:, i])
        ok[left] = member(before, q, ways)
    out[np.flatnonzero(out)] = ok
    return out


def in_doubt(features, p):
    """Points in the hollow of a shell where a finished part may well be solid: a wall is made to 1 % (feeling for it in single directions finds the sliver of an
    inner corner late), and at an open side a slanting face is carried on past the opening, which leaves the wall under the rim thicker than asked for."""
    out = np.zeros(len(p), bool)
    if not len(p) or not any(f["op"] == "shell" for f in features):
        return out
    out |= member([{**f, "wall_mm": 1.01 * f["wall_mm"]} if f["op"] == "shell" else f for f in features], p, MANY_WAYS)
    for k, f in enumerate(features):
        for want in f["open"] if f["op"] == "shell" else []:
            (axis, at), = want.items()
            i, w = "xyz".index(axis), f["wall_mm"]
            for n in np.flatnonzero(~out & (abs(p[:, i] - at) <= w)):
                spots = p[n] + 1.5 * w * WAYS * (np.arange(3) != i)
                rim, below = spots.copy(), spots.copy()
                rim[:, i], below[:, i] = at - 1e-6 * np.sign(at - p[n, i]), at - w * np.sign(at - p[n, i])
                out[n] = (member(features[:k], rim) != member(features[:k], below)).any()
    return out


def tool(features, k, p, ways=WAYS):
    """What feature k by itself covers (or, for a shell, takes out)."""
    f = features[k]
    if f["op"] == "extrude":
        u, v, n = axes(f["on"])
        return (p[:, n] >= f["from_mm"]) & (p[:, n] <= f["to_mm"]) & in_sketch(f["shapes"], p[:, [u, v]])
    if f["op"] == "shell":
        return _hollow(f, features[:k], p, ways)
    if f["op"] == "mirror":
        i, q = "xyz".index(f["across"]), p.copy()
        q[:, i] = 2 * f.get("at_mm", 0) - q[:, i]
        return member(features[:k], q, ways)
    return {"revolve": _in_turned, "loft": _in_loft, "sweep": _in_bar, "hole": _in_hole}[f["op"]](f, p)


def member(features, p, ways=WAYS):
    """Is each point inside the part these features make, one after the other? ways: the directions in which a shell's wall is felt for; more find a wall round
    an inner corner more exactly."""
    out = np.zeros(len(p), bool)
    for k, f in enumerate(features):
        if f["op"] in ("fillet", "chamfer"):
            continue
        there = tool(features, k, p, ways)
        mode = "cut" if f["op"] in ("hole", "shell") else f.get("mode", "add")
        out = out | there if mode == "add" else out & ~there if mode == "cut" else out & there
    return out


# ---- points around what a feature makes

def _extent(s):
    kind = next(k for k in ("circle_mm", "rect_mm", "slot_mm", "hexagon_mm", "polygon_mm", "path_mm") if k in s)
    if kind in ("polygon_mm", "path_mm"):
        pts = np.array([q for p in s[kind] for q in ([p["through"], p["to"]] if isinstance(p, dict) else [p])], float)
        return pts.min(0), pts.max(0)
    half = np.broadcast_to(np.asarray(s[kind], float) / 2, 2) * (2 / math.sqrt(3) if kind == "hexagon_mm" else 1)
    return -half, half


def _near_shape(s, at, k, rng):
    lo, hi = _extent(s)
    q = (lo + hi) / 2 + (rng.random((k, 2)) - 0.5) * (hi - lo) * 1.3
    a = math.radians(s.get("turn_deg", 0))
    return q @ np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]]) + at


def around(f, box, k, rng):
    """Groups of k random points in and around each thing a feature makes. box: the part's own, 2 x 3."""
    if f["op"] == "sweep":
        out = []
        for a, b in zip(f["path_mm"], f["path_mm"][1:]):
            out.append(np.asarray(a, float) + (np.asarray(b, float) - a) * rng.uniform(-0.05, 1.05, (k, 1)) + rng.uniform(-0.8, 0.8, (k, 3)) * f["diameter_mm"])
        return out
    if f["op"] in ("shell", "mirror"):
        return [box[0] + (box[1] - box[0]) * rng.uniform(-0.05, 1.05, (k, 3)) for _ in range(4)]
    u, v, n = axes(f["on"])
    out = []

    def put(q, height):
        p = np.empty((len(q), 3))
        p[:, u], p[:, v], p[:, n] = q[:, 0], q[:, 1], height
        out.append(p)
    if f["op"] == "hole":
        way, wide = (1 if f["into"] == "+" else -1), max([f["diameter_mm"], *(f[c]["diameter_mm"] for c in ("counterbore", "countersink") if c in f)])
        far = f["depth_mm"] + f["diameter_mm"] / 2 if "depth_mm" in f else max((box[int(way > 0)][n] - f["from_mm"]) * way, 1e-3)
        for at in placed(f):
            put(at + rng.uniform(-0.75, 0.75, (k, 2)) * wide, f["from_mm"] + way * far * rng.uniform(0, 1.05 if "depth_mm" in f else 1, k))
        return out
    if f["op"] == "revolve":
        a = "xyz".index(f["axis"])
        for s in f["shapes"]:
            for at in placed(s):
                q, turn = _near_shape(s, at, k, rng), rng.uniform(-np.pi, np.pi, k)
                along, r = (q[:, 0], q[:, 1]) if a == u else (q[:, 1], q[:, 0])
                r = r - f["axis_at_mm"]
                p = np.empty((k, 3))
                p[:, a], p[:, v if a == u else u], p[:, n] = along, f["axis_at_mm"] + r * np.cos(turn), r * np.sin(turn)
                out.append(p)
        return out
    long = f["to_mm"] - f["from_mm"]
    for s in f["shapes"] if f["op"] == "extrude" else [f["start"], f["end"]]:
        for at in placed(s):
            put(_near_shape(s, at, k, rng), f["from_mm"] + long * rng.uniform(-0.1, 1.1, k))
    return out


def border(features, k, box, rng, each):
    """Pairs of points either side of the surface of feature k by itself: (just inside it, just outside), about `each` pairs for everything it makes."""
    ins, outs = [], []
    for group in around(features[k], box, 6 * each, rng):
        there = tool(features, k, group)
        a, b = group[there], group[~there]
        if len(a) and len(b):
            ins.append(a[rng.integers(0, len(a), each)])
            outs.append(b[rng.integers(0, len(b), each)])
    if not ins:
        return np.empty((0, 3)), np.empty((0, 3))
    return squeeze(lambda p: tool(features, k, p), np.concatenate(ins), np.concatenate(outs))


def squeeze(test, a, b, gap=0.03):
    """Bring each pair (a where the test holds, b where it doesn't) together to `gap` mm around the surface between them."""
    for _ in range(40):
        middle = (a + b) / 2
        there = test(middle)[:, None]
        a, b = np.where(there, middle, a), np.where(there, b, middle)
        if np.linalg.norm(b - a, axis=1).max() < gap:
            break
    return a, b
