"""How tanks, pumps, pipework and furniture are drawn on plans, elevations and sections.

The drawing engine fills whatever a view cuts. That suits walls; a tank comes out black. Here cut equipment becomes an outline, drawn over
what lies behind it. Also which edges of a mesh are worth a line, and which only part the flat strips of a round face: seen.py draws by it."""
import math

import numpy as np

KINDS = ("IfcDistributionElement", "IfcFurnishingElement", "IfcTransportElement", "IfcBuildingElementProxy")
CSS = """
.blender-mcp-equipment path { fill: #fff; fill-rule: evenodd; stroke: #000; stroke-width: 0.25; }
"""
GENTLE = math.cos(math.radians(30))  # strips of a round face meet at less than this
FLAT = math.cos(math.radians(0.5))


def is_equipment(el):
    return any(el.is_a(kind) for kind in KINDS)


def outline(ifc, group):
    """Mark the cut equipment of one view and put it on top of what the view shows behind it. Returns how many parts."""
    cut = [g for g in group.childNodes if g.nodeType == 1 and g.getAttribute("ifc:guid") and is_equipment(ifc.by_guid(g.getAttribute("ifc:guid")))]
    for g in cut:
        g.setAttribute("class", g.getAttribute("class") + " blender-mcp-equipment")
        group.appendChild(g)
    return len(cut)


def edges(verts, faces, faint=False):
    """A solid's edges, without those inside a flat face: (ends [n, 2, 3], the normals on both sides [n, 2, 3], whether it only parts two
    strips of a round face [n]; with faint also the ends and normals of folds too shallow for a line, which are an outline where the face turns away). A fold between just two faces is a real corner however shallow; a round face bends on at the next strip."""
    v, f = np.asarray(verts, float).reshape(-1, 3), np.asarray(faces, int).reshape(-1, 3)
    none = np.zeros((0, 2, 3)), np.zeros((0, 2, 3)), np.zeros(0, bool), *([np.zeros((0, 2, 3))] * 2 if faint else [])
    if not len(f):
        return none
    _, first, to = np.unique(np.round(v, 2), axis=0, return_index=True, return_inverse=True)
    v, f = v[first], to.ravel()[f]
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    size = np.linalg.norm(n, axis=1)
    f, n = f[size > 1e-6], n[size > 1e-6] / size[size > 1e-6][:, None]
    if not len(f):
        return none
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    of = np.tile(np.arange(len(f)), 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, of = e[order], of[order]
    start = np.flatnonzero(np.r_[True, (e[1:] != e[:-1]).any(1)])
    pair = np.diff(np.r_[start, len(e)]) == 2
    a = of[start]
    b = np.where(pair, of[np.minimum(start + 1, len(e) - 1)], a)
    bend = np.where(pair, (n[a] * n[b]).sum(1), -1.0)
    face = np.arange(len(f))  # the flat face each triangle is part of: the smallest number spreads over it
    while True:
        low, new = np.minimum(face[a], face[b])[bend > FLAT], face.copy()
        np.minimum.at(new, a[bend > FLAT], low)
        np.minimum.at(new, b[bend > FLAT], low)
        new = new[new]
        if (new == face).all():
            break
        face = new
    gentle = (bend <= FLAT) & (bend > GENTLE)
    pairs = np.stack([face[a[gentle]], face[b[gentle]]], 1)
    others = np.bincount(np.unique(np.concatenate([pairs, pairs[:, ::-1]]), axis=0)[:, 0], minlength=len(f)) if len(pairs) else np.zeros(len(f), int)
    soft = gentle & ((others[face[a]] > 1) | (others[face[b]] > 1))
    ends, normals, line = v[e[start]], np.stack([n[a], n[b]], 1), bend <= FLAT
    return ends[line], normals[line], soft[line], *((ends[~line], normals[~line]) if faint else ())


def pieces(path):
    """A path's straight pieces: [((x, y), (x, y))]."""
    out = []
    for part in path.split("M")[1:]:
        closed = part.rstrip()[-1:] in ("Z", "z")
        at = [tuple(map(float, p.split(","))) for p in part.replace("L", " ").replace("Z", " ").replace("z", " ").split()]
        out += list(zip(at, at[1:] + (at[:1] if closed else [])))
    return out
