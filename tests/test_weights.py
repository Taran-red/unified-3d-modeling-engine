"""Weights and what hollow parts hold: blender/weights.py on meshes with known answers. Pure; the same on IFC models in test_weights_ifc.py."""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "blender"), str(Path(__file__).resolve().parent)]

import weights  # noqa: E402
from pipemesh import joined, tube  # noqa: E402

FLAT = math.sin(2 * math.pi / 72) * 72 / (2 * math.pi)  # the test meshes are 72-sided


def cube(at=(0, 0, 0), a=100.0, inward=False):
    v = np.array([[x, y, z] for x in (0, a) for y in (0, a) for z in (0, a)], float) + at
    f = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])
    return v, f[:, ::-1] if inward else f


def test_a_solid_far_from_the_origin():
    v, c = weights.solid(*cube((5e6, -3e6, 1e5)))
    assert v == pytest.approx(1e6, rel=1e-9) and c == pytest.approx([5e6 + 50, -3e6 + 50, 1e5 + 50], abs=1e-3)


@pytest.mark.parametrize("way", [(1, 0, 0), (0, 0, 1), (1, 2, -0.5)])
def test_a_pipe_holds_its_bore(way):
    held, at = weights.inside(*tube((1000, 2000, 3000), way, 4000, 114.3, 107.1))
    w = np.array(way) / np.linalg.norm(way)
    assert held == pytest.approx(math.pi / 4 * 107.1 ** 2 * 4000 * FLAT, rel=1e-6)
    assert at == pytest.approx(np.array([1000, 2000, 3000]) + w * 2000, abs=0.01)


def test_the_bolt_holes_of_a_flange_hold_nothing():
    disc = [tube((0, 0, 0), (1, 0, 0), 20, 220, 107.1)]
    for a in np.arange(8) * math.pi / 4:  # loose liners stand for the skins of the holes
        disc.append(tube((0, 90 * math.cos(a), 90 * math.sin(a)), (1, 0, 0), 20, 18.01, 18))
    held, at = weights.inside(*joined(*disc), one=True)
    assert held == pytest.approx(math.pi / 4 * 107.1 ** 2 * 20 * FLAT, rel=1e-6) and at == pytest.approx([10, 0, 0], abs=0.01)


def test_a_solid_lump_holds_nothing():
    assert weights.inside(*cube())[0] == 0


@pytest.mark.parametrize("name, kg", [("S355", 7850), ("S235JRH", 7850), ("P265GH", 7850), ("C30/37", 2500), ("1.4301", 7900), ("1.4404", 8000)])
def test_metals_and_concrete_are_known_by_name(name, kg):
    assert weights.density(name, {}) == kg


def test_a_name_that_could_be_anything_is_not_guessed():
    assert weights.density("Sandwich panel", {}) is None and weights.density("C24", {}) is None  # C24 is timber, C20/25 concrete
    assert weights.density("Sandwich panel", {"Sandwich panel": 120}) == 120
    assert weights.density("S355", {"S355": 7800}) == 7800


def test_parts_add_up_to_one_weight_and_centre():
    kg, at = weights.together([(10, (0, 0, 0)), (30, (400, 0, 80))])
    assert kg == 40 and at == pytest.approx([300, 0, 60])
    assert weights.together([]) == (0, None)
