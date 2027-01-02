"""conveyor in a job: what check_job says of one, without Blender."""
import copy

import pytest

from unified_3d_modeling_engine import schema

CONVEYOR = {"op": "conveyor", "name": "CV-1", "container": "$g", "kind": "belt", "start_mm": [1000, 2000], "end_mm": [9000, 2000], "top_mm": 800, "width_mm": 600,
            "load": {"length_mm": 600, "width_mm": 400, "height_mm": 400}}


def said(**changes):
    step = {k: v for k, v in {**copy.deepcopy(CONVEYOR), **changes}.items() if v is not None}
    job = {"schema_version": 1, "job_id": "conveyors", "document_type": "ifc_new", "units": "mm", "parameters": {"high": 900}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, step], "validation": {}, "outputs": {"model": "conveyors.ifc"}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("changes", [{}, {"top_mm": {"param": "high"}}, {"end_top_mm": 3000, "surface": "rough"}, {"kind": "roller", "roller_mm": 60, "pitch_mm": 150, "end_top_mm": 700, "drive": "none"},
                                     {"support_mm": 1500, "drive": "start", "material": "S235", "as": "cv"}])
def test_a_conveyor_that_can_be_built(changes):
    assert said(**changes) == ""


@pytest.mark.parametrize("changes, says", [
    ({"end_top_mm": 4000}, "16"), ({"kind": "roller", "end_top_mm": 900}, "climb"), ({"kind": "chain"}, "chain"), ({"width_mm": 300}, "400"), ({"top_mm": 200}, "too low"), ({"end_mm": [1500, 2000]}, "short"),
    ({"kind": "roller", "pitch_mm": 300}, "three"), ({"load": None}, "load"), ({"surface": "rough", "kind": "roller"}, "surface"), ({"pitch_mm": 100}, "pitch_mm")])
def test_what_does_not_work_is_said_before_the_run(changes, says):
    assert says in said(**changes)
