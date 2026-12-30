"""Pits, trenches and bunds worked out from their sizes (blender/pits.py): plain numbers, no IFC."""
import sys

import numpy as np
import pytest

from unified_3d_modeling_engine.state import ROOT

sys.path.insert(0, str(ROOT / "blender"))
import pits  # noqa: E402

PIT = {"size": [3000, 2000], "depth": 1200, "wall": 200, "base": 250}


def box(p):
    """(low, high) corner of one part."""
    at, size = np.array(p["at"], float), np.array(p["size"], float)
    return np.array([*(at - size / 2), p["top"] - p["high"]]), np.array([*(at + size / 2), p["top"]])


def test_a_pit_has_its_clear_size_between_the_walls_and_above_its_base():
    p = pits.pit(**PIT)
    walls, base = p["walls"], p["base"]
    assert len(walls) == 4 and p["hole"] == [3400, 2400]
    lo, hi = box(base)
    assert hi[2] == -1200 and lo[2] == -1450 and tuple(base["size"]) == (3400, 2400)
    assert all(box(w)[1][2] == 0 and box(w)[0][2] == -1200 for w in walls), "from the base up to the floor"
    inside = np.array([(x, y) for x in (-1499, 1499) for y in (-999, 999)])
    for w in walls:
        lo, hi = box(w)
        assert not ((inside > lo[:2]) & (inside < hi[:2])).all(1).any()


def test_its_walls_meet_and_never_overlap():
    walls = [box(w) for w in pits.pit(**PIT)["walls"]]
    for i, (a, b) in enumerate(walls):
        for c, d in walls[i + 1:]:
            assert (np.minimum(b, d) - np.maximum(a, c)).min() <= 0
    assert sum(np.prod(b - a) for a, b in walls) == (3400 * 2400 - 3000 * 2000) * 1200


def test_a_trench_is_a_long_pit_along_its_line():
    p = pits.trench([1000, 1000], [1000, 9000], width=600, depth=800, wall=150, base=150)
    assert p["at"] == [1000, 5000] and p["direction"] == 90 and p["size"] == [8000, 600]


def test_a_bund_stands_on_the_floor_and_holds_its_inside():
    b = pits.bund([8000, 5000], height=900, wall=200)
    assert len(b["walls"]) == 4 and all(box(w)[0][2] == 0 and box(w)[1][2] == 900 for w in b["walls"]) and b["holds_m3"] == pytest.approx(36)


@pytest.mark.parametrize("change", [{"size": [0, 2000]}, {"depth": 0}, {"wall": 0}, {"base": -1}])
def test_sizes_have_to_be_more_than_nothing(change):
    with pytest.raises(ValueError, match="more than 0"):
        pits.pit(**{**PIT, **change})


def test_a_trench_needs_a_length():
    with pytest.raises(ValueError, match="more than 0"):
        pits.trench([0, 0], [0, 0], width=600, depth=800, wall=150, base=150)
