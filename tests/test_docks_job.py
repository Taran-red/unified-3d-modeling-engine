"""What check_job says of loading docks before anything runs."""
import pytest

from test_gates_job import DOOR, WALL
from test_pits_job import said

FLOOR = {"op": "slab", "name": "Floor", "container": "$g", "outline_mm": [[0, -300], [12000, -300], [12000, 9000], [0, 9000]], "depth_mm": 200, "as": "deck"}
DOCK = {"op": "loading_dock", "name": "Dock 1", "door": "$gate", "floor": "$deck", "yard_mm": 1200}


def dock(**f):
    return said(FLOOR, WALL, {**DOOR, "as": "gate"}, {k: v for k, v in {**DOCK, **f}.items() if v is not None})


def test_docks_that_work_are_fine():
    assert dock() == "" and dock(door={"query": 'IfcDoor, Name="Gate"'}, bumpers=False) == ""
    assert dock(width_mm=2200, length_mm=3000, pit_depth_mm=700, wall_mm=250, base_mm=150, bumpers={"size_mm": [250, 600], "out_mm": 120}, material="C30/37",
                canopy={"out_mm": 3000, "clear_mm": 5000, "width_mm": 4500, "thickness_mm": 200}) == ""


@pytest.mark.parametrize("change,words", [
    ({"yard_mm": 700}, "no deeper"), ({"yard_mm": 0}, "yard_mm"), ({"width_mm": 0}, "width"), ({"pit_depth_mm": 100}, "deeper than the leveller"), ({"wall_mm": -5}, "wall thickness"),
    ({"bumpers": {"size_mm": [0, 500], "out_mm": 100}}, "bumpers"), ({"canopy": {"out_mm": 0, "clear_mm": 4700}}, "canopy"), ({"canopy": {"out_mm": 3000, "clear_mm": 1000}}, "canopy"),
    ({"yard_mm": None}, "yard_mm"), ({"floor": None}, "floor")])
def test_what_cant_be_built_is_refused_with_the_reason(change, words):
    assert words in dock(**change)
