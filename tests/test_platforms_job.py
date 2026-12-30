"""platform in a job: what check_job says of one, without Blender."""
import copy

import pytest

from unified_3d_modeling_engine import schema

PLATFORM = {"op": "platform", "name": "PF-1", "container": "$g", "at_mm": [1000, 2000], "length_mm": 6000, "width_mm": 3000, "top_mm": 3000, "column": "HEB140", "beam": "IPE160",
            "joist": "IPE120", "ladders": [{"side": "end", "at_mm": 1500}]}


def said(**changes):
    job = {"schema_version": 1, "job_id": "platforms", "document_type": "ifc_new", "units": "mm", "parameters": {"high": 3000}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, {**copy.deepcopy(PLATFORM), **changes}],
           "validation": {}, "outputs": {"model": "platform.ifc"}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("changes", [{}, {"top_mm": {"param": "high"}}, {"base_mm": 200, "direction_deg": 30, "deck_mm": 40, "bay_mm": 3000, "span_mm": 5000, "joists_mm": 800, "railing_mm": 1200, "base_plate_mm": 0,
                                                              "material": "S235", "as": "pf"},
                                     {"ladders": [{"side": "left", "at_mm": 1500, "cage": True}], "openings": [{"side": "end", "at_mm": 1500, "width_mm": 1000}]}])
def test_a_platform_that_can_be_built(changes):
    assert said(**changes) == ""


@pytest.mark.parametrize("changes, says", [
    ({"width_mm": 400}, "too narrow to walk on"), ({"base_mm": 2700}, "too low"), ({"column": "HEB100"}, "flanges"), ({"ladders": [{"side": "end", "at_mm": 100}]}, "past the end"),
    ({"openings": [{"side": "end", "at_mm": 1600, "width_mm": 900}]}, "overlap"), ({"ladders": [{"side": "north", "at_mm": 1500}]}, "north"), ({"beam": "IPE161"}, "IPE161"),
    ({"deck_mm": 0}, "deck"), ({"joists_mm": 0}, "joists"), ({"bay_mm": 0}, "bay"), ({"span_mm": 0}, "span")])
def test_what_can_t_be_built_is_said_before_the_run(changes, says):
    assert says in said(**changes)
