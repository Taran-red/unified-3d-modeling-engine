"""The verifier's own measuring of footings: is every pad, strip and ground beam where the job wants it and as large, does each column and gable post of a
hall stand on one, and do the ground beams close the gaps between them? Plain numpy; shares no code with footings.py, which lays them out."""
import numpy as np

TOL = 1.0  # mm
WALLS = {"first line": (0, 0), "last line": (0, 1), "start gable": (1, 0), "end gable": (1, 1)}  # the axis along it, and which end of the other


def block(p, want):
    """What is wrong with one footing. want: "at" (the middle of its plan), "direction" (degrees), "size" (along that, across), "depth", "top", "pedestal"
    ({"size", "height"} or None: then `top` is the pedestal's)."""
    a = np.radians(want["direction"])
    v = p["verts"] - [*want["at"], want["top"]]
    v = np.stack([v[:, 0] * np.cos(a) + v[:, 1] * np.sin(a), v[:, 1] * np.cos(a) - v[:, 0] * np.sin(a), v[:, 2]], 1)
    neck, (along, across), deep = want["pedestal"], want["size"], want["depth"]
    high = neck["height"] if neck else 0.0
    out, volume = [], along * across * deep
    if abs(v[:, 2].max()) > TOL:
        out.append(f"its top is {v[:, 2].max():.0f} mm off")
    if abs(v[:, 2].min() + high + deep) > TOL:
        out.append(f"it reaches {-v[:, 2].min():.0f} mm down from its top, not {high + deep:g}")
    out += _box(v[v[:, 2] < -high + TOL], along, across, "pad" if neck else "footing")
    if neck:
        out += _box(v[v[:, 2] > -TOL], *neck["size"], "pedestal")
        volume += neck["size"][0] * neck["size"][1] * high
    if not out and abs(_volume(p) / volume - 1) > 0.002:
        out.append(f"it has {_volume(p) / 1e9:.3f} m3, not {volume / 1e9:.3f}")
    return out


def _box(v, along, across, what):
    if not len(v):
        return [f"its {what} isn't there"]
    away = max(abs(v[:, i].min() + s / 2) for i, s in ((0, along), (1, across)))
    away = max(away, *(abs(v[:, i].max() - s / 2) for i, s in ((0, along), (1, across))))
    return [f"the sides of its {what} are up to {away:.0f} mm from where they should be"] if away > TOL else []


def hall(parts, stand, slabs, asked):
    """parts: the footings, stand: the hall's columns, base plates and gable posts, slabs: what may lie between, items as in claddingcheck.py, in the hall's
    own axes. asked: span, spans, bays, column (width, depth), pad, post_pad, pedestal, top, beam ({"width", "depth", "top"} or None), outer: how far the
    beams' outer face is from the first line of columns and from the first frame. {"pads", "beams", "concrete_m3", "problems"}."""
    frames, rows = np.cumsum([0.0, *asked["bays"]]), [asked["span"] * i for i in range(asked["spans"] + 1)]
    problems, left = [], list(parts)
    plates = [p for p in stand if p["class"] == "IfcPlate"]
    pads = []
    for c in stand:
        if c["class"] == "IfcPlate":
            continue
        lo, hi = c["verts"].min(0), c["verts"].max(0)
        at = (lo + hi)[:2] / 2
        main = min(abs(frames - at[0])) < TOL and min(abs(np.array(rows) - at[1])) < TOL
        foot = min(plates, key=lambda q: abs(_middle(q) - at).max(), default=None) if main else None
        if foot is not None and abs(_middle(foot) - at).max() < TOL:
            lo = foot["verts"].min(0)
            hi = foot["verts"].max(0)
        near = min(left, key=lambda q: abs(_middle(q) - at).max(), default=None)
        if near is None or abs(_middle(near) - at).max() > 100:
            problems.append(f"{c['name']}: there is nothing under it")
            continue
        left = [q for q in left if q is not near]
        size = asked["pad"] if main else asked["post_pad"]
        want = {"at": at, "direction": 0, "size": size["size"], "depth": size["depth"], "top": asked["top"], "pedestal": asked["pedestal"]}
        problems += [f"{near['name']}, under {c['name']}: {x}" for x in block(near, want)]
        gap = lo[2] - near["verts"][:, 2].max()
        if gap > TOL and not any(_fills(s, at, lo[2] - gap, lo[2]) for s in slabs):
            problems.append(f"{c['name']} stands {gap:.0f} mm above its footing, with no slab between them")
        elif gap < -TOL:
            problems.append(f"{c['name']} stands {-gap:.0f} mm down in its footing")
        pads.append((at, size, near))
    beams = 0
    for name, (axis, end) in WALLS.items() if asked["beam"] else ():
        line = (rows[-1] if axis == 0 else frames[-1]) if end else 0.0
        row = sorted((p for p in pads if abs(p[0][1 - axis] - line) < max(asked["column"])), key=lambda p: p[0][axis])
        for a, b in zip(row, row[1:]):
            found, said = _between(left, axis, line, end, a, b, asked)
            if found is None:
                problems.append(f"{name}: there is no ground beam between {a[0][axis]:.0f} and {b[0][axis]:.0f} mm")
                continue
            left = [q for q in left if q is not found]
            beams += 1
            problems += [f"{found['name']}: this ground beam {x}" for x in said]
    problems += [f"{p['name']}: the hall has no place for this footing" for p in left]
    return {"pads": len(pads), "beams": beams, "concrete_m3": round(sum(_volume(p) for p in parts) / 1e9, 2), "problems": problems}


def _between(left, axis, line, end, a, b, asked):
    beam, outer = asked["beam"], asked["outer"][axis]
    near = next((q for q in left if a[0][axis] < _middle(q)[axis] < b[0][axis] and abs(_middle(q)[1 - axis] - line) < outer), None)
    if near is None:
        return None, []
    lo, hi, said = near["verts"].min(0), near["verts"].max(0), []
    face = line + outer if end else line - outer
    got = (lo[1 - axis], hi[1 - axis])
    want = (face - beam["width"], face) if end else (face, face + beam["width"])
    if max(abs(p - q) for p, q in zip(got, want)) > TOL:
        said.append(f"lies from {got[0]:.0f} to {got[1]:.0f} mm across the wall, not {want[0]:.0f} to {want[1]:.0f}")
    if abs(hi[2] - beam["top"]) > TOL or abs(lo[2] - beam["top"] + beam["depth"]) > TOL:
        said.append(f"goes from {lo[2]:.0f} to {hi[2]:.0f} mm high, not {beam['top'] - beam['depth']:g} to {beam['top']:g}")
    for (_, _, pad), at, way in ((a, lo[axis], 1), (b, hi[axis], -1)):
        v = pad["verts"]
        neck = asked["pedestal"]
        beside = v[v[:, 2] > v[:, 2].max() - TOL] if neck and beam["top"] - beam["depth"] > v[:, 2].max() - neck["height"] - TOL else v
        side = beside[:, axis].max() if way > 0 else beside[:, axis].min()
        if abs(at - side) > TOL:
            said.append(f"ends {abs(at - side):.0f} mm {'short of' if (at - side) * way > 0 else 'inside'} {pad['name']}")
    if abs(_volume(near) / float(np.prod(hi - lo)) - 1) > 0.002:
        said.append("isn't a plain block")
    return near, said


def _middle(p):
    return (p["verts"].min(0) + p["verts"].max(0))[:2] / 2


def _volume(p):
    a, b, c = (p["verts"][p["faces"][:, i]] for i in range(3))
    return abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum())) / 6


def _fills(slab, at, low, high):
    """Does a slab lie at a place on plan from one height to another?"""
    a, b, c = (slab["verts"][slab["faces"][:, i]] for i in range(3))
    cross = lambda u, v: u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]  # noqa: E731
    flat = cross((b - a)[:, :2], (c - a)[:, :2])
    keep = abs(flat) > 1e-6
    a, b, c, flat = a[keep], b[keep], c[keep], flat[keep]
    d = np.asarray(at)[None, :2] - a[:, :2]
    v, w = cross(d, (c - a)[:, :2]) / flat, cross((b - a)[:, :2], d) / flat
    z = (a[:, 2] + v * (b - a)[:, 2] + w * (c - a)[:, 2])[(v > -1e-6) & (w > -1e-6) & (v + w < 1 + 1e-6)]
    return len(z) > 0 and z.min() < low + TOL and z.max() > high - TOL
