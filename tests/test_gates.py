"""The room sectional, roller and sliding doors need (blender/gates.py), and its independent check (blender/gatecheck.py)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import gatecheck  # noqa: E402
import gates  # noqa: E402


def outer(boxes):
    b = np.array(boxes, float)
    return b[:, 0].min(0).tolist(), b[:, 1].max(0).tolist()


def test_a_sectional_door_needs_room_above_beside_and_behind():
    s = gates.space("sectional", 4000, 4500)
    assert outer(s) == ([-100, 0, 0], [4100, 5000, 4910])
    assert not any(a[0] < 2000 < b[0] and a[2] < 4400 for a, b in s)  # nobody has to keep the way through free of itself


def test_high_lift_goes_up_first():
    s = gates.space("sectional", 3000, 3000, lift=1000)
    assert outer(s) == ([-100, 0, 0], [3100, 2500, 4410])
    deep = [b for b in s if b[1][1] == 2500]
    assert [b[0][2] for b in deep] == [4000]  # the tracks turn in above the lift


def test_a_vertical_lift_needs_twice_the_height_and_no_depth():
    s = gates.space("sectional", 3000, 3000, lift=3000)
    assert outer(s) == ([-100, 0, 0], [3100, 500, 6230])


def test_a_roller_door_needs_a_box_above_it():
    s = gates.space("roller", 3000, 4000)
    assert outer(s) == ([-125, 0, 0], [3125, 500, 4500])


@pytest.mark.parametrize("to, span", [("start", (-3100, 3100)), ("end", (-100, 6100)), ("both", (-1600, 4600))])
def test_a_sliding_door_needs_wall_beside_it(to, span):
    s = gates.space("sliding", 3000, 3500, slides_to=to)
    lo, hi = outer(s)
    assert (lo[0], hi[0]) == span and (lo[1], hi[1]) == (0, 250) and hi[2] == 3800


def test_the_makers_sizes_win():
    s = gates.space("sectional", 3000, 3000, headroom=250, side=150, depth=3300)
    assert outer(s) == ([-150, 0, 0], [3150, 3300, 3250])


@pytest.mark.parametrize("kind, more", [("sectional", {}), ("sectional", {"lift": 900}), ("sectional", {"lift": 4000}), ("sectional", {"headroom": 300, "side": 90}),
                                        ("roller", {}), ("sliding", {"slides_to": "both"}), ("sliding", {"slides_to": "end", "depth": 180})])
def test_the_check_works_out_the_same_room_by_itself(kind, more):
    made = gates.space(kind, 3600, 4000, **more)
    want = {"kind": kind, "width": 3600, "height": 4000, **more}
    assert gatecheck.differs(made, want) == []
    for k in range(len(made)):
        bad = [[list(a), list(b)] for a, b in made]
        bad[k][1][2] += 40
        assert gatecheck.differs(bad, want)
        assert gatecheck.differs(made[:k] + made[k + 1:], want)


def block(lo, hi):
    lo, hi = np.array(lo, float), np.array(hi, float)
    v = np.array([[(lo, hi)[i][0], (lo, hi)[j][1], (lo, hi)[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
    f = [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]]
    return v, np.array(f)


@pytest.mark.parametrize("lo, hi, hit", [
    ((1000, 2000, 4600), (1200, 2200, 9000), True),    # a post through the tracks above
    ((-5000, 3000, 4700), (9000, 3100, 4800), True),   # a beam across, with no corner of it inside
    ((-9000, -9000, -9000), (9000, 9000, 9000), True),  # all of it inside something solid
    ((-5000, -500, -200), (9000, 9000, 0), False),     # the floor it stands on
    ((1000, 0, 0), (1200, 300, 4400), False),          # in the way through, not in the tracks' way
    ((-5000, 0, 4910), (9000, 300, 5200), False)])     # right above
def test_what_stands_in_the_room_is_found(lo, hi, hit):
    boxes = gates.space("sectional", 4000, 4500)
    assert gatecheck.blocked(boxes, *block(lo, hi)) is hit
