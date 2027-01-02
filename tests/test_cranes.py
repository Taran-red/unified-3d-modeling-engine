"""blender/cranes.py: an overhead crane and its runway worked out from sizes. Plain numbers."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import cranes  # noqa: E402

RUNWAY = {"name": "HEB300", "shape": "i", "depth": 300.0, "width": 300.0, "web": 11.0, "flange": 19.0, "radius": 27.0}
BRACKET = {"name": "HEB200", "shape": "i", "depth": 200.0, "width": 200.0, "web": 9.0, "flange": 15.0, "radius": 18.0}
CRANE = {"length": 30000.0, "span": 16000.0, "rail_top": 6000.0, "runway": RUNWAY, "supports": [0, 6000, 12000, 18000, 24000, 30000]}


def made(**changes):
    return cranes.layout(**{**CRANE, **changes})


def test_runway_beams_go_from_support_to_support():
    r = made()
    beams = [p for p in r["parts"] if p["kind"] == "runway"]
    assert len(beams) == 10
    assert {(p["start"], p["end"]) for p in beams} == {(a, a + 6000) for a in range(0, 30000, 6000)}
    assert {p["y"] for p in beams} == {-8000, 8000}
    assert {p["top"] for p in beams} == {6000 - cranes.RAIL[1]}


def test_rails_lie_on_the_beams_between_the_stops():
    r = made()
    rails, stops = ([p for p in r["parts"] if p["kind"] == k] for k in ("rail", "stop"))
    assert len(rails) == 2 and len(stops) == 4
    assert all(p["hi"][2] == 6000 and p["lo"][2] == 6000 - cranes.RAIL[1] for p in rails)
    assert all(s["hi"][0] <= rails[0]["lo"][0] or s["lo"][0] >= rails[0]["hi"][0] for s in stops)
    assert min(s["hi"][2] for s in stops) > 6000


def test_wheels_stand_on_the_rails_and_the_girder_on_the_end_carriages():
    r = made()
    wheels, carriages, girders = ([p for p in r["parts"] if p["kind"] == k] for k in ("wheel", "carriage", "girder"))
    assert len(wheels) == 4 and len(carriages) == 2 and len(girders) == 1
    assert all(w["at"][2] - w["diameter"] / 2 == 6000 and abs(w["at"][1]) == 8000 for w in wheels)
    assert girders[0]["lo"][2] == carriages[0]["hi"][2]
    assert carriages[0]["lo"][2] > 6000


def test_one_girder_carries_its_hoist_under_it_two_on_top():
    one, two = made(), made(girders=2)
    hoist = lambda r: next(p for p in r["parts"] if p["kind"] == "hoist")  # noqa: E731
    girder = lambda r: next(p for p in r["parts"] if p["kind"] == "girder")  # noqa: E731
    assert hoist(one)["hi"][2] == girder(one)["lo"][2]
    assert hoist(two)["lo"][2] == girder(two)["hi"][2]
    assert len([p for p in two["parts"] if p["kind"] == "girder"]) == 2
    assert two["top"] == hoist(two)["hi"][2] and one["top"] == girder(one)["hi"][2]


def test_brackets_reach_from_the_columns_under_the_beams():
    r = made(bracket=BRACKET, face=500.0)
    brackets = [p for p in r["parts"] if p["kind"] == "bracket"]
    assert len(brackets) == 12
    assert {p["top"] for p in brackets} == {6000 - cranes.RAIL[1] - 300}
    assert all(abs(p["start"][1]) == 8500 and abs(p["end"][1]) == 8000 - 150 for p in brackets)


def test_what_the_hook_reaches_and_what_has_to_stay_free():
    r = made(hook_top=5000.0, approach=(900.0, 1100.0))
    (x0, y0), (x1, y1) = r["hook"]
    assert (y0, y1) == (-8000 + 1100, 8000 - 900)
    half = r["carriage"] / 2
    assert x0 == cranes.STOP[0] + half and x1 == 30000 - x0
    lo, hi = r["sweep"]
    assert lo[2] == 6000 and hi[2] == r["top"] + 76.2
    assert hi[1] == -lo[1] == 8000 + r["beside"] + 50.8


@pytest.mark.parametrize("changes, says", [
    ({"span": 900.0}, "span"), ({"length": 2000.0}, "runway"), ({"supports": [0]}, "two supports"), ({"supports": [0, 9000, 6000, 30000]}, "in order"),
    ({"supports": [0, 31000]}, "30000"), ({"at": 200.0}, "stop"), ({"at": 29900.0}, "stop"), ({"girders": 3}, "1 or 2"), ({"hook_top": 7000.0}, "hook"),
    ({"hook_top": 300.0}, "hook"), ({"approach": (9000.0, 8000.0)}, "hook"), ({"bracket": BRACKET, "face": 140.0}, "column"), ({"length": 4200.0, "supports": [0, 4200], "span": 30000.0}, "too short for its bridge"), ({"hook_at": 7900.0}, "hook"),
    ({"bracket": BRACKET}, "face_mm"), ({"rail_top": 300.0}, "rail"), ({"runway": {"name": "Pipe", "shape": "pipe", "depth": 300, "width": 300, "wall": 10}}, "I section")])
def test_what_cannot_work_is_refused(changes, says):
    with pytest.raises(ValueError, match=says):
        made(**changes)


@pytest.mark.parametrize("seed", range(20))
def test_random_cranes_hang_together(seed):
    r = random.Random(9000 + seed)
    bays, bay = r.randrange(2, 9), r.randrange(4000, 9000, 50)
    got = made(length=float(bays * bay), supports=[i * bay for i in range(bays + 1)], span=float(r.randrange(4000, 32000, 50)), rail_top=float(r.randrange(3500, 14000, 50)),
               girders=r.choice([1, 2]))
    boxes = [p for p in got["parts"] if "lo" in p]
    assert all(a < b for p in boxes for a, b in zip(p["lo"], p["hi"]))
    lo, hi = got["sweep"]
    for p in boxes:
        if p["kind"] in ("carriage", "girder", "hoist"):
            assert p["lo"][0] >= lo[0] - 1e-6 and p["hi"][0] <= hi[0] + 1e-6 and p["hi"][2] <= hi[2] and abs(p["lo"][1]) <= hi[1] and abs(p["hi"][1]) <= hi[1]
    solid = [p for p in boxes if p["kind"] != "rail"]
    for i, a in enumerate(solid):  # parts touch, they don't run into each other
        for b in solid[:i]:
            assert not all(a["lo"][k] < b["hi"][k] - 1e-6 and b["lo"][k] < a["hi"][k] - 1e-6 for k in range(3)), (a, b)
