"""pipecheck.rests: does a plate lie on another solid's face, however large that face's triangles are?"""
import pathlib
import sys

import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "blender"))
import pipecheck as pc  # noqa: E402

FLOOR = np.array([[-1000, -1500, 0], [26000, -1500, 0], [26000, 12500, 0], [-1000, 12500, 0]], float), np.array([[0, 1, 2], [0, 2, 3]])


def plate(x, y, z, a=140, t=10):
    return np.array([[x + i * a, y + j * a, z + k * t] for i in (0, 1) for j in (0, 1) for k in (0, 1)], float)


@pytest.mark.parametrize("x, y, z, there", [(6545, 1430, 0, True), (6545, 1430, 1.5, True), (6545, 1430, -1.5, True), (6545, 1430, 5, False), (27000, 1430, 0, False), (6545, -2000, 0, False), (6545, 1430, -40, False)])
def test_a_plate_on_a_large_floor(x, y, z, there):
    assert pc.rests(plate(x, y, z), *FLOOR) is there


def test_an_upright_face_counts_too():
    wall = FLOOR[0][:, [2, 0, 1]], FLOOR[1]
    assert pc.rests(plate(0, 5000, 3000), *wall) and not pc.rests(plate(20, 5000, 3000), *wall)
