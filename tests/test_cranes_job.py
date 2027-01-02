"""overhead_crane in a job: what check_job says of one, without Blender."""
import copy

import pytest

from unified_3d_modeling_engine import schema

CRANE = {"op": "overhead_crane", "name": "CR-1", "container": "$g", "start_mm": [0, 9000], "end_mm": [24000, 9000], "span_mm": 15000, "rail_top_mm": 6000, "runway": "HEB300",
         "supports_mm": [0, 6000, 12000, 18000, 24000]}


def said(**changes):
    step = {k: v for k, v in {**copy.deepcopy(CRANE), **changes}.items() if v is not None}
    job = {"schema_version": 1, "job_id": "cranes", "document_type": "ifc_new", "units": "mm", "parameters": {"rail": 6200}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, step], "validation": {}, "outputs": {"model": "cranes.ifc"}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("changes", [{}, {"rail_top_mm": {"param": "rail"}}, {"girders": 2, "girder_mm": [400, 900], "wheelbase_mm": 3000}, {"bracket": {"profile": "HEB200", "face_mm": 400}, "material": "S355"},
                                     {"hook_top_mm": 4500, "hook_at_mm": 2000, "at_mm": 6000, "approach_mm": [900, 1200], "capacity_t": 5, "as": "cr"},
                                     {"runway": {"shape": "i", "depth_mm": 400, "width_mm": 300, "web_mm": 12, "flange_mm": 20}}])
def test_a_crane_that_can_be_built(changes):
    assert said(**changes) == ""


@pytest.mark.parametrize("changes, says", [
    ({"span_mm": 900}, "span"), ({"end_mm": [1000, 9000]}, "runway"), ({"supports_mm": [0]}, "supports_mm"), ({"supports_mm": [0, 30000]}, "24000"), ({"runway": "HEB333"}, "HEB333"),
    ({"bracket": {"profile": "HEB200", "face_mm": 120}}, "column"), ({"hook_top_mm": 7000}, "hook"), ({"girders": 3}, "3"), ({"at_mm": 100}, "stop"), ({"rail_top_mm": None}, "rail_top_mm"),
    ({"bracket": {"profile": "HEB200"}}, "face_mm")])
def test_what_does_not_work_is_said_before_the_run(changes, says):
    assert says in said(**changes)
