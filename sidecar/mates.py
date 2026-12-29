"""Where a part of an assembly goes: turned and moved so that all its mates hold. Plain numpy.

A mate is (kind, d, p, to_d, to_p, flip): d and p a direction and a point of the part, to_d and to_p where they must come in the assembly.
face: the part's face with outward normal d through p comes to lie in the plane through to_p with normal to_d. axis: the line p, d comes onto the line
to_p, to_d, either way round (flip: the other way first). way: only the directions.
"""
import itertools
import math

import numpy as np

ANGLE, LONG = 1e-6, 1e-5  # radians and mm that mates may miss by


def _turn(pairs):
    """(the turn that brings every first direction onto its second, how many directions are fixed: 0, 1 or 3)"""
    if not pairs:
        return np.eye(3), 0
    a, b = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
    if np.linalg.svd(a)[1][1:2].sum() < 1e-6:  # all along one line: the least turn that does it
        d, to = a[0], b[0]
        c, axis = d @ to, np.cross(d, to)
        if c < -1 + 1e-12:  # right round, about a main axis across it
            axis = np.cross(d, np.eye(3)[np.abs(d).argmin()])
            axis /= np.linalg.norm(axis)
            return 2 * np.outer(axis, axis) - np.eye(3), 1
        k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
        return np.eye(3) + k + k @ k / (1 + c), 1
    u, _, vt = np.linalg.svd(b.T @ a)
    return u @ np.diag([1, 1, np.linalg.det(u) * np.linalg.det(vt)]) @ vt, 3


def _apart(off):
    """How much two mates disagree when the place found is in the middle of them."""
    return float(sum(sorted(off)[-2:]))


def _try(mates, signs):
    """(how far off, in words or None, turn, move, the axis it can still turn about or None, ways it can still slide)"""
    pairs, axes, k = [], [], 0
    for kind, d, p, to_d, to_p, _ in mates:
        if kind == "axis":
            to_d = to_d * signs[k]
            k += 1
            axes.append((d, p, to_d, to_p))
        pairs.append((d, to_d))
    for (d, p, to_d, to_p), (e, q, to_e, to_q) in itertools.combinations(axes, 2):  # two lines side by side: the way from one to the other
        if np.linalg.norm(np.cross(d, e)) < ANGLE:
            here, there = (q - p) - ((q - p) @ d) * d, (to_q - to_p) - ((to_q - to_p) @ to_d) * to_d
            if min(np.linalg.norm(here), np.linalg.norm(there)) > LONG:
                pairs.append((here / np.linalg.norm(here), there / np.linalg.norm(there)))
    turn, fixed = _turn(pairs)
    off = _apart([math.atan2(np.linalg.norm(np.cross(turn @ a, b)), (turn @ a) @ b) for a, b in pairs])
    if off > ANGLE:
        return (off * 1e3, f"off by {math.degrees(off):.3g}°"), turn, None, None, None
    rows, want = [np.zeros(3)], [0.0]
    for kind, d, p, to_d, to_p, _ in mates:
        if kind != "way":
            for n in ([to_d] if kind == "face" else np.linalg.svd(to_d[None])[2][1:]):
                rows.append(n)
                want.append(n @ (to_p - turn @ p))
    rows, want = np.array(rows), np.array(want)
    move = np.linalg.lstsq(rows, want, rcond=1e-9)[0]
    off = _apart(np.abs(rows @ move - want))
    _, size, ways = np.linalg.svd(rows)
    slide = [w for w, s in itertools.zip_longest(ways, size, fillvalue=0) if s < 1e-6]
    free = None if fixed == 3 else pairs[0][1] if pairs else np.zeros(3)
    return ((off, f"off by {off:.3g} mm") if off > LONG else None), turn, move, free, slide


def _named(ways):
    """Ways a part can slide, by the axes they reach along."""
    along = [a for a, on in zip("xyz", np.abs(np.array(ways)).max(0) > 0.02) if on]
    return " and ".join(along)


def solve(mates):
    """(turn 3 x 3, move, the axis it can still turn about or None). ValueError: what stops it."""
    lines = [m for m in mates if m[0] == "axis"]
    best = None
    for signs in itertools.product((1, -1), repeat=len(lines)):
        got = _try(mates, [s * (-1 if m[5] else 1) for s, m in zip(signs, lines)])
        if best is None or (best[0] and (not got[0] or got[0][0] < best[0][0])):
            best = got
        if not best[0]:
            break
    wrong, turn, move, free, slide = best
    if wrong:
        raise ValueError(f"its mates contradict each other: the best place for them is still {wrong[1]}")
    if slide:
        raise ValueError(f"it can still slide along {_named(slide)}: give one more mate")
    return turn, move, free
