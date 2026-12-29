"""Pipe runs as plain numbers in mm: sizes, the nozzles on a piece of equipment, the route between two ends, and the pieces
(pipes, bends, flanges, tees) it is made of. No Blender and no IFC: elements.py turns the pieces into IFC, and check_job uses
the same sizes. The verifier measures the result with pipecheck.py, which has its own tables and shares nothing with this.

Sizes: pipe outside diameters and usual walls of EN 10220 (as on EN 1092-1 weld necks); long radius bends and tees of ASME B16.9;
reducers of ASME B16.9; weld neck flanges of EN 1092-1 PN16 (type 11) and ASME B16.5 class 150; lengths of flanged valves of EN 558
(PN16: series 14 gate, 1 globe and check, 27 ball) and ASME B16.10 (class 150).
"""
import itertools
import math
import re

import numpy as np

SIZES = {  # DN: (outside diameter, wall, bend radius, tee centre to end)
    15: (21.3, 2.0, 38, 25), 20: (26.9, 2.3, 38, 29), 25: (33.7, 2.6, 38, 38), 32: (42.4, 2.6, 48, 48), 40: (48.3, 2.6, 57, 57),
    50: (60.3, 2.9, 76, 64), 65: (76.1, 2.9, 95, 76), 80: (88.9, 3.2, 114, 86), 100: (114.3, 3.6, 152, 105),
    125: (139.7, 4.0, 190, 124), 150: (168.3, 4.5, 229, 143), 200: (219.1, 6.3, 305, 178), 250: (273.0, 6.3, 381, 216),
    300: (323.9, 7.1, 457, 254)}
REDUCING = {  # reducing tees, (run, branch): run's centre line to the branch's end
    (20, 15): 29, (25, 15): 38, (25, 20): 38, (32, 15): 48, (32, 20): 48, (32, 25): 48, (40, 15): 57, (40, 20): 57, (40, 25): 57,
    (40, 32): 57, (50, 20): 44, (50, 25): 51, (50, 32): 57, (50, 40): 60, (65, 25): 57, (65, 32): 64, (65, 40): 67, (65, 50): 70,
    (80, 32): 70, (80, 40): 73, (80, 50): 76, (80, 65): 83, (100, 40): 86, (100, 50): 89, (100, 65): 95, (100, 80): 98,
    (125, 50): 105, (125, 65): 108, (125, 80): 111, (125, 100): 117, (150, 65): 121, (150, 80): 124, (150, 100): 130, (150, 125): 137,
    (200, 100): 156, (200, 125): 162, (200, 150): 168, (250, 100): 184, (250, 125): 191, (250, 150): 194, (250, 200): 203,
    (300, 125): 216, (300, 150): 219, (300, 200): 229, (300, 250): 241}
REDUCERS = {  # DN of the larger end: (length, DN of the smallest other end)
    20: (38, 15), 25: (51, 15), 32: (51, 15), 40: (64, 15), 50: (76, 20), 65: (89, 25), 80: (89, 32), 100: (102, 40), 125: (127, 50),
    150: (140, 65), 200: (152, 100), 250: (178, 100), 300: (203, 125)}
FLANGES = {  # DN: (outside diameter, thickness, bolt circle, bolts, bolt hole, length with its neck, neck diameter)
    "PN16": {15: (95, 16, 65, 4, 14, 38, 32), 20: (105, 18, 75, 4, 14, 40, 40), 25: (115, 18, 85, 4, 14, 40, 46),
             32: (140, 18, 100, 4, 18, 42, 56), 40: (150, 18, 110, 4, 18, 45, 64), 50: (165, 18, 125, 4, 18, 45, 74),
             65: (185, 18, 145, 8, 18, 45, 92), 80: (200, 20, 160, 8, 18, 50, 105), 100: (220, 20, 180, 8, 18, 52, 131),
             125: (250, 22, 210, 8, 18, 55, 156), 150: (285, 22, 240, 8, 22, 55, 184), 200: (340, 24, 295, 12, 22, 62, 235),
             250: (405, 26, 355, 12, 26, 70, 292), 300: (460, 28, 410, 12, 26, 78, 344)},
    "CLASS150": {15: (90, 9.6, 60.3, 4, 15.9, 46, 30), 20: (100, 11.2, 69.9, 4, 15.9, 51, 38), 25: (110, 12.7, 79.4, 4, 15.9, 54, 49),
                 32: (115, 14.3, 88.9, 4, 15.9, 56, 59), 40: (125, 15.9, 98.4, 4, 15.9, 60, 65), 50: (150, 17.5, 120.7, 4, 19.1, 62, 78),
                 65: (180, 20.7, 139.7, 4, 19.1, 68, 90), 80: (190, 22.3, 152.4, 4, 19.1, 68, 108), 100: (230, 22.3, 190.5, 8, 19.1, 75, 135),
                 125: (255, 22.3, 215.9, 8, 22.2, 87, 164), 150: (280, 23.9, 241.3, 8, 22.2, 87, 192), 200: (345, 27, 298.5, 8, 22.2, 100, 246),
                 250: (405, 28.6, 362, 12, 25.4, 100, 305), 300: (485, 30.2, 431.8, 12, 25.4, 113, 365)},
    "PN10": {15: (95, 16, 65, 4, 14, 38, 32), 20: (105, 18, 75, 4, 14, 40, 40), 25: (115, 18, 85, 4, 14, 40, 46), 32: (140, 18, 100, 4, 18, 42, 56),
             40: (150, 18, 110, 4, 18, 45, 64), 50: (165, 18, 125, 4, 18, 45, 74), 65: (185, 18, 145, 8, 18, 45, 92),
             80: (200, 20, 160, 8, 18, 50, 105), 100: (220, 20, 180, 8, 18, 52, 131), 125: (250, 22, 210, 8, 18, 55, 156),
             150: (285, 22, 240, 8, 22, 55, 184), 200: (340, 24, 295, 8, 22, 62, 234), 250: (395, 26, 350, 12, 22, 68, 292),
             300: (445, 26, 400, 12, 22, 68, 342)},
    "PN40": {15: (95, 16, 65, 4, 14, 38, 32), 20: (105, 18, 75, 4, 14, 40, 40), 25: (115, 18, 85, 4, 14, 40, 46), 32: (140, 18, 100, 4, 18, 42, 56),
             40: (150, 18, 110, 4, 18, 45, 64), 50: (165, 20, 125, 4, 18, 48, 75), 65: (185, 22, 145, 8, 18, 52, 90),
             80: (200, 24, 160, 8, 18, 58, 105), 100: (235, 24, 190, 8, 22, 65, 134), 125: (270, 26, 220, 8, 26, 68, 162),
             150: (300, 28, 250, 8, 26, 75, 192), 200: (375, 34, 320, 12, 30, 88, 244), 250: (450, 38, 385, 12, 33, 105, 306),
             300: (515, 42, 450, 16, 33, 115, 362)},
    "CLASS300": {15: (95.3, 12.7, 66.5, 4, 15.9, 50.8, 38.1), 20: (117.5, 14.2, 82.6, 4, 19.1, 55.6, 47.8), 25: (124, 15.7, 88.9, 4, 19.1, 60.5, 53.8),
                 32: (133.4, 17.5, 98.6, 4, 19.1, 63.5, 63.5), 40: (155.4, 19, 114.3, 4, 22.2, 66.8, 69.8),
                 50: (165.1, 20.6, 127, 8, 19.1, 68.3, 84.1), 65: (190.5, 23.9, 149.4, 8, 22.2, 74.7, 100.1),
                 80: (210, 26.9, 168.1, 8, 22.2, 77.7, 117.3), 100: (254, 30.2, 200.2, 8, 22.2, 84.3, 146),
                 125: (279.4, 33.3, 235, 8, 22.2, 97, 177.8), 150: (317.5, 35.1, 269.7, 12, 22.2, 97, 206.2),
                 200: (381, 39.6, 330.2, 12, 25.4, 109.7, 260.3), 250: (444.5, 46, 387.4, 16, 28.6, 115.8, 320.5),
                 300: (520.7, 49.3, 450.9, 16, 31.8, 128.5, 374.6)}}
BOLTS = {  # one per hole, for two such flanges and a gasket of 3 mm: hexagon bolts (PN) and stud bolts with two nuts (classes, inches); makers' tables differ a little
    "PN16": "M12 50, M12 55, M12 55, M16 60, M16 60, M16 60, M16 60, M16 65, M16 65, M16 65, M20 70, M20 75, M24 85, M24 90",
    "PN10": "M12 50, M12 55, M12 55, M16 60, M16 60, M16 60, M16 60, M16 65, M16 65, M16 65, M20 70, M20 75, M20 80, M20 80",
    "PN40": "M12 50, M12 55, M12 55, M16 60, M16 60, M16 65, M16 65, M16 70, M20 75, M24 85, M24 90, M27 105, M30 115, M30 125",
    "CLASS150": "1/2 55, 1/2 65, 1/2 65, 1/2 70, 1/2 70, 5/8 85, 5/8 90, 5/8 90, 5/8 90, 3/4 95, 3/4 100, 3/4 110, 7/8 115, 7/8 120",
    "CLASS300": "1/2 65, 5/8 75, 5/8 75, 5/8 85, 3/4 90, 5/8 90, 3/4 100, 3/4 110, 3/4 115, 3/4 120, 3/4 120, 7/8 140, 1 160, 1.1/8 170"}
BOLTS = {s: dict(zip(SIZES, (b.split() for b in row.split(", ")))) for s, row in BOLTS.items()}
_GLOBE = {15: 130, 20: 150, 25: 160, 32: 180, 40: 200, 50: 230, 65: 290, 80: 310, 100: 350, 125: 400, 150: 480, 200: 600, 250: 730, 300: 850}
_INCH = {15: 108, 20: 117, 25: 127, 32: 140, 40: 165, 50: 178, 65: 190, 80: 203, 100: 229, 125: 254, 150: 267, 200: 292, 250: 330, 300: 356}
_LIFT = {15: 108, 20: 117, 25: 127, 32: 140, 40: 165, 50: 203, 65: 216, 80: 241, 100: 292, 125: 356, 150: 406, 200: 495, 250: 622, 300: 698}
_INCH3 = {15: 140, 20: 152, 25: 165, 32: 178, 40: 190, 50: 216, 65: 241, 80: 282, 100: 305, 125: 381, 150: 403, 200: 419, 250: 457, 300: 502}
_LIFT3 = {15: 152, 20: 178, 25: 203, 32: 216, 40: 229, 50: 267, 65: 292, 80: 318, 100: 356, 125: 400, 150: 444, 200: 559, 250: 622, 300: 711}
VALVES = {  # standard: kind: DN: length over both flange faces
    "PN16": {"gate": {15: 115, 20: 120, 25: 125, 32: 130, 40: 140, 50: 150, 65: 170, 80: 180, 100: 190, 125: 200, 150: 210, 200: 230, 250: 250, 300: 270},
             "globe": _GLOBE, "check": _GLOBE,
             "ball": {15: 115, 20: 120, 25: 125, 32: 130, 40: 140, 50: 150, 65: 170, 80: 180, 100: 190, 125: 325, 150: 350, 200: 400, 250: 450, 300: 500}},
    "CLASS150": {"gate": _INCH, "globe": _LIFT, "check": {**_LIFT, 125: 330, 150: 356}, "ball": {d: v for d, v in _INCH.items() if d != 125}},
    "PN40": {"gate": {}, "globe": {}, "check": {}, "ball": {}},  # not read in any published table: the job gives length_mm
    "CLASS300": {"gate": _INCH3, "globe": _LIFT3, "check": {**_LIFT3, 25: 216, 32: 229, 40: 241, 200: 533}, "ball": {d: v for d, v in _INCH3.items() if d != 125}}}
_CONTROL = {25: 160, 40: 200, 50: 230, 65: 290, 80: 310, 100: 350, 150: 480, 200: 600}
VALVES["PN16"]["control"] = VALVES["PN40"]["control"] = _CONTROL  # globe control valves; a maker's published table, the same for PN16 to PN40
VALVES["CLASS150"]["control"] = {25: 184, 40: 222, 50: 254, 65: 276, 80: 298, 100: 353, 150: 451, 200: 543}
VALVES["CLASS300"]["control"] = {25: 197, 40: 235, 50: 267, 65: 292, 80: 317, 100: 368, 150: 473, 200: 568}
VALVES["PN10"] = VALVES["PN16"]
TALL = {"gate": 1.6, "globe": 1.5, "ball": 0.9, "check": 0.75, "control": 4.0}  # height above the pipe's middle by the flange's width: a rule of thumb, makers differ
ACTUATOR = 2.0  # how wide a control valve's actuator is by the flange's width: a rule of thumb too
FACINGS = {f"{s}{a}": np.eye(3)[i] * (1 if s == "+" else -1) for i, a in enumerate("xyz") for s in "+-"}
STUB = 100.0  # straight pipe left at an end before the first bend, unless the job says otherwise
SAME = 0.01  # mm


def spot(p):
    return "[" + ", ".join(f"{v:.1f}".rstrip("0").rstrip(".") if abs(v) > 0.05 else "0" for v in p) + "]"


def pipe_size(name, wall=None):
    """{"name", "dn", "od", "wall", "radius" (of a bend), "tee"} for a size by name (DN100)."""
    m = re.fullmatch(r"DN(\d+)", re.sub(r"[\s_-]", "", str(name)).upper())
    if not m or int(m[1]) not in SIZES:
        raise ValueError(f"unknown pipe size {name!r}: give one of {', '.join(f'DN{d}' for d in SIZES)}")
    dn = int(m[1])
    od, usual, radius, tee = SIZES[dn]
    wall = usual if wall is None else float(wall)
    if not 0 < wall < od / 2:
        raise ValueError(f"a wall of {wall:g} mm doesn't fit DN{dn}, {od:g} mm across")
    return {"name": f"DN{dn}", "dn": dn, "od": od, "wall": wall, "radius": radius, "tee": tee}


# --- nozzles: flat rings on a mesh

def _circle(p):
    """(centre, diameter) of points lying on a circle in 2D, or None."""
    if len(p) < 8:
        return None
    mid = p.mean(0)
    q = p - mid
    (a, b, c), *_ = np.linalg.lstsq(np.c_[2 * q, np.ones(len(q))], (q ** 2).sum(1), rcond=None)
    r = math.sqrt(max(c + a * a + b * b, 0))
    off = np.abs(np.hypot(*(q - (a, b)).T) - r).max()
    return (mid + (a, b), 2 * r) if r > 1 and off < 0.05 + 0.002 * r else None


def rings(verts, faces):
    """Every flat ring on a mesh: a round face with a round bore in its middle, as at the end of a pipe or on a flange.
    [{"at", "facing", "od", "bore", "bolts": (circle, count, hole) or None, "hole": the way to one of them}], in the mesh's own axes."""
    verts, faces = np.asarray(verts, float), np.asarray(faces, int)
    _, first, same = np.unique(np.round(verts, 3), axis=0, return_index=True, return_inverse=True)
    v, f = verts[first], same.ravel()[faces]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    if not len(f):
        return []
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a)
    size = np.linalg.norm(n, axis=1)
    f, a, n = f[size > 1e-9], a[size > 1e-9], n[size > 1e-9] / size[size > 1e-9, None]
    if np.einsum("ij,ij->", a, np.cross(v[f[:, 1]], v[f[:, 2]])) < 0:  # wound inside out
        n = -n
    around = {}  # corner -> the triangles that use it
    for t, corners in enumerate(f):
        for i in corners:
            around.setdefault(int(i), []).append(t)

    def falls_back(loop, way):
        """Does the surface turn back behind the face at this edge, as at the rim or the bore of a pipe's end?"""
        depth = v[loop[0]] @ way
        step = [float(v[k] @ way) - depth for i in loop for t in around[i] for k in f[t]]
        return min(step) < -SAME and max(step) < SAME

    planes = {}
    for i, key in enumerate(map(tuple, np.c_[np.round(n, 3) + 0.0, np.round(np.einsum("ij,ij->i", n, a), 1) + 0.0])):
        planes.setdefault(key, []).append(i)
    out = []
    for tris in planes.values():
        if len(tris) < 16:
            continue
        way = n[tris].mean(0)
        way /= np.linalg.norm(way)
        edges = {}
        for t in tris:
            for i, j in ((0, 1), (1, 2), (2, 0)):
                e = (f[t][i], f[t][j])
                if e[::-1] in edges:
                    del edges[e[::-1]]
                else:
                    edges[e] = True
        after = {}
        for i, j in edges:
            after.setdefault(i, []).append(j)
        u = np.cross(way, (0, 0, 1) if abs(way[2]) < 0.9 else (1, 0, 0))
        u /= np.linalg.norm(u)
        w, round_ones = np.cross(way, u), []
        while after:
            here = start = next(iter(after))
            loop = []
            while here in after:
                loop.append(here)
                then = after[here].pop()
                if not after[here]:
                    del after[here]
                here = then
            if here == start:
                fit = _circle(np.stack([v[loop] @ u, v[loop] @ w], 1))
                if fit:
                    round_ones.append((*fit, falls_back(loop, way)))
        depth = float(np.mean(v[f[tris]].reshape(-1, 3) @ way))
        round_ones.sort(key=lambda r: -r[1])
        used = set()
        for k, (mid, od, end) in enumerate(round_ones):
            if k in used:
                continue
            inside = [j for j in range(k + 1, len(round_ones)) if np.hypot(*(round_ones[j][0] - mid)) + round_ones[j][1] / 2 < od / 2]
            bore = next((j for j in inside if np.hypot(*(round_ones[j][0] - mid)) < 0.1 + 0.002 * od), None)
            if bore is None or not end:
                continue
            used |= {k, *inside}
            holes = [round_ones[j] for j in inside if j != bore and round_ones[j][1] < round_ones[bore][1]]
            far = [2 * float(np.hypot(*(h[0] - mid))) for h in holes]
            bolts = (float(np.mean(far)), len(holes), float(np.mean([h[1] for h in holes]))) if len(holes) > 2 and np.ptp(far) < 1 else None
            hole = (holes[0][0] - mid) / np.hypot(*(holes[0][0] - mid)) if bolts else None
            out.append({"at": mid[0] * u + mid[1] * w + depth * way, "facing": way, "od": float(od), "bore": float(round_ones[bore][1]),
                        "bolts": bolts, "hole": hole[0] * u + hole[1] * w if bolts else None,
                        "open": round_ones[bore][2]})
    for r in out:  # a raised face stands a few mm in front of the flange it belongs to
        back = next((q for q in out if q["bolts"] and not r["bolts"] and SAME < (r["at"] - q["at"]) @ r["facing"] < 10 and q["od"] > r["od"]
                     and q["facing"] @ r["facing"] > 0.9999 and np.linalg.norm(np.cross(q["at"] - r["at"], r["facing"])) < 0.5), None)
        if back:
            r.update(od=back["od"], bolts=back["bolts"], hole=back["hole"])
    return outermost([r for r in out if r.pop("open")])


def outermost(found):
    """The back of a flange faces the same way as the end of its neck, and a flange may be a part of its own in front of a stub:
    of rings close together on one axis, the furthest out is the end."""
    ends = []
    for r in found:
        gaps = [(q["at"] - r["at"]) @ r["facing"] for q in found if q is not r and q["facing"] @ r["facing"] > 0.9999
                and np.linalg.norm(np.cross(q["at"] - r["at"], r["facing"])) < 0.5]
        if not any(SAME < g < 1.5 * r["od"] for g in gaps):
            ends.append(r)
    return ends


def way_name(v):
    return next((k for k, d in FACINGS.items() if d @ v > 0.99999), spot(np.round(v, 3)))


def ring_text(r):
    bolts = "" if r["bolts"] is None else f", {r['bolts'][1]} bolt holes on a {r['bolts'][0]:.0f} mm circle"
    return f"{spot(r['at'])} facing {way_name(r['facing'])}, {r['od']:.1f} mm across with a {r['bore']:.1f} mm bore{bolts}"


WIDEST = 600.0  # mm: more than any flange up to DN300


def pick_ring(found, facing, near):
    """The one nozzle a job means: facing "+x" ... "-z" (or None) and near a point (or None), in the part's own axes."""
    fits = [r for r in found if facing is None or r["facing"] @ FACINGS[facing] > 0.999]
    if not fits:
        there = "; ".join(ring_text(r) for r in found[:12])
        raise ValueError(f"no nozzle (a flat round end with a bore){f' facing {facing}' if facing else ''}; "
                         + (f"it has: {there}" if found else "it has none at all: give the end as at_mm and facing without `on`"))
    fits.sort(key=lambda r: [round(float(c), 1) for c in r["at"]])
    if near is None:
        fits = [r for r in fits if r["od"] < WIDEST] or fits  # the foot of a skirt is a ring too
        if len(fits) > 1:
            raise ValueError(f"{len(fits)} nozzles{f' facing {facing}' if facing else ''}: say which with "
                             f"{'near_mm' if facing else 'facing or near_mm'}, in the part's own axes: " + "; ".join(ring_text(r) for r in fits[:12]))
        return fits[0]
    return min(fits, key=lambda r: float(np.linalg.norm(r["at"] - np.asarray(near, float))))


def standard_of(ring):
    """(DN, standard) of the flange a ring belongs to, or None."""
    if ring["bolts"]:
        circle, count, hole = ring["bolts"]
        for name, table in FLANGES.items():
            for dn, (od, _, pcd, bolts, _, _, _) in table.items():
                if abs(pcd - circle) <= 1.5 and count == bolts and abs(od - ring["od"]) <= 4:
                    return dn, name
    return None


def _plain_size(od):
    """The DN of a plain end this wide, or None."""
    return next((d for d, s in SIZES.items() if abs(s[0] - od) <= max(1.5, 0.015 * s[0])), None)


def _reducible(a, b):
    """Is there a standard reducer between these two DN?"""
    return a != b and min(a, b) >= REDUCERS[max(a, b)][1]


def reducer(size, ring, style, out):
    """The reducer between a pipe of `size` and a nozzle of another size that faces `out`: {"size" (the nozzle's), "length", "style",
    "shift"}. shift: from the nozzle's middle to the pipe's own line, for an eccentric one whose top or bottom is level."""
    known = standard_of(ring)
    dn = known[0] if known else None if ring["bolts"] else _plain_size(ring["od"])
    if dn is None:
        raise ValueError(f"the nozzle is {ring['od']:.1f} mm across, which is none of the sizes this tool knows, so no reducer fits it")
    if dn == size["dn"]:
        raise ValueError(f"the nozzle is already {size['name']}, like the pipe: leave out reducer")
    if not _reducible(dn, size["dn"]):
        big = max(dn, size["dn"])
        raise ValueError(f"there is no standard reducer from DN{big} to DN{min(dn, size['dn'])}: from DN{big} they go down to DN{REDUCERS[big][1]}")
    end, shift = pipe_size(f"DN{dn}"), np.zeros(3)
    if style != "concentric":
        out = np.asarray(out, float)
        if abs(out[2]) > 0.02:
            raise ValueError("an eccentric reducer keeps its top or bottom level, so it needs a level nozzle: use concentric here")
        up = np.array([0, 0, 1.0]) - out[2] * out
        shift = up / np.linalg.norm(up) * (end["od"] - size["od"]) / 2 * (1 if style == "eccentric_flat_top" else -1)
    return {"size": end, "length": float(REDUCERS[max(dn, size["dn"])][0]), "style": style, "shift": shift}


def bolt(standard, dn):
    """(diameter in mm, length in mm, what the list calls it) of the bolts between two flanges."""
    thread, long = BOLTS[standard][dn]
    if thread[0] == "M":
        return float(thread[1:]), float(long), f"Bolt {thread} x {long}"
    whole, _, part = thread.rpartition(".")
    a, _, b = part.partition("/")
    return (float(whole or 0) + float(a) / float(b or 1)) * 25.4, float(long), f"Stud bolt {thread} in x {long} with 2 nuts"


def joint(size, ring, flange, usual=None):
    """The flange standard that joins the pipe to this ring, or None for a welded end. flange: what the job asks for at this end; usual: what
    the whole line has."""
    mine = f"{size['name']} ({size['od']:g} mm)"
    if ring["bolts"] is None:
        if abs(ring["od"] - size["od"]) > max(1.5, 0.015 * size["od"]):
            dn = _plain_size(ring["od"])
            fits = "" if dn is None else f": use DN{dn}" + (", or give this end a reducer" if _reducible(dn, size["dn"]) else "")
            raise ValueError(f"the nozzle is {ring['od']:.1f} mm across, the pipe is {mine}{fits}")
        if flange:
            raise ValueError("the nozzle is a plain end, with no flange to bolt to: leave out flange (it is welded)")
        return None
    circle, count, hole = ring["bolts"]
    known, flange = standard_of(ring), flange or usual
    for name in [flange] if flange else FLANGES:
        od, _, pcd, bolts, _, _, _ = FLANGES[name][size["dn"]]
        if abs(pcd - circle) <= 1.5 and bolts == count and abs(od - ring["od"]) <= 4:
            return name
    raise ValueError(f"the nozzle's flange is {ring['od']:.0f} mm across with {count} bolts on a {circle:.1f} mm bolt circle"
                     + (f", which is DN{known[0]} {known[1]}" if known else f", which matches none this tool knows ({', '.join(FLANGES)})")
                     + f": it doesn't bolt to a {size['name']}{f' {flange}' if flange else ''} flange"
                     + ("; give this end a reducer" if known and _reducible(known[0], size["dn"]) else ""))


# --- the route

def _tidy(points):
    """The points without repeats and without stops in the middle of a straight."""
    pts = []
    for p in points:
        if pts and np.linalg.norm(p - pts[-1]) < SAME:
            continue
        if len(pts) > 1:
            a, b = pts[-1] - pts[-2], p - pts[-1]
            if a @ b / np.linalg.norm(a) / np.linalg.norm(b) > 1 - 1e-9:
                pts[-1] = p
                continue
        pts.append(p)
    return pts


def _trouble(pts, radius, hold):
    """Why this line of points can't be piped, or None."""
    ways = [(b - a) / np.linalg.norm(b - a) for a, b in zip(pts, pts[1:])]
    cut = [hold[0], *[0.0] * (len(pts) - 2), hold[1]]
    for i, (p, q) in enumerate(zip(ways, ways[1:]), 1):
        angle = math.acos(max(-1.0, min(1.0, float(p @ q))))
        if angle > math.radians(90.01):
            return f"it turns back by {math.degrees(angle):.0f} degrees at {spot(pts[i])}: a bend is at most 90"
        cut[i] = radius * math.tan(angle / 2)
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        long, need = float(np.linalg.norm(b - a)), cut[i] + cut[i + 1]
        if long < need - SAME:
            return (f"the leg from {spot(a)} to {spot(b)} is {long:.0f} mm, and its bends{' and flanges' if hold[0] + hold[1] else ''} "
                    f"need {need:.0f} mm")
    return None


def route(a, da, b, db, moves, radius, hold=(0.0, 0.0), out=(None, None)):
    """Corner points of a run from `a` (leaving along da) to `b` (whose open end faces db). moves: {"x": 700} goes along X to
    x = 700, {"at": [x, y, z]} straight to a point, {"y": 700, "diagonal": True} on ahead and sideways at once, at 45 degrees. What the moves leave out is filled in along the axes, with the fewest bends.
    hold: length of the flange at each end. out: how far to go straight out of each end (None: enough for the bend)."""
    a, da, b, db = (np.asarray(v, float) for v in (a, da, b, db))
    pts, moves = [a], [dict(m) for m in moves]
    if not moves and out == (None, None):
        gap = b - a
        if gap @ da > 0 and np.linalg.norm(np.cross(gap, da)) < SAME and da @ db < -1 + 1e-9:
            why = _trouble([a, b], radius, hold)
            if why:
                raise ValueError(why)
            return [a, b]
    stubs = [hold[k] + radius + STUB if out[k] is None else float(out[k]) for k in (0, 1)]

    for m, n in zip(moves, moves[1:]):
        if m.get("diagonal") and n.get("diagonal"):
            raise ValueError("it has two diagonal moves in a row: put a straight move between them")

    def go(p, m, ahead):
        if "at" in m:
            return np.asarray(m["at"], float)
        (axis, to), = ((k, v) for k, v in m.items() if k != "diagonal")
        q, i = p.copy(), "xyz".index(axis)
        q[i] = to
        if m.get("diagonal"):
            if abs(ahead[i]) > 1e-6:
                raise ValueError(f"its diagonal move to {axis}_mm {to:g} needs a pipe that goes another way, and this one already runs along {axis.upper()}")
            q += ahead * abs(to - p[i])
        return q

    first = go(a, moves[0], da) - a if moves else np.zeros(3)
    if out[0] is not None or not (first @ da > SAME and np.linalg.norm(np.cross(first, da)) < SAME):
        pts.append(a + da * stubs[0])
    ahead = da
    for m in moves:
        to = go(pts[-1], m, ahead)
        if not m.get("diagonal") and np.linalg.norm(to - pts[-1]) > SAME:
            ahead = (to - pts[-1]) / np.linalg.norm(to - pts[-1])
        pts.append(to)
    here = pts[-1]
    aims = [b + db * stubs[1]]
    if out[1] is None and (here - b) @ db > SAME:  # already far enough out: come in along the end's own axis from there
        aims.insert(0, b + db * ((here - b) @ db))
    best = None
    for n, aim in enumerate(aims):
        for m, order in enumerate(itertools.permutations(range(3))):
            fill, p = [], here
            for i in order:
                p = p.copy()
                p[i] = aim[i]
                fill.append(p)
            line = _tidy([*pts, *fill, b])
            why = _trouble(line, radius, hold)
            long = sum(float(np.linalg.norm(q - p)) for p, q in zip(line, line[1:]))
            rank = (why is not None, len(line), round(long, 3), n, m)
            if best is None or rank < best[0]:
                best = (rank, line, why)
    if best[2]:
        raise ValueError(best[2])
    return best[1]


# --- the pieces

def pieces(points, size, start_flange, end_flange, holes=(None, None), reducers=(None, None)):
    """The run as {"kind": "flange" | "reducer" | "pipe" | "bend", ...} from its start to its end; each begins where the last one stops.
    holes: the way from the middle of each end to a bolt hole of the flange it meets, to turn ours the same way.
    reducers: what reducer() gave for each end. The points are the pipe's own line; an eccentric one's nozzle is beside it."""
    pts = [np.asarray(p, float) for p in points]
    ways = [(b - a) / np.linalg.norm(b - a) for a, b in zip(pts, pts[1:])]
    out = []

    def flange(standard, at, facing, hole, size):
        bolted = hole is not None  # it meets a nozzle's flange
        if hole is None:  # holes astride the upright (or, facing up or down, the X axis), as usual
            level = np.eye(3)[2 if abs(facing[2]) < 0.9 else 0]
            level = level - (level @ facing) * facing
            level /= np.linalg.norm(level)
            half = math.pi / FLANGES[standard][size["dn"]][3]
            hole = level * math.cos(half) + np.cross(facing, level) * math.sin(half)
        return {"kind": "flange", "standard": standard, "at": at, "facing": facing, "hole": np.asarray(hole, float),
                "size": size, "length": FLANGES[standard][size["dn"]][5], "bolted": bolted}

    def ending(standard, at, facing, hole, red):
        """What is at one end, from the nozzle inwards, and where the pipe itself begins."""
        got, away = [], np.zeros(3)
        if standard:
            got.append(flange(standard, at - (red["shift"] if red else 0), facing, hole, red["size"] if red else size))
            away = -facing * got[0]["length"]
        if red:
            face, back = at - red["shift"] + away, at + away - facing * red["length"]
            got.append({"kind": "reducer", "style": red["style"], "start": face, "end": back, "way_in": -facing, "way_out": -facing,
                        "sizes": (red["size"], size), "length": red["length"]})
            away = back - at
        return got, at + away

    first, here = ending(start_flange, pts[0], -ways[0], holes[0], reducers[0])
    tail, stop_at = ending(end_flange, pts[-1], ways[-1], holes[1], reducers[1])
    for p in tail:
        if p["kind"] == "reducer":  # the run goes through it the other way
            p.update(start=p["end"], end=p["start"], way_in=ways[-1], way_out=ways[-1], sizes=p["sizes"][::-1])
    out += first
    for i, way in enumerate(ways):
        last = i == len(ways) - 1
        if last:
            stop = stop_at
        else:
            angle = math.acos(max(-1.0, min(1.0, float(way @ ways[i + 1]))))
            tangent = size["radius"] * math.tan(angle / 2)
            stop = pts[i + 1] - way * tangent
        if (stop - here) @ way > SAME:
            out.append({"kind": "pipe", "start": here, "end": stop})
        if last:
            out += tail[::-1]
        else:
            here = pts[i + 1] + ways[i + 1] * tangent
            out.append({"kind": "bend", "start": stop, "end": here, "way_in": way, "way_out": ways[i + 1], "angle": math.degrees(angle),
                        "radius": size["radius"]})
    return out


def tee_reach(size, branch):
    """From the middle of a pipe to where a branch welds onto its tee."""
    if branch["dn"] > size["dn"]:
        raise ValueError(f"the branch ({branch['name']}) is larger than the pipe it leaves ({size['name']})")
    up = size["tee"] if branch["dn"] == size["dn"] else REDUCING.get((size["dn"], branch["dn"]))
    if up is None:
        made = [f"DN{b}" for a, b in REDUCING if a == size["dn"]]
        raise ValueError(f"there is no standard {size['name']} tee with a {branch['name']} branch; its branches are {', '.join([*made, size['name']])}")
    return up


def _straight(run, near):
    """The straight pipe of a run nearest to a point: (its index, the way it runs, how far along it the point is, its length), or None."""
    best = None
    for i, p in enumerate(run):
        if p["kind"] == "pipe":
            long = float(np.linalg.norm(p["end"] - p["start"]))
            way = (p["end"] - p["start"]) / long
            at = float(np.clip((near - p["start"]) @ way, 0, long))
            away = float(np.linalg.norm(p["start"] + way * at - near))
            if best is None or away < best[0] - 1e-6:
                best = (away, i, way, at, long)
    return best and best[1:]


def valve(run, v, size, standard):
    """Put a flanged valve into the straight pipe of `run` nearest to v["near"]. v: {"name", "kind" (gate, globe, ball, check, control), "near"} and
    perhaps "stem" (the way its handle points; up, or along X on a riser), "length" (over its flanges) and "height" (from the pipe's middle),
    and "actuator" (how wide a control valve's is).
    Returns (index of the pipe it goes into, the pieces that take its place)."""
    say = f"{v['name']}: a {size['name']} {v['kind']} valve"
    near = np.asarray(v["near"], float)
    across, thick, circle, count, _, neck, _ = FLANGES[standard][size["dn"]]
    long = v.get("length") or VALVES[standard][v["kind"]].get(size["dn"])
    if long is None:
        raise ValueError(f"{say} has no {standard} length in this tool's table: give its length_mm")
    if long < 3 * thick:
        raise ValueError(f"{say} can't be {long:g} mm long: its two flanges alone take {2 * thick:g} mm")
    high = v.get("height") or round(TALL[v["kind"]] * across)
    if high < 0.6 * across:
        raise ValueError(f"{say} can't be {high:g} mm high from the pipe's middle: its flanges already reach {across / 2:g} mm")
    wide = v.get("actuator") or (round(ACTUATOR * across) if v["kind"] == "control" else None)
    if wide and v["kind"] != "control":
        raise ValueError(f"{say} has no actuator: only the kind control does")
    if wide and wide < 1.1 * across:
        raise ValueError(f"{say} can't have an actuator {wide:g} mm wide: it has to be wider than its flanges, which are {across:g} mm")
    if wide and high < 0.6 * wide + across / 2:
        raise ValueError(f"{say} with an actuator {wide:g} mm wide has to be at least {0.6 * wide + across / 2:.0f} mm high, not {high:g}")
    found = _straight(run, near)
    if found is None:
        raise ValueError(f"{say} needs a straight, and this run has none left")
    i, way, at, whole = found
    start, half = run[i]["start"], long / 2 + neck
    if whole < 2 * half - SAME:
        raise ValueError(f"{say} with its flanges needs {2 * half:g} mm of straight pipe; the straight nearest to {spot(near)} is {whole:.0f} mm")
    if at < half - SAME or whole - at < half - SAME:
        raise ValueError(f"{say} with its flanges needs {2 * half:g} mm of straight pipe: on the straight nearest to {spot(near)} its middle can be "
                         f"between {spot(start + way * half)} and {spot(start + way * (whole - half))}")
    if v.get("stem") is None:
        stem = np.eye(3)[2 if abs(way[2]) < 0.9 else 0]
        stem = stem - (stem @ way) * way
    else:
        stem = np.asarray(v["stem"], float)
        if abs(stem @ way) > 1e-3:
            raise ValueError(f"{say} has its stem square to the pipe, which runs along {way_name(way)} there, so it can't point to {way_name(stem)}")
    stem = stem / np.linalg.norm(stem)
    turn = math.pi / count
    hole = stem * math.cos(turn) + np.cross(way, stem) * math.sin(turn)  # bolt holes astride the stem
    a, b = start + way * (at - long / 2), start + way * (at + long / 2)
    flange = lambda p, facing: {"kind": "flange", "standard": standard, "at": p, "facing": facing, "hole": hole, "size": size, "length": neck, "bolted": True}  # noqa: E731
    parts = [{"kind": "pipe", "start": start, "end": a - way * neck}, flange(a, way),
             {"kind": "valve", "name": v["name"], "valve": v["kind"], "standard": standard, "size": size, "start": a, "end": b, "way_in": way,
              "way_out": way, "stem": stem, "hole": hole, "length": long, "height": high, **({"actuator": wide} if wide else {})},
             flange(b, -way), {"kind": "pipe", "start": b + way * neck, "end": run[i]["end"]}]
    return i, [p for p in parts if p["kind"] != "pipe" or np.linalg.norm(p["end"] - p["start"]) > SAME]


def tee(run, near, facing, size, branch):
    """Put a tee for `branch` into the straight pipe of `run` nearest to `near`, its branch facing `facing`. Returns (index of the
    pipe it goes into, the pieces that take its place, where the branch starts)."""
    near, facing, up = np.asarray(near, float), np.asarray(facing, float), tee_reach(size, branch)
    found = _straight(run, near)
    if found is None:
        raise ValueError("the pipe it leaves has no straight to put a tee in")
    i, way, at, long = found
    if abs(way @ facing) > 1e-3:
        raise ValueError(f"a branch leaves square to its pipe, which runs along {way_name(way)} at {spot(run[i]['start'] + way * at)}, not towards {way_name(facing)}")
    half = size["tee"]
    if at < half - SAME or long - at < half - SAME:
        raise ValueError(f"a {size['name']} tee needs {half} mm of straight pipe on both sides of {spot(run[i]['start'] + way * at)}; this straight "
                         f"runs from {spot(run[i]['start'])} to {spot(run[i]['end'])}")
    mid = run[i]["start"] + way * at
    parts = [{"kind": "pipe", "start": run[i]["start"], "end": mid - way * half}, {"kind": "tee", "at": mid, "way": way, "facing": facing,
             "half": half, "up": up, "branch": branch}, {"kind": "pipe", "start": mid + way * half, "end": run[i]["end"]}]
    return i, [p for p in parts if p["kind"] == "tee" or np.linalg.norm(p["end"] - p["start"]) > SAME], mid + facing * up


# --- the list

def listed(line, size, run, supports=(), gasket=None):
    """One run's rows for pipes.csv: metres of pipe with the cut lengths, the number of each fitting and kind of support, and one gasket and one set
    of bolts for every flange that is bolted to something. gasket: {"thickness_mm", "material"} when it isn't the usual 3 mm."""
    cuts = sorted((float(np.linalg.norm(p["end"] - p["start"])) for p in run if p["kind"] == "pipe"), reverse=True)
    rows = []

    def add(item, across, quantity, unit, lengths=""):
        rows.append({"Line": line, "Item": item, "Size": across, "Quantity": quantity, "Unit": unit, "Cut lengths (mm)": lengths})

    if cuts:
        add("Pipe", f"{size['name']} ({size['od']:g} x {size['wall']:g})", round(sum(cuts) / 1000, 3), "m", "; ".join(f"{c:.0f}" for c in cuts))
    count = {}
    for p in run:
        if p["kind"] == "bend":
            key = (0, f"Bend {p['angle']:.0f} deg", size["name"])
        elif p["kind"] == "tee":
            key = (1, "Tee", size["name"] if p["branch"]["dn"] == size["dn"] else f"{size['name']} x {p['branch']['name']}")
        elif p["kind"] == "reducer":
            big, small = sorted(p["sizes"], key=lambda s: -s["dn"])
            key = (2, f"Reducer {p['style'].split('_')[0]}", f"{big['name']} x {small['name']}")
        elif p["kind"] == "flange":
            key = (3, f"Flange {p['standard']} weld neck", p["size"]["name"])
            if p.get("bolted"):
                put = gasket or {}
                made = f" {put['material']}" if put.get("material") else ""
                joints = (6, f"Gasket {p['standard']} {put.get('thickness_mm', 3):g} mm{made}", p["size"]["name"])
                bolts = (7, bolt(p["standard"], p["size"]["dn"])[2], p["size"]["name"])
                count[joints] = count.get(joints, 0) + 1
                count[bolts] = count.get(bolts, 0) + FLANGES[p["standard"]][p["size"]["dn"]][3]
        elif p["kind"] == "valve":
            key = (4, f"Valve {p['name']} {p['valve']} {p['standard']} {p['length']:g} mm", size["name"])
        else:
            continue
        count[key] = count.get(key, 0) + 1
    for kind in supports:
        key = (5, f"Support {kind}", size["name"])
        count[key] = count.get(key, 0) + 1
    for (_, item, across), n in sorted(count.items()):
        add(item, across, n, "pcs")
    return rows


# --- holes through walls and floors

def crossings(verts, faces, start, way):
    """Where a line runs inside a solid: [(in, out, the flattest angle it meets a face at there, as a cosine)], in mm from start."""
    a, b, c = (np.asarray(verts, float)[np.asarray(faces, int)[:, i]] for i in range(3))
    n = np.cross(b - a, c - a)
    size = np.linalg.norm(n, axis=1)
    n = n / np.maximum(size, 1e-12)[:, None]
    slope = n @ way
    hit = (size > 1e-6) & (np.abs(slope) > 1e-6)
    a, b, c, n, slope = a[hit], b[hit], c[hit], n[hit], slope[hit]
    t = ((a - start) * n).sum(1) / slope
    at = start + t[:, None] * way
    inside = np.ones(len(t), bool)
    for p, q in ((a, b), (b, c), (c, a)):  # a hair over each edge counts, or a line through the seam of two triangles meets neither
        side = q - p
        inside &= (np.cross(side, at - p) * n).sum(1) >= -0.01 * np.linalg.norm(side, axis=1)
    out, begun = [], None
    for x, s in sorted(zip(t[inside], slope[inside])):
        if s < 0:
            begun = (x, -s) if begun is None else begun
        elif begun is not None:
            out.append((float(begun[0]), float(x), float(min(begun[1], s))))
            begun = None
    return [k for k in out if k[1] - k[0] > 1]
