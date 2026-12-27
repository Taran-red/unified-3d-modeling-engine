"""The verifier's own measuring of sectional, roller and sliding doors: the room each needs, worked out again from the job, against the Clearance
shape in the model, and what stands in it. Shares no code with gates.py."""
import numpy as np

TOL = 1.0  # mm
TOUCH = 5.0  # mm: what only touches the room isn't in it


def wanted(o):
    """The room as [x0, x1, y0, y1, z0, z1]. o: {"kind", "width", "height"} and, where the job gives them, lift, slides_to, headroom, side, depth."""
    w, h, up = o["width"], o["height"], o.get("lift") or 0
    if o["kind"] == "sliding":
        s, y, top = o.get("side", 100), o.get("depth") or 250, h + (o.get("headroom") or 300)
        out, reach = [], [0, w]
        size = w / (2 if o["slides_to"] == "both" else 1)
        if o["slides_to"] != "end":
            out.append([-size - s, 0, 0, y, 0, h])
            reach[0] = -size
        if o["slides_to"] != "start":
            out.append([w, w + size + s, 0, y, 0, h])
            reach[1] = w + size
        return [*out, [reach[0] - s, reach[1] + s, 0, y, h, top]]
    s = o.get("side", 125 if o["kind"] == "roller" else 100)
    out = [[-s, 0, 0, 150, 0, h], [w, w + s, 0, 150, 0, h]]
    if o["kind"] == "roller":
        return [*out, [-s, w + s, 0, o.get("depth") or 500, h, h + (o.get("headroom") or 500)]]
    if up >= h:  # straight up
        return [*out, [-s, w + s, 0, o.get("depth") or 500, h, h + (o.get("headroom") or h + 230)]]
    y = o.get("depth") or h - up + 500
    if up:
        out.append([-s, w + s, 0, min(500, y), h, h + up])
    return [*out, [-s, w + s, 0, y, h + up, h + (o.get("headroom") or up + 410)]]


def room(ifc, door, frame):
    """The boxes of a door's Clearance shape in the opening's own frame (a 4 x 4 matrix to the world, mm)."""
    import ifcopenshell.geom
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu
    m, back, out = np.array(up.get_local_placement(door.ObjectPlacement), float), np.linalg.inv(frame), []
    m[:3, 3] *= uu.calculate_unit_scale(ifc) * 1000
    for rep in door.Representation.Representations if door.Representation else ():
        for solid in rep.Items if rep.RepresentationIdentifier == "Clearance" else ():
            v = np.array(ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), solid).verts).reshape(-1, 3) * 1000
            v = np.c_[v, np.ones(len(v))] @ m.T @ back.T
            out.append((v.min(0)[:3].tolist(), v.max(0)[:3].tolist()))
    return out


def differs(boxes, o):
    """What is wrong with the room in the model, given as (low corner, high corner) pairs in the opening's own frame."""
    want, left, out = np.array(wanted(o), float), [np.array(b, float).T.reshape(-1) for b in boxes], []
    for w in want:
        off = [np.abs(b - w).max() for b in left]
        if off and min(off) <= TOL:
            left.pop(int(np.argmin(off)))
        else:
            out.append(f"it doesn't say that {w[0]:.0f} to {w[1]:.0f} mm along the wall, {w[3] - w[2]:.0f} mm deep and {w[4]:.0f} to {w[5]:.0f} mm high has to stay free")
    return out + [f"it keeps {b[0]:.0f} to {b[1]:.0f} mm along the wall, {b[4]:.0f} to {b[5]:.0f} mm high free, which it doesn't need" for b in left]


SIDES = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])


def corners(low, high):
    """A box's corners, in the order SIDES has its faces."""
    return np.array([[(low, high)[i][0], (low, high)[j][1], (low, high)[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)], float)


def blocked(boxes, verts, faces):
    """Whether a closed mesh, in the same frame, reaches into any of the boxes by more than TOUCH."""
    lo, hi = verts.min(0), verts.max(0)
    for a, b in boxes:
        a, b = np.array(a, float) + TOUCH, np.array(b, float) - TOUCH
        if (b <= a).any() or (hi <= a).any() or (lo >= b).any():
            continue
        if _faces_in(a, b, verts[faces]) or _inside((a + b) / 2, verts[faces]):
            return True
    return False


def _faces_in(a, b, tris):
    """Whether any triangle meets a box: no axis keeps the two apart (separating axes)."""
    middle, half = (a + b) / 2, (b - a) / 2
    t = tris - middle
    apart = ((t.min(1) > half) | (t.max(1) < -half)).any(1)
    edges = np.roll(t, -1, axis=1) - t
    axes = [np.cross(edges[:, 0], edges[:, 1])] + [np.cross(np.eye(3)[i], edges[:, k]) for i in range(3) for k in range(3)]
    for n in axes:
        d = np.einsum("tij,tj->ti", t, n)
        reach = np.abs(n) @ half
        apart |= (d.min(1) > reach) | (d.max(1) < -reach)
    return bool((~apart).any())


def _inside(p, tris):
    """Whether a point is in a closed mesh: how often its faces go round it."""
    a, b, c = (tris[:, i] - p for i in range(3))
    la, lb, lc = (np.linalg.norm(v, axis=1) for v in (a, b, c))
    top = np.einsum("ij,ij->i", a, np.cross(b, c))
    low = la * lb * lc + np.einsum("ij,ij->i", a, b) * lc + np.einsum("ij,ij->i", b, c) * la + np.einsum("ij,ij->i", c, a) * lb
    return abs(np.arctan2(top, low).sum() / (2 * np.pi)) > 0.5


def open_at(o):
    """Where a plan shows the open door: [x0, x1, y0, y1] in the opening's frame."""
    w, h, up = o["width"], o["height"], o.get("lift") or 0
    if o["kind"] == "sliding":
        size = w / (2 if o["slides_to"] == "both" else 1)
        return [r for r, not_to in (([-size, 0, 0, 100], "end"), ([w, w + size, 0, 100], "start")) if o["slides_to"] != not_to]
    high = max(wanted(o), key=lambda b: b[5])
    return [[high[0], high[1], 0, high[3]] if o["kind"] == "roller" or high[3] <= 500 else [0, w, 0, high[3]]]


def kind_said(door):
    """Which of these doors its type says it is, or None."""
    import ifcopenshell.util.element as ue
    of = ue.get_type(door)
    op = getattr(of, "OperationType", None) or ""
    return "sectional" if of is not None and op == "USERDEFINED" and of.Name == "Sectional door" else "roller" if op == "ROLLINGUP" else "sliding" if "SLIDING" in op else None


def changed(old, new):
    """What is wrong with the room of a door that was changed, against the same door in the model as it was opened."""
    import ifcopenshell.geom
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu
    kind, seen = kind_said(old), []
    for door in (old, new):
        m = np.array(up.get_local_placement(door.ObjectPlacement), float)
        m[:3, 3] *= uu.calculate_unit_scale(door.file) * 1000
        shape = ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), door)
        v = np.array(shape.geometry.verts).reshape(-1, 3) * 1000
        seen.append((room(door.file, door, m), (v[:, 0].max(), v[:, 2].max())))
    (before, size), (after, now) = seen
    return not_followed(before, after, kind, size, now) if kind and before else []


def not_followed(before, after, kind, size, new):
    """What is wrong with the room of a door that got another size; size, new: (width, height). What lies beside and above it for its tracks stays, a
    leaf that lies under the ceiling or stands beside the opening takes as much more as the door has grown."""
    if not after:
        return ["the room it needs is gone"]
    def said(boxes, w, h):  # noqa: E301
        b = np.array(boxes, float)
        lo, hi = b[:, 0].min(0), b[:, 1].max(0)
        return np.array([-lo[0], hi[0] - w, hi[1] - lo[1], hi[2] - h])
    a, b, wider, higher = said(before, *size), said(after, *new), new[0] - size[0], new[1] - size[1]
    if kind == "sliding":
        ways = [k for k in (0, 1) if a[k] > size[0] / 2]
        for k in ways:
            a[k] += wider / len(ways)
    elif kind == "sectional":
        a[3 if a[2] <= 500 else 2] += higher
        a[2] = max(a[2], 500) if a[2] > 500 or higher < 0 else a[2]
    words = ("before its opening's start", "past its opening's end", "deep", "above it")
    return [f"the room {w} is {y:.0f} mm, but {x:.0f} mm is needed at its new size" for w, x, y in zip(words, a, b) if abs(x - y) > 2]


def symbols(root):
    """{door guid: [the corners of each outline drawn for it, on paper]}."""
    from drawcheck import path_vertices
    out = {}
    for g in root.getElementsByTagName("g"):
        if g.getAttribute("class") == "blender-mcp-gate":
            out[g.getAttribute("data-door")] = [np.array(path_vertices(p.getAttribute("d")), float) for p in g.getElementsByTagName("path")]
    return out


def symbol_off(found, corners, place, tol=0.15):
    """The outlines (corners in world mm) that aren't drawn as they should be."""
    out = []
    for c in corners:
        want = np.array([place(np.array([*p[:2], 0.0])) for p in c], float)
        near = lambda q: len(q) >= 4 and all(np.linalg.norm(q - p, axis=1).min() < tol for p in want) and all(np.linalg.norm(want - p, axis=1).min() < tol for p in q)  # noqa: B023,E731
        if not any(near(q) for q in found):
            out.append(c)
    return out + (["one more"] if len(found) > len(corners) else [])
