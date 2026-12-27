"""The verifier's own measuring of loading docks: sight lines and extents of the finished solids, in the dock's own frame. Shares no code with docks.py,
which lays them out."""
import numpy as np

from pitcheck import hits

TOL = 1.0  # mm


def sort(e):
    """What part of a dock an element is: its own word for one of a dock's parts, or its class."""
    return e.ObjectType if (e.ObjectType or "").startswith("Dock ") else e.is_a()


def _in(p, frame):
    return {**p, "verts": (np.asarray(p["verts"], float) - frame[:3, 3]) @ frame[:3, :3]}


def _span(parts):
    v = np.concatenate([p["verts"] for p in parts])
    return v.min(0), v.max(0)


def _off(name, got, want):  # want: from and to, along the edge, into the building and in height; None where any will do
    return [f"{name} runs from {a:.0f} to {b:.0f} mm {way}, not {c:g} to {d:g}" for way, (a, b), pair in zip(("along the edge", "into the building", "in height"), zip(*got), want)
            if pair for c, d in [pair] if abs(a - c) > TOL or abs(b - d) > TOL]


def dock(parts, floor, wall, frame, want):
    """What is wrong with one dock. parts, floor, wall (the door's): {"verts" (world mm), "faces", and "sort" of the parts}. frame: 4 x 4, its origin in the
    middle of the door at the floor's edge, x along the edge, y into the building, z up from the floor. want: "width", "length", "deep", "wall", "base", "yard",
    "bumper" ({"size", "out"} or None), "canopy" ({"out", "clear", "thick"} or None)."""
    parts, floor, wall = [_in(p, frame) for p in parts], _in(floor, frame), _in(wall, frame)
    of = lambda sort: [p for p in parts if p["sort"] == sort]  # noqa: E731
    pit, half, long, deep = of("IfcWall") + of("IfcSlab"), want["width"] / 2, want["length"], want["deep"]
    if not pit:
        return ["it has no pit"]
    outer = half + want["wall"]
    out = _off("its pit", _span(pit), [(-outer, outer), (0, long + want["wall"]), (-deep - want["base"], 0)])
    for z in (-0.03 * deep, -0.5 * deep, -0.97 * deep):
        for y in (3, 0.3 * long, 0.8 * long, long - 3):
            for way in (-1, 1):
                d = hits(pit, [0, y, z], [way, 0, 0])
                if not len(d) or abs(d[0] - half) > TOL:
                    out.append(f"its pit is {'open on a side' if not len(d) else f'{d[0]:.0f} mm from its middle to a side wall, not {half:g}'}")
                elif not np.any(np.abs(d - outer) < TOL):
                    out.append(f"a wall of its pit isn't {want['wall']:g} mm thick")
        for x in (-0.95 * half, 0.1 * half, 0.95 * half):
            d = hits(pit, [x, 3, z], [0, 1, 0])
            if not len(d) or abs(d[0] + 3 - long) > TOL:
                out.append(f"its pit isn't {long:g} mm long" if len(d) else "its pit is open at the back")
            elif not np.any(np.abs(d + 3 - long - want["wall"]) < TOL):
                out.append(f"the back wall of its pit isn't {want['wall']:g} mm thick")
            if len(hits([*pit, floor], [x, 3, z], [0, -1, 0])):
                out.append("its pit isn't open to the yard")
    for x in (-0.95 * half, 0.1 * half, 0.95 * half):
        for y in (3, 0.5 * long, long - 3):
            d = hits([*pit, floor], [x, y, 1], [0, 0, -1])
            if not len(d) or abs(d[0] - 1 - deep) > TOL:
                out.append(f"its pit is {d[0] - 1:.0f} mm deep, not {deep:g}" if len(d) else "its pit has no bottom")
            elif not np.any(np.abs(d - 1 - deep - want["base"]) < TOL):
                out.append(f"the base of its pit isn't {want['base']:g} mm thick")
    for x, y in ((-outer - 6, 0.5 * long), (outer + 6, 0.5 * long), (0, long + want["wall"] + 6)):
        d = hits([floor], [x, y, 1], [0, 0, -1])
        if not len(d) or abs(d[0] - 1) > TOL:
            out.append("the floor doesn't meet its pit")
    for x in (-outer - 6, outer + 6):
        d = hits([floor], [x, 0.5 * long, -5], [0, -1, 0])
        if not len(d) or abs(d[-1] - 0.5 * long) > TOL:
            out.append("it isn't at the edge of the floor")
    deck = of("Dock leveller")
    if len(deck) != 1:
        out.append("it has no leveller")
    else:
        lo, hi = _span(deck)
        if abs(hi[2]) > TOL or any(not len(d) or abs(d[0] - 1) > TOL for x in (-0.9, 0, 0.9) for y in (0.02, 0.5, 0.98) for d in [hits(deck, [x * half, y * long, 1], [0, 0, -1])]):
            out.append("its leveller isn't level with the floor")
        if not all(3 <= g <= 40 for g in (lo[0] + half, half - hi[0], long - hi[1])) or abs(lo[1]) > TOL or lo[2] < -deep - TOL:
            out.append("its leveller doesn't fit its pit with a gap at the sides and the back")
    pads, asked = sorted(of("Dock bumper"), key=lambda p: p["verts"][:, 0].min()), want.get("bumper")
    if len(pads) != (2 if asked else 0):
        out.append(f"it has {len(pads)} bumpers, not {2 if asked else 0}")
    elif asked:
        (wide, high), to = asked["size"], asked["out"]
        for p, x in zip(pads, ((-half - wide, -half), (half, half + wide))):
            out += _off("a bumper", _span([p]), [x, (-to, 0), (-high, 0)])
    roof, asked = of("Dock canopy"), want.get("canopy")
    if len(roof) != (1 if asked else 0):
        out.append("it has no canopy" if asked else "it has a canopy that nobody asked for")
    elif asked:
        lo, hi = _span(roof)
        near = [t for x in (-half, half) for t in hits([wall], [x, -50000, lo[2] + 5], [0, 1, 0])[:1]]
        face = min(near) - 50000 if near else wall["verts"][:, 1].min()
        out += _off("its canopy", (lo, hi), [None, (face - asked["out"], face), (asked["clear"] - want["yard"], asked["clear"] - want["yard"] + asked["thick"])])
        if abs(lo[0] + hi[0]) > 2 * TOL or hi[0] < half - TOL:
            out.append("its canopy isn't in the middle above it")
    if deep + want["base"] > want["yard"] + TOL:
        out.append("its pit goes deeper than the yard")
    return list(dict.fromkeys(out))


def where(door, floor, axes, beside):
    """The frame dock() measures in, from the door, the floor and the wall's own axes (3 x 3): the floor's edge is where a line across the wall, `beside` mm or
    more from the door's middle, leaves the floor on its short side."""
    d, v = np.asarray(door["verts"], float) @ axes, np.asarray(floor["verts"], float) @ axes
    turned, middle, top = {**floor, "verts": v}, (d.min(0) + d.max(0)) / 2, v[:, 2].max()
    far = v[:, 1].min() - 1000
    ends = [far + t for x in (beside + 6, -beside - 6, beside + 500, -beside - 500) for t in hits([turned], [middle[0] + x, far, top - 5], [0, 1, 0])]
    if not ends:
        raise ValueError("the floor doesn't lie at the door")
    way = 1 if max(ends) - middle[1] > middle[1] - min(ends) else -1
    frame = np.eye(4)
    frame[:3, :3] = axes @ np.diag([way, way, 1])
    frame[:3, 3] = axes @ [middle[0], min(ends) if way > 0 else max(ends), top]
    return frame


def in_the_way(parts, other, frame):
    """Does another thing, a dock wall say, stand in the mouth of the pit?"""
    pit = [_in(p, frame) for p in parts]
    lo, hi = _span([p for p in pit if p.get("sort", "").startswith("Ifc") or "pit" in p.get("name", "pit")])
    thing = _in(other, frame)
    return any(len([d for d in hits([thing], [x, -2000, z], [0, 1, 0]) if d < 2000 + hi[1]]) for x in np.linspace(lo[0] + 5, hi[0] - 5, 7) for z in np.linspace(lo[2] + 5, -5, 5))
