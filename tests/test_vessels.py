"""Tanks, vessels and silos as plain numbers (blender/vessels.py): the shell's outline, what it holds, where its nozzles are, what it stands on."""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import vessels as vs  # noqa: E402


def made(**more):
    return vs.layout(**{"diameter": 2000, "shell": 3000, "wall": 8, "bottom": "dished", "top": "dished", "support": {"kind": "legs", "count": 4, "height": 800}, **more})


def test_a_dished_end_is_a_crown_as_wide_as_the_vessel_and_a_knuckle_of_a_tenth():
    r = made()
    curve = vs.head("dished", 2000, 8)
    assert curve["rise"] == pytest.approx(0.1937 * 2000, abs=1)  # the published 0.1935 D, inside or outside to a rounding
    knuckle, crown = curve["arcs"]
    assert (crown["radius"], knuckle["radius"]) == (2000, 200)
    assert np.hypot(*(np.array(crown["end"]) - crown["middle"])) == pytest.approx(2000)
    assert crown["end"][0] == pytest.approx(0) and knuckle["start"] == pytest.approx((1000, 0))
    assert r["shell"]["low"] == pytest.approx(800 + 0) and r["shell"]["high"] == pytest.approx(3800)


def test_an_elliptical_end_is_a_quarter_of_the_diameter_deep_to_a_few_mm():
    assert vs.head("elliptical", 2000, 8)["rise"] == pytest.approx(0.255 * 2000, abs=6)


def test_the_arcs_of_an_end_meet_without_a_corner():
    for shape in ("dished", "elliptical"):
        knuckle, crown = vs.head(shape, 1800, 6)["arcs"]
        assert knuckle["end"] == pytest.approx(crown["start"])
        a, b = np.array(knuckle["end"]) - knuckle["middle"], np.array(crown["start"]) - crown["middle"]
        assert abs(a[0] * b[1] - a[1] * b[0]) / np.hypot(*a) / np.hypot(*b) < 1e-9


def test_what_a_vessel_holds_is_worked_out_from_its_inside():
    flat = made(bottom="flat", top="flat", support=None, wall=10)
    assert flat["holds_m3"] == pytest.approx(math.pi * 0.99 ** 2 * 2.98, rel=1e-3)
    cone = made(bottom="cone", cone=60, outlet=300, top="flat", wall=10, support={"kind": "legs", "count": 4, "height": 1700})
    more = cone["holds_m3"] - math.pi * 0.99 ** 2 * 2.99
    h = (1.0 - 0.15) * math.tan(math.radians(60))
    assert more == pytest.approx(math.pi * h / 3 * (0.99 ** 2 + 0.99 * 0.14 + 0.14 ** 2), rel=0.02)


def test_a_nozzle_on_the_shell_faces_away_from_the_middle_and_one_on_top_faces_up():
    r = made(nozzles=[{"name": "N1", "size": "DN100", "on": "shell", "at": 500, "angle": 90}, {"name": "N2", "size": "DN80", "on": "top", "angle": 0, "off": 300}, {"name": "N3", "size": "DN50", "on": "bottom"}])
    n1, n2, n3 = r["nozzles"]
    assert n1["facing"] == pytest.approx([0, 1, 0]) and n1["face"] == pytest.approx([0, 1000 + 200, 1300])
    assert n2["facing"] == pytest.approx([0, 0, 1]) and n2["face"][:2] == pytest.approx([300, 0]) and n2["face"][2] == pytest.approx(r["high"] + 200)
    assert n3["facing"] == pytest.approx([0, 0, -1]) and n3["face"][2] == pytest.approx(r["low"] - 200)


def test_a_lying_vessel_has_its_middle_line_level_on_two_saddles():
    r = made(lying=True, support={"kind": "saddles", "height": 1500}, nozzles=[{"name": "N1", "size": "DN100", "on": "shell", "at": 1500, "angle": 90}, {"name": "N2", "size": "DN50", "on": "top"}])
    assert r["axis"] == pytest.approx([1, 0, 0]) and r["middle"] == pytest.approx(1500)
    assert r["nozzles"][0]["facing"] == pytest.approx([0, 0, 1]) and r["nozzles"][0]["face"] == pytest.approx([1500, 0, 1500 + 1200])
    assert r["nozzles"][1]["facing"] == pytest.approx([1, 0, 0])
    assert [s["at"] for s in r["support"]["saddles"]] == pytest.approx([600, 2400])  # a fifth of the length in from each end


def test_legs_stand_evenly_round_the_shell():
    legs = made()["support"]["legs"]
    assert len(legs) == 4 and all(np.hypot(*q["at"]) == pytest.approx(np.hypot(*legs[0]["at"])) for q in legs)
    assert sorted(round(math.degrees(math.atan2(q["at"][1], q["at"][0]))) % 360 for q in legs) == [45, 135, 225, 315]


@pytest.mark.parametrize("change,said", [
    ({"wall": 0}, "wall"), ({"wall": 1200}, "wall"), ({"diameter": 100}, "diameter"), ({"shell": 0}, "shell"),
    ({"bottom": "round"}, "bottom"), ({"bottom": "cone", "cone": 5}, "cone"), ({"bottom": "cone", "cone": 60, "outlet": 2100}, "outlet"),
    ({"support": None}, "stand"), ({"support": {"kind": "saddles", "height": 1500}}, "lying"), ({"support": {"kind": "legs", "count": 4, "height": 100}}, "height"),
    ({"support": {"kind": "legs", "count": 2, "height": 800}}, "3"), ({"lying": True}, "saddles"),
    ({"nozzles": [{"name": "N1", "size": "DN100", "on": "shell", "at": 20}]}, "N1"), ({"nozzles": [{"name": "N1", "size": "DN100", "on": "top", "off": 980}]}, "N1"),
    ({"nozzles": [{"name": "N1", "size": "DN100", "on": "shell", "at": 500}, {"name": "N2", "size": "DN100", "on": "shell", "at": 600}]}, "N1 and N2"),
    ({"nozzles": [{"name": "N1", "size": "DN100", "on": "shell", "at": 500, "out": 30}]}, "N1"),
])
def test_what_can_t_be_made_is_refused(change, said):
    with pytest.raises(ValueError, match=said):
        made(**change)


def test_a_nozzle_can_have_another_flange_than_the_rest():
    job = {"diameter_mm": 1400, "shell_mm": 2600, "wall_mm": 10, "bottom": "dished", "top": "dished", "support": {"legs": 4, "height_mm": 800}, "flange": "PN40", "nozzles": [
        {"name": "N1", "size": "DN100", "on": "shell", "at_mm": 400, "angle_deg": 0, "flange": "CLASS300"}, {"name": "N2", "size": "DN80", "on": "shell", "at_mm": 1500, "angle_deg": 0}]}
    assert [n["standard"] for n in vs.layout(**vs.read(lambda v: v, job))["nozzles"]] == ["CLASS300", "PN40"]
