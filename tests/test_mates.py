"""Where mates put a part (sidecar/mates.py): turned and moved so that every one of them holds, or told why that can't be."""
import sys

import numpy as np
import pytest

from unified_3d_modeling_engine.state import ROOT

sys.path.insert(0, str(ROOT / "sidecar"))
import mates  # noqa: E402

X, Y, Z = np.eye(3)
face = lambda n, p, to_n, to_p: ("face", np.array(n, float), np.array(p, float), np.array(to_n, float), np.array(to_p, float), False)  # noqa: E731
axis = lambda d, p, to_d, to_p, flip=False: ("axis", np.array(d, float), np.array(p, float), np.array(to_d, float), np.array(to_p, float), flip)  # noqa: E731
way = lambda d, to_d: ("way", np.array(d, float), np.zeros(3), np.array(to_d, float), np.zeros(3), False)  # noqa: E731


def holds(turn, move, all_of):
    for kind, d, p, to_d, to_p, _ in all_of:
        d, p = turn @ d, turn @ p + move
        if kind == "axis":
            assert np.linalg.norm(np.cross(d, to_d)) < 1e-9 and np.linalg.norm(np.cross(p - to_p, to_d)) < 1e-6
        else:
            assert np.linalg.norm(d - to_d) < 1e-9
        if kind == "face":
            assert abs((p - to_p) @ to_d) < 1e-6


def test_three_faces_place_a_block():
    asked = [face(-Z, [0, 0, 0], -X, [5, 0, 0]), face(X, [40, 0, 0], Y, [0, 7, 0]), face(Y, [0, 20, 0], Z, [0, 0, 9])]
    turn, move, free = mates.solve(asked)
    holds(turn, move, asked)
    assert free is None and np.isclose(np.linalg.det(turn), 1)


def test_an_axis_and_a_face_leave_only_the_turn():
    asked = [axis(Z, [0, 0, 0], X, [0, 30, 40]), face(-Z, [0, 0, 0], -X, [12, 0, 0])]
    turn, move, free = mates.solve(asked)
    holds(turn, move, asked)
    assert np.allclose(np.abs(free), X) and np.allclose(move, [12, 30, 40])


def test_an_axis_may_have_to_turn_over():
    """The face decides which way round, not the axis."""
    asked = [axis(Z, [0, 0, 0], Z, [3, 4, 0]), face(Z, [0, 0, 10], -Z, [0, 0, 50])]
    turn, move, _ = mates.solve(asked)
    holds(turn, move, asked)
    assert np.allclose(turn @ Z, -Z) and np.allclose(move, [3, 4, 60])


def test_two_axes_and_a_face_fix_it_all():
    asked = [face(-Z, [0, 0, 0], -Z, [0, 0, 15]), axis(Z, [10, 0, 0], Z, [0, 10, 0]), axis(Z, [-10, 0, 0], Z, [0, -10, 0])]
    turn, move, free = mates.solve(asked)
    holds(turn, move, asked)
    assert free is None and np.allclose(turn @ X, Y) and np.allclose(move, [0, 0, 15])


def test_a_way_stops_the_turn():
    asked = [axis(Z, [0, 0, 0], Z, [0, 0, 0]), face(-Z, [0, 0, 0], -Z, [0, 0, 1]), way(X, -Y)]
    turn, move, free = mates.solve(asked)
    holds(turn, move, asked)
    assert free is None


@pytest.mark.parametrize("asked,says", [
    ([face(-Z, [0, 0, 0], -Z, [0, 0, 5])], "can still slide along x and y"),
    ([axis(Z, [0, 0, 0], X, [0, 0, 0])], "can still slide along x"),
    ([axis(Z, [10, 0, 0], Z, [10, 0, 0]), axis(Z, [-10, 0, 0], Z, [-11, 0, 0]), face(-Z, [0, 0, 0], -Z, [0, 0, 0])], "off by"),
    ([face(-Z, [0, 0, 0], -Z, [0, 0, 5]), face(Z, [0, 0, 10], Z, [0, 0, 16])], "off by 1 mm"),
    ([face(-Z, [0, 0, 0], -Z, [0, 0, 5]), face(X, [0, 0, 10], Z, [0, 0, 16])], "off by 90°"),
    ([face(-Z, [0, 0, 0], X, [5, 0, 0]), face(X, [40, 0, 0], Y, [0, 7, 0]), face(Y, [0, 20, 0], Z, [0, 0, 9])], "contradict"),  # only its mirror image fits
])
def test_what_mates_cannot_do_is_told(asked, says):
    with pytest.raises(ValueError, match=says):
        mates.solve(asked)


def test_random_places_are_found_again():
    rng = np.random.default_rng(3)
    for _ in range(200):
        q, _r = np.linalg.qr(rng.normal(size=(3, 3)))
        q *= np.sign(np.linalg.det(q))
        t, asked = rng.uniform(-500, 500, 3), []
        for d in (X, Y, Z) if rng.random() < 0.5 else (Z, X):
            p = rng.uniform(-50, 50, 3)
            on = np.cross(q @ d, rng.normal(size=3)) * 10  # another point of the same plane
            asked.append(face(d, p, q @ d, q @ p + t + on))
        if len(asked) == 2:
            p = rng.uniform(-50, 50, 3)
            asked.append(axis(X, p, q @ X * rng.choice([1, -1]), q @ (p + 7 * X) + t))
        turn, move, free = mates.solve(asked)
        assert np.allclose(turn, q, atol=1e-8) and np.allclose(move, t, atol=1e-5) and free is None
