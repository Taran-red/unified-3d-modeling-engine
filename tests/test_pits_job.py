"""What check_job says of pit and bund steps before anything runs."""
import copy

from test_halls_job import JOB

from unified_3d_modeling_engine import schema

SLAB = {"op": "slab", "name": "Floor", "container": "$g", "outline_mm": [[0, 0], [30000, 0], [30000, 24000], [0, 24000]], "depth_mm": 200, "as": "floor"}
PIT = {"op": "pit", "name": "Pit", "floor": "$floor", "at_mm": {"grid": "B/1"}, "size_mm": [3000, 2000], "depth_mm": 1500, "wall_mm": 250, "base_mm": 300, "material": "C30/37", "as": "p"}
TRENCH = {"op": "pit", "name": "Drain", "floor": "$floor", "start_mm": [2000, 2000], "end_mm": [20000, 2000], "width_mm": 400, "depth_mm": 600}
BUND = {"op": "bund", "name": "Bund", "floor": "$floor", "at_mm": [20000, 15000], "size_mm": [6000, 4000], "height_mm": 900, "holds_m3": 20}


def said(*features):
    job = copy.deepcopy(JOB)
    job["features"] += [copy.deepcopy(f) for f in (SLAB, *features)]
    return " ".join(schema.prepare(job)[1])


def without(f, *keys):
    return {k: v for k, v in f.items() if k not in keys}


def test_pits_trenches_and_bunds_that_work_are_fine():
    assert said(PIT, TRENCH, BUND) == "" and said({**PIT, "direction_deg": 30}, {**BUND, "direction_deg": 30, "wall_mm": 150}) == ""
    assert said({**without(PIT, "floor"), "container": "$g", "top_mm": -300}, {**without(BUND, "floor"), "container": "$g"}) == ""


def test_a_pit_is_a_pit_or_a_trench():
    assert "either" in said({**PIT, "start_mm": [0, 0], "end_mm": [5000, 0]}) and "either" in said(without(PIT, "size_mm")) and "either" in said({**TRENCH, "direction_deg": 30})


def test_it_is_in_a_floor_or_in_a_storey():
    for f in (PIT, BUND):
        assert "either floor" in said({**f, "container": "$g"}) and "either floor" in said(without(f, "floor")) and "top_mm" in said({**f, "top_mm": 100})


def test_what_cant_be_built_is_refused_with_the_reason():
    assert "depth has to be more than 0" in said({**PIT, "depth_mm": 0}) and "wall thickness" in said({**TRENCH, "wall_mm": -5}) and "length" in said({**TRENCH, "end_mm": [2000, 2000]})
    assert "height has to be more than 0" in said({**BUND, "height_mm": 0})
    assert "21.6 m3" in said({**BUND, "holds_m3": 25}) and "before anything stands in it" in said({**BUND, "holds_m3": 25})
