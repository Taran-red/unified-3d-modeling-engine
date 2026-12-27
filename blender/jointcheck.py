"""The verifier's own measuring of the saw cuts in a floor: sight lines through the finished slab just under its top, just above the bottom of the cuts and just
below it, both ways across. Every narrow gap has to be a joint of the job, at its place, as wide and as deep. Plain numpy; shares no code with joints.py."""
import numpy as np

from pitcheck import hits

TOL = 1.0  # mm
NARROW = 60.0  # wider gaps are pits and openings


def solid(item, start, way):
    """The stretches of a sight line that are in the slab: [(from, to)]."""
    d = hits([item], start, way)
    return list(zip(d[::2], d[1::2]))


def problems(slab, want):
    """want: {"x", "y" (where the joints are, world mm), "depth", "width"}."""
    lo, hi = slab["verts"].min(0), slab["verts"].max(0)
    out, deep, wide = [], want["depth"], want["width"]
    for k, name in enumerate("xy"):
        other, way = 1 - k, np.eye(3)[k]
        cross = [c for c in lo[other] + (hi[other] - lo[other]) * (np.arange(1, 14) * 0.618034 % 1) if all(abs(c - j) > wide for j in want["yx"[k]])]
        found, right = {}, {}
        for c in cross:
            start = np.zeros(3)
            start[k], start[other] = lo[k] - 10, c
            level = lambda below: solid(slab, start + [0, 0, hi[2] - below], way)  # noqa: B023,E731
            under, above_bottom, below_bottom = level(1), level(deep - 1), level(deep + 1)
            gaps = lambda s: [(a[1] - 10 + lo[k], b[0] - 10 + lo[k]) for a, b in zip(s, s[1:]) if b[0] - a[1] < NARROW]  # noqa: B023,E731
            for a, b in gaps(under):
                at = min(want[name], key=lambda j: abs((a + b) / 2 - j), default=None)  # noqa: B023
                if at is None or abs((a + b) / 2 - at) > TOL:
                    out.append(f"there is a cut at {name} {(a + b) / 2:.0f} that nobody asked for")
                elif abs(b - a - wide) > 0.5:
                    out.append(f"the joint at {name} {at:.0f} is {b - a:.1f} mm wide, not {wide:g} mm wide")
                else:
                    found[at] = found.get(at, 0) + 1
                    if not any(p < at < q for p, q in gaps(above_bottom)) or any(p < at < q for p, q in gaps(below_bottom)):
                        out.append(f"the joint at {name} {at:.0f} isn't {deep:g} mm deep")
            for j in want[name]:  # wherever the slab goes on at both sides below the cut, there has to be one
                if any(p - 10 + lo[k] < j - wide and j + wide < q - 10 + lo[k] for p, q in below_bottom) or any(p < j < q for p, q in gaps(below_bottom)):
                    right[j] = right.get(j, 0) + 1
        for j in want[name]:
            if not right.get(j):
                out.append(f"the joint at {name} {j:.0f} is not in the slab")
            elif found.get(j, 0) < right[j]:
                out.append(f"there is no joint at {name} {j:.0f}" + (" all the way" if found.get(j) else ""))
    return list(dict.fromkeys(out))


def notes(root):
    """What the notes of a sheet say, as one text."""
    return " ".join("".join(c.data for c in t.childNodes if c.nodeType == 3) for t in root.getElementsByTagName("text") if t.getAttribute("class") == "blender-mcp-note")


def lines_missing(root, wanted, place, seen=None):
    """Which joints a plan doesn't draw: at every point of one that shows there has to be a line along it. wanted: [(start, end)], world mm;
    seen: tells of points on paper whether the slab can be seen there."""
    from drawcheck import path_vertices
    pieces = []
    for g in root.getElementsByTagName("g"):
        if g.getAttribute("ifc:guid") or g.getAttribute("class") == "projection":
            for p in g.childNodes:
                if p.nodeName == "path":
                    for line in p.getAttribute("d").split("M")[1:]:
                        corners = path_vertices("M" + line)
                        pieces += list(zip(corners, corners[1:]))
    a, b = (np.array([p[i] for p in pieces], float).reshape(-1, 2) for i in (0, 1))
    out = []
    for start, end in wanted:
        points = np.array([place(start + (end - start) * t) for t in np.linspace(0.01, 0.99, 60)])
        if seen is not None:
            points = points[seen(points)]
        way = place(end) - place(start)
        way = way / np.linalg.norm(way)
        near = np.abs((a - points[0]) @ [-way[1], way[0]]) < 0.12 if len(points) else np.zeros(0, bool)
        near &= np.abs((b - points[0]) @ [-way[1], way[0]]) < 0.12 if len(points) else False
        s, t = np.sort([a[near] @ way, b[near] @ way], axis=0) if near.any() else (np.zeros(0), np.zeros(0))
        on = points @ way
        if len(points) and np.mean(((on[:, None] >= s - 0.1) & (on[:, None] <= t + 0.1)).any(1)) < 0.95:
            out.append((start, end))
    return out
