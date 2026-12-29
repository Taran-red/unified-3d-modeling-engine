"""Which edges of the model a view shows beyond its plane, and which are hidden.

The drawing engine works this out from exact solids. On furniture and door handles made of thousands of flat faces that takes hours, or
crashes. This does it from meshes: every edge is a line on paper that gets nearer or further away, every face covers the stretch of it
that runs behind the face, and what no face covers is drawn. Exact for flat faces; round parts are as round as their mesh."""
import json
import multiprocessing

import numpy as np

import equipment
from common import planned, solids_only

BEHIND = 1.0  # mm of the model: what is no further behind a face than this lies on it
SLACK = 1e-4  # mm of paper: a line right behind the seam between two faces is behind both
EDGE_ON = 0.01  # a face turned away from the viewer this much (as the cosine) covers nothing
TURNED = 1e-5  # a face towards the viewer by less than this (as the cosine) is seen edge on: rounding, not a bend
PIECE = 4.0  # mm of paper: long lines are dealt with in pieces
CELL = 0.6  # mm of paper: only lines and faces near the same spot are compared
SHORT = 0.005  # mm of paper: nobody sees it
MANY = 400  # cells a face may touch before it is compared with the lines directly
AT_ONCE = 2_000_000


class Beyond:
    """What the views of a model show beyond their planes. Each view is worked out once and enlarged for other scales."""

    def __init__(self, ifc):
        import ifcopenshell.geom
        self.parts, self.views, self.edges = [], {}, {}
        settings = solids_only(ifcopenshell.geom.settings(), ifc)
        settings.set("use-world-coords", True)
        settings.set("mesher-angular-deflection", 0.1)
        it = ifcopenshell.geom.iterator(settings, ifc, multiprocessing.cpu_count(), exclude=["IfcOpeningElement", "IfcSpace", *planned(ifc)])
        more = it.initialize()
        while more:
            shape = it.get().geometry
            verts, faces = np.array(shape.verts).reshape(-1, 3) * 1000, np.array(shape.faces).reshape(-1, 3)
            self.parts.append((verts, faces, meets(verts, faces)))
            more = it.next()

    def draw(self, group, scale):
        """Put the lines into a view of the drawing engine, behind what it cuts."""
        plane, page = json.loads(group.getAttribute("ifc:plane")), json.loads(group.getAttribute("ifc:matrix3"))
        key = tuple(round(x, 5) for row in plane for x in row)
        if key not in self.views:
            self.views[key] = self.lines(plane, scale) * scale
        doc = group.ownerDocument
        own = doc.createElement("g")
        own.setAttribute("class", "projection")
        for a, b in self.views[key] / scale + (page[0][2], page[1][2]):
            path = doc.createElement("path")
            path.setAttribute("d", f"M{a[0]:.4f},{a[1]:.4f} L{b[0]:.4f},{b[1]:.4f}")
            own.appendChild(path)
        group.insertBefore(own, group.firstChild)


    def lines(self, plane, scale):
        return lines(self.parts, plane, [[0, 0, 0], [0, 0, 0]], scale, self.edges)


def lines(parts, plane, page, scale, known=None):
    """The lines [n, 2, 2] (mm of paper) of everything beyond a view's plane that can be seen, each stretch once.
    parts: [(verts in world mm, faces, and what meets() finds in them, if wanted)]; plane and page: the view's ifc:plane and ifc:matrix3.
    known: keeps the edges of the parts from one view to the next, which takes as long as the rest of a view."""
    known = {} if known is None else known
    plane = np.asarray(plane, float)
    u, w, towards, origin = plane[:3, 0], plane[:3, 1], plane[:3, 2], plane[:3, 3] * 1000
    see = lambda p: np.stack([page[0][2] + (p - origin) @ u / scale, page[1][2] - (p - origin) @ w / scale, (p - origin) @ towards], -1)  # noqa: E731
    drawn, covers, caps = [], [], []
    for n, (verts, faces, *joints) in enumerate(parts):
        verts, faces = np.asarray(verts, float).reshape(-1, 3), np.asarray(faces, int).reshape(-1, 3)
        depth = (verts - origin) @ towards
        if not len(faces) or depth.min() >= -0.02:
            continue
        if n not in known:
            known[n] = equipment.edges(verts, faces, faint=True)
        ends, normals, soft, faint, beside = known[n]
        flat = verts[faces]
        across = np.cross(flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0])
        size = np.linalg.norm(across, axis=1)
        closed = not (normals[:, 0] == normals[:, 1]).all(1).any()
        out = -1.0 if closed and np.einsum("ij,ij->", flat[:, 0] - verts[0], across) < 0 else 1.0
        side = normals @ towards * out
        turns = side[:, 0] * side[:, 1] <= 1e-6
        away = closed & (side < -1e-6).all(1)
        drawn.append(see(ends[(~soft | turns) & ~away]))
        shown = beside @ towards * out > TURNED
        drawn.append(see(faint[shown[:, 0] != shown[:, 1]]))
        drawn += [see(j) for j in joints if len(j)]
        facing = across @ towards * out / np.maximum(size, 1e-12)
        covers.append(see(flat[(facing > EDGE_ON) if closed else (abs(facing) > EDGE_ON)]))
        if depth.max() > 0:
            ring = cut(see(flat))
            if closed or goes_round(ring):  # a sheet such as the ground has no inside to hide things in
                caps.append(ring)
    if not drawn:
        return np.zeros((0, 2, 2))
    drawn, covers = np.concatenate(drawn), np.concatenate(covers)
    drawn = beyond(drawn)
    drawn = drawn[np.linalg.norm(drawn[:, 1, :2] - drawn[:, 0, :2], axis=1) > SHORT]
    covers = covers[covers[..., 2].min(1) < -BEHIND]
    if not len(drawn):
        return np.zeros((0, 2, 2))
    small = chop(drawn)
    if len(covers):
        small, covers = nearest(small, covers)
        small = uncovered(small, covers)
    for cap in caps:
        small = outside(small, cap)
    return joined(small[..., :2])


def bodies(verts, faces):
    """A part's separate closed bodies: [their triangles, [n, 3, 3]]."""
    _, first, to = np.unique(np.round(verts, 2), axis=0, return_index=True, return_inverse=True)
    f = to.ravel()[faces]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    name = np.arange(len(first))  # the smallest corner number spreads over a body
    while len(f):
        new = name.copy()
        low = name[f].min(1)
        for k in range(3):
            np.minimum.at(new, f[:, k], low)
            np.minimum.at(new, name[f[:, k]], low)
        new = new[new]
        if (new == name).all():
            break
        name = new
    of = name[f[:, 0]] if len(f) else np.zeros(0, int)
    if len(np.unique(of)) < 2:
        return []
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    e, many = np.unique(e, axis=0, return_counts=True)
    whole = np.setdiff1d(of, name[e[many % 2 == 1, 0]])
    order = np.argsort(of, kind="stable")
    begin = np.searchsorted(of[order], whole)
    stop = np.searchsorted(of[order], whole, "right")
    tris = verts[first][f[order]]
    return [tris[i:j] for i, j in zip(begin, stop)]


def overlapping(a, b):
    """Every pair of triangles (numbers in a, numbers in b) whose boxes overlap, some at a time."""
    alo, ahi, blo, bhi = a.min(1), a.max(1), b.min(1), b.max(1)
    pairs = [(np.searchsorted(np.sort(blo[:, k]), ahi[:, k], "right") - np.searchsorted(np.sort(bhi[:, k]), alo[:, k])).sum() for k in range(3)]
    k = int(np.argmin(pairs))  # along this way the fewest overlap
    for swap, (lo, hi, other) in enumerate(((alo[:, k], ahi[:, k], blo[:, k]), (blo[:, k], bhi[:, k], alo[:, k]))):
        order = np.argsort(other, kind="stable")  # the other one begins within this one
        begin = np.searchsorted(other[order], lo, "right" if swap else "left")
        count = np.maximum(np.searchsorted(other[order], hi, "right") - begin, 0)
        total, i = np.cumsum(count), 0
        while i < len(lo):
            j = max(int(np.searchsorted(total, (total[i - 1] if i else 0) + AT_ONCE, "right")), i + 1)
            n = count[i:j]
            one = np.repeat(np.arange(i, j), n)
            two = order[np.repeat(begin[i:j], n) + np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)]
            p, q = (two, one) if swap else (one, two)
            for m in range(3):
                near = (alo[p, m] < bhi[q, m]) & (blo[q, m] < ahi[p, m])
                p, q = p[near], q[near]
            yield p, q
            i = j


def meets(verts, faces):
    """Where separate bodies of one part run into each other, as a couch's arm does into its seat: lines [n, 2, 3] that are no edge of
    either. Faces that lie on each other or cross at a gentle angle have none."""
    own, out = bodies(np.asarray(verts, float).reshape(-1, 3), np.asarray(faces, int).reshape(-1, 3)), []
    boxes = [(t.min((0, 1)), t.max((0, 1))) for t in own]
    for i, (lo, hi) in enumerate(boxes):
        for j in range(i + 1, len(own)):
            low, high = np.maximum(lo, boxes[j][0]), np.minimum(hi, boxes[j][1])
            if (high - low <= 0.01).any():
                continue
            a, b = (t[(t.min(1) <= high).all(1) & (t.max(1) >= low).all(1)] for t in (own[i], own[j]))
            if len(a) and len(b):
                out += [crossing(a[p], b[q]) for p, q in overlapping(a, b)]
    return np.concatenate(out) if out else np.zeros((0, 2, 3))


def crossing(a, b):
    """The line in which each two triangles cross, where they do."""
    na, nb = (np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) for t in (a, b))
    na, nb = (n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None] for n in (na, nb))
    da, db = ((a - b[:, :1]) * nb[:, None]).sum(2), ((b - a[:, :1]) * na[:, None]).sum(2)
    fine = (abs((na * nb).sum(1)) < equipment.GENTLE) & (da.min(1) < -1e-3) & (da.max(1) > 1e-3) & (db.min(1) < -1e-3) & (db.max(1) > 1e-3)
    a, b, da, db, way = a[fine], b[fine], da[fine], db[fine], np.cross(na, nb)[fine]
    way /= np.linalg.norm(way, axis=1)[:, None]
    row, spans = np.arange(len(a)), []
    for t, d in ((a, da), (b, db)):  # the stretch of the common line inside each triangle
        up = d > 0
        lone = np.where(up.sum(1) == 1, up.argmax(1), (~up).argmax(1))
        ends = []
        for step in (1, 2):
            far = (lone + step) % 3
            s = d[row, lone] / (d[row, lone] - d[row, far])
            ends.append(t[row, lone] + s[:, None] * (t[row, far] - t[row, lone]))
        at = np.stack([(e * way).sum(1) for e in ends], 1)
        spans.append((ends[0], at))
    base, first = spans[0]
    lo, hi = np.maximum(first.min(1), spans[1][1].min(1)), np.minimum(first.max(1), spans[1][1].max(1))
    long = hi - lo > 0.01
    base, way, lo, hi, zero = base[long], way[long], lo[long], hi[long], first[long, 0]
    return np.stack([base + (lo - zero)[:, None] * way, base + (hi - zero)[:, None] * way], 1)


def beyond(ends):
    """The part of each line that is beyond the plane."""
    a, b = ends[:, 0], ends[:, 1]
    ends, a, b = (x[np.minimum(a[:, 2], b[:, 2]) < -0.02] for x in (ends, a, b))
    out = ends.copy()
    for k, (p, q) in enumerate(((a, b), (b, a))):
        over = p[:, 2] > 0
        t = p[over, 2] / (p[over, 2] - q[over, 2])
        out[over, k] = p[over] + t[:, None] * (q[over] - p[over])
    return out


def cut(tris):
    """Where the plane cuts a part: loose lines on paper [n, 2, 2] that go round what is cut."""
    z = tris[..., 2] + 0.01  # a hair beyond the plane, so that no corner lies on it
    up = z > 0
    some = up.any(1) & ~up.all(1)
    tris, z, up = tris[some], z[some], up[some]
    alone = np.where(up.sum(1) == 1, up.argmax(1), (~up).argmax(1))
    i = np.arange(len(tris))
    ends = []
    for step in (1, 2):
        other = (alone + step) % 3
        t = z[i, alone] / (z[i, alone] - z[i, other])
        ends.append(tris[i, alone, :2] + t[:, None] * (tris[i, other, :2] - tris[i, alone, :2]))
    return np.stack(ends, 1) if len(tris) else np.zeros((0, 2, 2))


def goes_round(ring):
    """Do these loose lines close, with no end left over?"""
    return bool((np.unique(np.round(ring.reshape(-1, 2), 4), axis=0, return_counts=True)[1] % 2 == 0).all())


def chop(ends):
    n = np.maximum(np.ceil(np.linalg.norm(ends[:, 1, :2] - ends[:, 0, :2], axis=1) / PIECE).astype(int), 1)
    of = np.repeat(np.arange(len(ends)), n)
    k = np.arange(len(of)) - np.repeat(np.cumsum(n) - n, n)
    a, d = ends[of, 0], (ends[of, 1] - ends[of, 0]) / n[of, None]
    return np.stack([a + k[:, None] * d, a + (k[:, None] + 1) * d], 1)


def nearest(small, covers):
    """Leave out lines and faces that lie wholly behind large faces: most of a building, seen from outside."""
    low = np.minimum(small[..., :2].min((0, 1)), covers[..., :2].min((0, 1)))
    high = np.maximum(small[..., :2].max((0, 1)), covers[..., :2].max((0, 1)))
    px = max((high - low).max() / 3000, 0.05)
    wide, tall = (np.ceil((high - low) / px).astype(int) + 1)
    front = np.full((tall, wide), -np.inf)
    a, b, c = (covers[:, k] for k in range(3))
    large = (np.ptp(covers[..., :2], axis=1) > 2 * px).all(1) & (covers[..., 2].max(1) <= 0)
    for A, B, C in zip(a[large], b[large], c[large]):
        x0, y0 = np.floor((np.minimum(np.minimum(A, B), C)[:2] - low) / px).astype(int)
        x1, y1 = np.ceil((np.maximum(np.maximum(A, B), C)[:2] - low) / px).astype(int)
        x, y = low[0] + np.arange(x0, x1 + 1) * px, (low[1] + np.arange(y0, y1 + 1) * px)[:, None]
        whole = (B[0] - A[0]) * (C[1] - A[1]) - (B[1] - A[1]) * (C[0] - A[0])
        s = ((x - A[0]) * (C[1] - A[1]) - (y - A[1]) * (C[0] - A[0])) / whole
        t = ((B[0] - A[0]) * (y - A[1]) - (B[1] - A[1]) * (x - A[0])) / whole
        z = np.where((s >= 0) & (t >= 0) & (s + t <= 1), A[2] + s * (B[2] - A[2]) + t * (C[2] - A[2]), -np.inf)
        z = np.minimum(np.minimum(z[:-1, :-1], z[1:, :-1]), np.minimum(z[:-1, 1:], z[1:, 1:]))
        spot = front[y0:y1, x0:x1]
        np.maximum(spot, z[:spot.shape[0], :spot.shape[1]], out=spot)
    levels = [front]
    while min(levels[-1].shape) > 1:
        f = levels[-1]
        f = np.pad(f, ((0, f.shape[0] % 2), (0, f.shape[1] % 2)), constant_values=-np.inf)
        levels.append(np.minimum(np.minimum(f[::2, ::2], f[1::2, ::2]), np.minimum(f[::2, 1::2], f[1::2, 1::2])))

    def hidden(things):
        lo = np.clip(((things[..., :2].min(1) - low) / px).astype(int), 0, (wide - 1, tall - 1))
        hi = np.clip(((things[..., :2].max(1) - low) / px).astype(int), 0, (wide - 1, tall - 1))
        level = np.ceil(np.log2(np.maximum((hi - lo).max(1), 1))).astype(int)
        out = np.zeros(len(things), bool)
        for k in np.unique(level[level < len(levels)]):
            some = np.flatnonzero(level == k)
            f, l_, h = levels[k], lo[some] >> k, hi[some] >> k
            least = np.minimum(np.minimum(f[l_[:, 1], l_[:, 0]], f[l_[:, 1], h[:, 0]]), np.minimum(f[h[:, 1], l_[:, 0]], f[h[:, 1], h[:, 0]]))
            out[some] = least > things[some][..., 2].max(1) + 2 * BEHIND
        return out
    return small[~hidden(small)], covers[~hidden(covers)]


def grid(low, high):
    """Which cells each box touches: (number of the box, cell)."""
    n = high - low + 1
    many = n[:, 0] * n[:, 1]
    of = np.repeat(np.arange(len(low)), many)
    k = np.arange(len(of)) - np.repeat(np.cumsum(many) - many, many)
    return of, np.stack([low[of, 0] + k % n[of, 0], low[of, 1] + k // n[of, 0]], 1)


def stretches(small, covers):
    """For pairs of a line and a face: the stretch (from, to: 0 to 1) of the line that the face covers; from > to when it covers none."""
    p, d = small[:, 0], small[:, 1] - small[:, 0]
    a, b, c = covers[:, 0], covers[:, 1], covers[:, 2]
    ab, ac = b - a, c - a
    whole = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
    turn = np.sign(whole)
    lo, hi = np.zeros(len(p)), np.ones(len(p))

    def only(at, slope):  # keep where at + t * slope >= 0
        with np.errstate(divide="ignore", invalid="ignore"):
            t = -at / slope
        np.maximum(lo, np.where(slope > 0, t, 0), out=lo)
        np.minimum(hi, np.where(slope < 0, t, 1), out=hi)
        hi[(slope == 0) & (at < 0)] = -1
    for start, way in ((a, ab), (b, c - b), (c, a - c)):
        k = turn / np.maximum(np.hypot(way[:, 0], way[:, 1]), 1e-12)
        only((way[:, 0] * (p[:, 1] - start[:, 1]) - way[:, 1] * (p[:, 0] - start[:, 0])) * k + SLACK, (way[:, 0] * d[:, 1] - way[:, 1] * d[:, 0]) * k)
    with np.errstate(divide="ignore", invalid="ignore"):  # a face seen edge-on covers nothing
        gx = (ab[:, 2] * ac[:, 1] - ac[:, 2] * ab[:, 1]) / whole
        gy = (ac[:, 2] * ab[:, 0] - ab[:, 2] * ac[:, 0]) / whole
    beside = 2 * SLACK * np.hypot(gx, gy)  # how much nearer a face seen nearly edge on gets within the slack
    z, slope = a[:, 2] + gx * (p[:, 0] - a[:, 0]) + gy * (p[:, 1] - a[:, 1]), gx * d[:, 0] + gy * d[:, 1]
    only(z - p[:, 2] - BEHIND - np.where(np.isfinite(beside), beside, 0), slope - d[:, 2])  # the face is nearer than the line
    only(0.5 - z, -slope)  # and beyond the plane
    return lo, hi


def uncovered(small, covers):
    """What is left of the lines when every face has covered what is behind it."""
    low, high = small.min(1), small.max(1)
    clow, chigh = covers.min(1), covers.max(1)
    whose, start, stop = [], [], []

    tests = [(x, y) for k in (0, 1) for x, y in ((clow[:, k], high[:, k] + SLACK), (-chigh[:, k], SLACK - low[:, k]))] + [(-chigh[:, 2], -low[:, 2] - BEHIND)]

    def compare(line, face):
        for one, other in tests:  # one after the other: most pairs fail the first
            close = one[face] <= other[line]
            line, face = line[close], face[close]
        lo, hi = stretches(small[line], covers[face])
        some = hi > lo
        whose.append(line[some]), start.append(lo[some]), stop.append(hi[some])
    first = low[:, :2].min(0)
    left, cell = np.arange(len(covers)), CELL
    while len(left):  # large faces wait for a round with larger cells
        cells = lambda v: np.floor((v[:, :2] - first) / cell).astype(int)  # noqa: B023,E731
        l0, l1, c0, c1 = cells(low), cells(high), cells(clow[left] - SLACK), cells(chigh[left] + SLACK)
        last = l1.max(0)
        near = ((c1 >= 0) & (c0 <= last)).all(1)
        left, c0, c1 = left[near], np.clip(c0[near], 0, last), np.clip(c1[near], 0, last)
        wide = (c1 - c0 + 1).prod(1) > MANY
        own, c0, c1, left = left[~wide], c0[~wide], c1[~wide], left[wide]
        cell *= 4
        if not len(own):
            continue
        face, fcell = grid(c0, c1)
        face, fkey = own[face], fcell[:, 1] * (last[0] + 1) + fcell[:, 0]
        deep = low[:, 2].min() - 1  # in every cell the faces nearest to the viewer come first: those behind a line needn't be looked at
        span = 1 - deep
        behind = lambda key, z: key * 2.0 * span - np.clip(z, deep, 1)  # noqa: B023,E731
        fkey = behind(fkey, chigh[face, 2])
        order = np.argsort(fkey, kind="stable")
        face, fkey = face[order], fkey[order]
        line, lcell = grid(l0, l1)
        lkey = lcell[:, 1] * (last[0] + 1) + lcell[:, 0]
        begin, end = np.searchsorted(fkey, behind(lkey, np.full(len(lkey), 1.0)), "left"), np.searchsorted(fkey, behind(lkey, low[line, 2]), "right")
        count = end - begin
        total = np.cumsum(count)
        i = 0
        while i < len(line):
            j = max(int(np.searchsorted(total, (total[i - 1] if i else 0) + AT_ONCE, "right")), i + 1)
            n = count[i:j]
            k = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
            compare(np.repeat(line[i:j], n), face[np.repeat(begin[i:j], n) + k])
            i = j
    whose, start, stop = np.concatenate(whose or [np.zeros(0, int)]), np.concatenate(start or [np.zeros(0)]), np.concatenate(stop or [np.zeros(0)])
    return between(small, whose, start, stop)


def between(small, whose, start, stop):
    """The lines without the given stretches."""
    n = len(small)
    whose = np.concatenate([whose, np.arange(n), np.arange(n)])  # one of no length at both ends of every line
    start = np.concatenate([start, np.zeros(n), np.ones(n)])
    stop = np.concatenate([stop, np.zeros(n), np.ones(n)])
    order = np.lexsort((start, whose))
    whose, start, stop = whose[order], start[order], stop[order]
    so_far = np.maximum.accumulate(whose * 4.0 + stop) - whose * 4.0
    same = whose[1:] == whose[:-1]
    size = np.linalg.norm(small[:, 1, :2] - small[:, 0, :2], axis=1)
    gap = same & ((start[1:] - so_far[:-1]) * size[whose[1:]] > SHORT)
    of, a, b = whose[1:][gap], so_far[:-1][gap], start[1:][gap]
    d = small[of, 1] - small[of, 0]
    return np.stack([small[of, 0] + a[:, None] * d, small[of, 0] + b[:, None] * d], 1)


def outside(small, ring):
    """The lines without what lies in a region, given as the loose lines around it: it is cut there, and drawn as cut."""
    if not len(ring) or not len(small):
        return small
    low, high = ring.min((0, 1)), ring.max((0, 1))
    near = (small[..., :2].min(1) < high).all(1) & (small[..., :2].max(1) > low).all(1)
    some, ra, rd = small[near], ring[:, 0], ring[:, 1] - ring[:, 0]
    if not len(some):
        return small
    out = [small[~near]]
    for i in range(0, len(some), max(AT_ONCE // len(ring), 1)):
        s = some[i:i + max(AT_ONCE // len(ring), 1)]
        a, d = s[:, 0, :2], s[:, 1, :2] - s[:, 0, :2]
        det = d[:, None, 0] * rd[None, :, 1] - d[:, None, 1] * rd[None, :, 0]
        gx, gy = ra[None, :, 0] - a[:, None, 0], ra[None, :, 1] - a[:, None, 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (gx * rd[None, :, 1] - gy * rd[None, :, 0]) / det
            k = (gx * d[:, None, 1] - gy * d[:, None, 0]) / det
        line, at = np.nonzero((abs(det) > 1e-12) & (t > 0) & (t < 1) & (k >= 0) & (k <= 1))
        line = np.concatenate([line, np.arange(len(s)), np.arange(len(s))])
        t = np.concatenate([t[line[:len(at)], at], np.zeros(len(s)), np.ones(len(s))])
        order = np.lexsort((t, line))
        line, t = line[order], t[order]
        go = (line[1:] == line[:-1]) & ((t[1:] - t[:-1]) * np.hypot(*d.T)[line[1:]] > SHORT)
        of, t0, t1 = line[1:][go], t[:-1][go], t[1:][go]
        mid = a[of] + ((t0 + t1) / 2)[:, None] * d[of]
        inside = np.zeros(len(mid), bool)
        for m in range(0, len(mid), max(AT_ONCE // len(ring), 1)):
            q = mid[m:m + max(AT_ONCE // len(ring), 1), None]
            y0, y1 = ra[None, :, 1], ra[None, :, 1] + rd[None, :, 1]
            over = (y0 > q[..., 1]) != (y1 > q[..., 1])
            with np.errstate(divide="ignore", invalid="ignore"):
                x = ra[None, :, 0] + (q[..., 1] - y0) / rd[None, :, 1] * rd[None, :, 0]
            inside[m:m + len(q)] = (over & (x > q[..., 0])).sum(1) % 2 == 1
        whole = s[of, 1] - s[of, 0]
        kept = np.stack([s[of, 0] + t0[:, None] * whole, s[of, 0] + t1[:, None] * whole], 1)
        out.append(kept[~inside])
    return np.concatenate(out)


def joined(flat):
    """Lines that lie on one another or run on in the same direction become one."""
    if not len(flat):
        return flat.reshape(-1, 2, 2)
    d = flat[:, 1] - flat[:, 0]
    d = np.where(((d[:, 0] < -1e-9) | ((abs(d[:, 0]) <= 1e-9) & (d[:, 1] < 0)))[:, None], -d, d)
    way = d / np.linalg.norm(d, axis=1)[:, None]
    middle = flat.mean((0, 1))
    angle = np.round(np.arctan2(way[:, 1], way[:, 0]) * 2000).astype(int)
    exact = np.stack([np.cos(angle / 2000), np.sin(angle / 2000)], 1)
    way = np.where((abs(way - exact) < 1e-7).all(1)[:, None], exact, way)
    off = np.round(((flat.mean(1) - middle) * np.stack([-way[:, 1], way[:, 0]], 1)).sum(1) * 200).astype(int)
    along = ((flat - middle) * way[:, None]).sum(2)
    lo, hi = along.min(1), along.max(1)
    order = np.lexsort((lo, off, angle))
    flat, angle, off, lo, hi, way = flat[order], angle[order], off[order], lo[order], hi[order], way[order]
    new = np.r_[True, (angle[1:] != angle[:-1]) | (off[1:] != off[:-1])]
    group = np.cumsum(new) - 1
    span = (hi.max() - lo.min()) + 10
    so_far = np.maximum.accumulate(group * span + hi) - group * span
    begin = np.flatnonzero(new | np.r_[True, lo[1:] > so_far[:-1] + 2 * SHORT])
    stop = np.r_[begin[1:], len(lo)] - 1
    base = flat.mean(1)[begin]
    at = ((base - middle) * way[begin]).sum(1)
    return np.stack([base + (lo[begin] - at)[:, None] * way[begin], base + (so_far[stop] - at)[:, None] * way[begin]], 1)
