"""Where the saw cuts of a floor go (blender/joints.py): plain numbers."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import joints  # noqa: E402

LO, HI = [0, 0, -200], [18000, 12000, 0]


def test_no_bay_is_longer_than_the_largest_one():
    j = joints.layout(LO, HI, largest=5000)
    assert j["x"] == [4500, 9000, 13500] and j["y"] == [4000, 8000]
    assert joints.layout(LO, HI, largest=6000)["x"] == [6000, 12000], "a bay may be just as long"


def test_a_cut_is_a_quarter_of_the_slab_deep_and_at_least_25():
    assert joints.layout(LO, HI, largest=5000)["depth"] == 50
    assert joints.layout([0, 0, -80], HI, largest=5000)["depth"] == 25
    assert joints.layout(LO, HI, largest=5000, depth=70)["depth"] == 70


def test_joints_where_they_are_asked_for():
    j = joints.layout(LO, HI, xs=[12000, 6000])
    assert j["x"] == [6000, 12000] and j["y"] == [] and j["width"] == 5


@pytest.mark.parametrize("given,said", [
    (dict(xs=[18000]), "at the edge"), (dict(xs=[20000]), "outside"), (dict(xs=[6000, 6030]), "closer than"), (dict(largest=5000, depth=200), "right through"),
    (dict(largest=5000, depth=0), "more than 0"), (dict(largest=5000, width=0), "more than 0"), (dict(largest=300), "at least 1000"), (dict(largest=20000), "no joint")])
def test_what_makes_no_sense_is_refused(given, said):
    with pytest.raises(ValueError, match=said):
        joints.layout(LO, HI, **given)


def test_long_narrow_bays_are_told():
    assert joints.layout(LO, HI, largest=5000)["longest_to_shortest"] == 1.12
    assert joints.layout(LO, HI, xs=[9000])["longest_to_shortest"] == 1.33
