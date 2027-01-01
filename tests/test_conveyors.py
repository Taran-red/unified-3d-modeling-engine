"""A conveyor from its sizes: blender/conveyors.py, pure numbers."""
import math
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))

import conveyors  # noqa: E402

BELT = {"kind": "belt", "length": 10000, "tops": (800, 800), "width": 600, "load": (600, 400, 400)}


def made(**changes):
    return conveyors.layout(**{**BELT, **changes})


def test_a_level_belt():
    r = made()
    assert r["angle"] == 0 and r["long"] == 10000 and r["rollers"] == []
    assert [leg["x"] for leg in r["legs"]] == [200, 2600, 5000, 7400, 9800]
    assert {round(leg["height"]) for leg in r["legs"]} == {800 - conveyors.PROUD - conveyors.FRAME[1]}
    assert r["outer"] == 600 + 2 * conveyors.FRAME[0]


def test_a_rising_belt():
    r = made(tops=(800, 3000), surface="rough")
    assert r["angle"] == pytest.approx(math.degrees(math.atan2(2200, 10000))) and r["long"] == pytest.approx(math.hypot(10000, 2200))
    heights = [leg["height"] for leg in r["legs"]]
    assert heights == sorted(heights) and heights[-1] - heights[0] == pytest.approx(9600 * 0.22)


def test_three_rollers_are_under_every_load():
    r = made(kind="roller", load=(600, 400, 400))
    pitch = r["rollers"][1] - r["rollers"][0]
    assert pitch <= 200 and r["pitch"] == pytest.approx(pitch) and r["rollers"][0] > 0 and r["rollers"][-1] < 10000


@pytest.mark.parametrize("seed", range(40))
def test_no_place_of_a_random_load_has_fewer_than_three_rollers(seed):
    r = random.Random(400 + seed)
    long = r.randrange(300, 1300, 10)
    c = made(kind="roller", length=r.randrange(1500, 30000, 10), load=(long, 400, 300), roller=r.choice([50, 60, 80]))
    for _ in range(50):
        at = r.uniform(c["rollers"][0], c["rollers"][-1] - long)
        assert sum(at - 1e-6 <= x <= at + long + 1e-6 for x in c["rollers"]) >= 3


@pytest.mark.parametrize("changes, says", [
    ({"tops": (800, 4000)}, "17.7.*16"), ({"tops": (800, 7000), "surface": "rough"}, "30"), ({"kind": "roller", "tops": (800, 900)}, "rollers.*rise"), ({"kind": "roller", "tops": (1800, 800)}, "5"),
    ({"kind": "chain"}, "chain"), ({"surface": "wet"}, "wet"), ({"width": 350}, "400.*wide"), ({"tops": (260, 260)}, "too low"), ({"kind": "roller", "load": (140, 100, 100)}, "rollers"),
    ({"length": 500}, "short"), ({"support": 0}, "support"), ({"drive": "side"}, "side"), ({"kind": "roller", "pitch": 250}, "three")])
def test_what_does_not_work_is_refused(changes, says):
    with pytest.raises(ValueError, match=says):
        made(**changes)


def test_the_motor_hangs_under_the_frame_at_its_end():
    assert made(drive="start")["motor"]["x"] < 1000 and made(drive="end")["motor"]["x"] > 9000 and made(drive="none")["motor"] is None
    with pytest.raises(ValueError, match="motor"):
        made(tops=(440, 440))
