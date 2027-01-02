"""Ducts and trays found again in their meshes (blender/ductcheck.py), on boxes made here by hand. No Blender."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import ductcheck as dk  # noqa: E402


def box(lo, hi):
    c = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], float)
    return c, np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])


def joined(*parts):
    at, verts, faces = 0, [], []
    for v, f in parts:
        verts.append(v)
        faces.append(f + at)
        at += len(v)
    return np.concatenate(verts), np.concatenate(faces)


def sheet(x0, x1, y=0.0, z=3000.0, w=400, h=200, t=1.0):
    """A straight rectangular duct along X as its four sheets."""
    a, b = w / 2, h / 2
    return joined(box((x0, y - a, z - b), (x1, y + a, z - b + t)), box((x0, y - a, z + b - t), (x1, y + a, z + b)),
                  box((x0, y - a, z - b + t), (x1, y - a + t, z + b - t)), box((x0, y + a - t, z - b + t), (x1, y + a, z + b - t)))


WANT = {"kind": "duct", "points": [[0, 0, 3000], [5000, 0, 3000]], "width": 400, "height": 200, "radius": 150, "sheet": 1.0}


def found(*meshes, hangers=(), **change):
    return dk.measure(list(meshes), list(hangers), {**WANT, **change})["problems"]


def test_a_right_duct_has_nothing_wrong():
    assert found(sheet(0, 5000)) == []
    assert found(sheet(0, 2000), sheet(2000, 5000)) == []


@pytest.mark.parametrize("meshes,why", [
    ([sheet(0, 2000), sheet(2100, 5000)], "missing"),
    ([sheet(0, 4900)], "missing"),
    ([sheet(0, 5100)], "beyond"),
    ([sheet(0, 5000, w=380)], "380"),
    ([sheet(0, 5000, h=230)], "230"),
    ([sheet(0, 5000, t=2.0)], "2.0 mm thick"),
    ([sheet(0, 5000, y=15)], "15 mm off"),
    ([sheet(0, 5000, w=200, h=400)], "on its edge|200"),
    ([box((0, -200, 2900), (5000, 200, 3100))], "solid"),
])
def test_planted_faults_are_named(meshes, why):
    import re
    said = " ".join(found(*meshes))
    assert re.search(why, said), said or "nothing said"


def hanger(x, top=4000, under=2900, half=230):
    return joined(box((x - 20, -half, under - 40), (x + 20, half, under)), box((x - 5, -half + 5, under), (x + 5, -half + 15, top)), box((x - 5, half - 15, under), (x + 5, half - 5, top)))


HUNG = {"hang_from": 4000, "spacing": 2500}


def test_hangers_are_found_and_measured():
    right = [hanger(x) for x in (300, 2500, 4700)]
    assert found(sheet(0, 5000), hangers=right, **HUNG) == []
    for wrong, why in (([right[0], right[2]], "apart"), (right[1:], "from its end"), ([*right[:2], hanger(4700, top=3800)], "3800"), ([*right[:2], hanger(4700, under=2880)], "underside"), ([], "no hangers")):
        assert why in " ".join(found(sheet(0, 5000), hangers=wrong, **HUNG)), why


def crate(at, size=(100, 100, 100)):
    at, half = np.asarray(at, float), np.asarray(size, float) / 2
    return box(at - half, at + half)


ELBOW = [(0, 0, 3000), (5000, 0, 3000), (5000, 4000, 3000)]


@pytest.mark.parametrize("kind, h", [("duct", 200), ("round duct", 400), ("tray", 200)])
def test_what_lies_inside_is_found(kind, h):
    want = {"kind": kind, "points": ELBOW, "width": 400, "height": h, "radius": 200}
    for at, size in [((2000, 0, 3000), (50, 50, 50)), ((5000, 2000, 3000), (90, 90, 60)), ((2000, 0, 3000), (20, 3000, 3000)), ((4880, 120, 3000), (40, 40, 40)), ((2000, 190, 3000), (60, 60, 60)),
                     ((2000, 0, 3000 + h / 2), (60, 60, 20))]:
        assert dk.inside(*crate(at, size), want), (at, size)
    for at, size in [((2000, 300, 3000), (100, 180, 100)), ((2000, 0, 3000 + h / 2 + 31), (400, 400, 60)), ((-60, 0, 3000), (118, 400, h)), ((5150, -150, 3000), (20, 20, 20)),
                     ((5000, 4070, 3000), (400, 138, h))]:
        assert not dk.inside(*crate(at, size), want), (at, size)


@pytest.mark.parametrize("seed", range(12))
def test_random_crates_are_inside_or_not(seed):
    r = np.random.default_rng(5150 + seed)
    w, h = r.integers(20, 90, 2) * 10.0
    turn = r.uniform(0, 2 * np.pi)
    way, side = np.array([np.cos(turn), np.sin(turn), 0]), np.array([-np.sin(turn), np.cos(turn), 0])
    want = {"kind": "duct", "points": [np.zeros(3), way * 6000], "width": w, "height": h, "radius": 150}
    for _ in range(6):
        s, a, z, size = r.uniform(300, 5700), r.uniform(-w, w), r.uniform(-h, h), r.uniform(10, 60)
        gap = max(abs(a) - w / 2, abs(z) - h / 2)
        if abs(gap) > size + 3:  # clearly in or clearly out, however the crate is turned
            assert bool(dk.inside(*crate(way * s + side * a + [0, 0, z], (size,) * 3), want)) == (gap < 0)
