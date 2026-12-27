"""Two parts that only touch are not in each other, whatever the clash engine says of ones that are turned (blender/framecheck.py)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import framecheck as fc  # noqa: E402

BOX = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
EYE = np.eye(3)


def turned(deg):
    a = np.radians(deg)
    return np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])


def test_end_to_end_is_touching_and_five_millimetres_in_is_not():
    r = turned(30)
    one, other = BOX * [4500, 140, 73] @ r.T, (BOX * [4500, 140, 73] + [4500, 0, 0]) @ r.T
    assert fc.only_touch(one, other, [r]) and not fc.only_touch(one, other - r[:, 0] * 5, [r])
    assert not fc.only_touch(one, other, [EYE]), "seen along the world's axes their boxes cross: only their own axes tell"


def test_the_axes_of_either_one_are_enough():
    post, plank = BOX * [100, 100, 3000], (BOX * [2000, 40, 200] @ turned(45).T) + [120, 100, 0]
    assert fc.only_touch(post, plank, [EYE, turned(45)]) == fc.only_touch(plank, post, [turned(45), EYE])
