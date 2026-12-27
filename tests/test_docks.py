"""The layout of a loading dock (blender/docks.py), plain numbers: x along the dock's edge from its middle, y into the building from the edge, z from the floor."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import docks  # noqa: E402

SIZES = {"width": 2000, "length": 2500, "deep": 600, "wall": 200, "base": 200}


def box(p):
    return [*p["low"], *p["high"]]


def test_the_pit_is_open_to_the_yard():
    d = docks.dock(**SIZES)
    parts = {p["name"]: box(p) for p in d["parts"]}
    assert parts["pit wall 1"] == [-1200, 0, -600, -1000, 2500, 0] and parts["pit wall 2"] == [1000, 0, -600, 1200, 2500, 0]
    assert parts["pit wall 3"] == [-1200, 2500, -600, 1200, 2700, 0] and parts["pit base"] == [-1200, 0, -800, 1200, 2700, -600]
    assert d["hole"] == [-1200, 0, 1200, 2700]


def test_the_leveller_lies_level_with_the_floor_with_a_gap_all_round():
    d = docks.dock(**SIZES)
    x0, y0, _, x1, y1, z1 = box(next(p for p in d["parts"] if p["name"] == "leveller"))
    assert z1 == 0 and (x0, x1) == (-985, 985) and y0 == 0 and y1 == 2485


def test_bumpers_stand_out_on_both_sides():
    d = docks.dock(**SIZES, bumper={"size": [250, 500], "out": 100})
    one, two = (box(p) for p in d["parts"] if "bumper" in p["name"])
    assert one == [-1250, -100, -500, -1000, 0, 0] and two == [1000, -100, -500, 1250, 0, 0]


def test_a_canopy_hangs_at_its_clear_height_above_the_yard():
    d = docks.dock(**SIZES, yard=1200, canopy={"out": 3000, "clear": 4700, "wide": 4000, "thick": 150, "from": 65})
    assert box(next(p for p in d["parts"] if p["name"] == "canopy")) == [-2000, -2935, 3500, 2000, 65, 3650]


def test_how_far_a_leveller_reaches():
    assert docks.reach(2500) == pytest.approx(312.5) and docks.reach(2000) == 250


@pytest.mark.parametrize("change,words", [({"width": 0}, "width"), ({"length": -1}, "length"), ({"deep": 100}, "150"), ({"wall": 0}, "wall"),
                                          ({"yard": 700}, "no deeper"), ({"yard": 0}, "yard")])
def test_what_cant_be_built_is_refused(change, words):
    with pytest.raises(ValueError, match=words):
        docks.dock(**{**SIZES, **change})
