"""What check_job says of sectional, roller and sliding doors before anything runs."""
import copy

import pytest

from test_cladding_job import SKIN
from test_halls_job import JOB as HALL
from test_pits_job import said

from unified_3d_modeling_engine import schema

WALL = {"op": "wall", "name": "W", "container": "$g", "start_mm": [0, 0], "end_mm": [12000, 0], "thickness_mm": 200, "height_mm": 6000, "as": "w"}
DOOR = {"op": "opening", "name": "Gate", "host": "$w", "offset_mm": 4000, "width_mm": 3000, "height_mm": 3500, "fill": {"ifc_class": "IfcDoor", "kind": "sectional"}}


def door(**fill):
    return said(WALL, {**DOOR, "fill": {**DOOR["fill"], **fill}})


def test_doors_that_work_are_fine():
    assert door() == "" and door(lift_mm=800, headroom_mm=1200, side_room_mm=320, room_depth_mm=3600, opens_to="right", thickness_mm=42) == ""
    assert door(kind="roller") == "" and door(kind="sliding", slides_to="both") == "" and door(lift_mm=3500) == ""


@pytest.mark.parametrize("fill,words", [
    ({"operation_type": "SINGLE_SWING_LEFT"}, "either"), ({"ifc_class": "IfcWindow"}, "is for doors"), ({"kind": "roller", "lift_mm": 500}, "lift_mm is for sectional"),
    ({"kind": "sliding"}, "slides_to"), ({"slides_to": "start"}, "slides_to is for sliding"), ({"lift_mm": 800, "headroom_mm": 700}, "above the lift"),
    ({"headroom_mm": 0}, "headroom_mm has to be more than 0"), ({"lift_mm": -1}, "lift_mm")])
def test_what_makes_no_sense_is_refused_with_the_reason(fill, words):
    assert words in door(**fill)


def test_room_sizes_need_a_kind():
    assert "needs fill.kind" in said(WALL, {**DOOR, "fill": {"ifc_class": "IfcDoor", "headroom_mm": 400}})


def test_a_halls_doors_can_be_of_a_kind_and_open_inside():
    def hall(**fill):
        job = copy.deepcopy(HALL)
        skin = copy.deepcopy(SKIN)
        job["features"].insert(3, skin)
        skin["openings"] = [{"name": "Gate", "wall": "first_line", "offset_mm": 7000, "width_mm": 4000, "height_mm": 4000, "fill": {"ifc_class": "IfcDoor", **fill}}]
        return " ".join(schema.prepare(job)[1])
    assert hall(kind="sectional") == "" and hall(kind="sliding", slides_to="end") == ""
    assert "slides_to" in hall(kind="sliding") and "opens_to" in hall(kind="roller", opens_to="left")
