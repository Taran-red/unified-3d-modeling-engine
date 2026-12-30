"""vessel in a job: what check_job says of one, without Blender."""
import copy

import pytest

from unified_3d_modeling_engine import schema

VESSEL = {"op": "vessel", "name": "V-1", "kind": "vessel", "container": "$g", "at_mm": [1000, 2000], "diameter_mm": 1800, "shell_mm": 3000, "wall_mm": 8, "bottom": "dished", "top": "dished",
          "support": {"legs": 4, "height_mm": 900}, "nozzles": [{"name": "N1", "size": "DN100", "on": "shell", "at_mm": 2500, "angle_deg": 0}]}


def said(**changes):
    job = {"schema_version": 1, "job_id": "vessels", "document_type": "ifc_new", "units": "mm", "parameters": {"wide": 1800}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]},
                        {k: v for k, v in {**copy.deepcopy(VESSEL), **changes}.items() if v is not None}],
           "validation": {}, "outputs": {"model": "vessel.ifc"}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("changes", [
    {}, {"diameter_mm": {"param": "wide"}}, {"holds_m3": 8, "direction_deg": 30, "base_mm": 100, "flange": "CLASS150", "material": "S235", "as": "v"},
    {"kind": "silo", "bottom": "cone", "cone_deg": 60, "outlet_mm": 300, "top": "cone", "top_cone_deg": 20, "support": {"skirt": True, "height_mm": 2500}},
    {"kind": "tank", "bottom": "flat", "top": "open", "support": None, "nozzles": None},
    {"bottom": "elliptical", "top": "elliptical", "support": {"saddles": True, "height_mm": 1500}}])
def test_a_vessel_that_can_be_built(changes):
    assert said(**changes) == ""


@pytest.mark.parametrize("changes, says", [
    ({"diameter_mm": 100}, "is a pipe"), ({"wall_mm": 0}, "wall"), ({"support": None}, "give it legs or a skirt"), ({"support": {"legs": 4, "height_mm": 300}}, "height"),
    ({"holds_m3": 20}, "holds 8.6"), ({"nozzles": [{"name": "N1", "size": "DN100", "on": "shell", "at_mm": 3050}]}, "N1"), ({"bottom": "round"}, "round"),
    ({"support": {"legs": 4, "skirt": True, "height_mm": 900}}, "support"), ({"nozzles": [{"name": "N1", "size": "DN110", "on": "top"}]}, "DN110")])
def test_what_can_t_be_built_is_said_before_the_run(changes, says):
    assert says in said(**changes)
