"""pallet_racking in a job: what check_job says of one, without Blender."""
import copy

import pytest

from unified_3d_modeling_engine import schema

RACKING = {"op": "pallet_racking", "name": "RK-1", "container": "$g", "at_mm": [1000, 2000], "rows": ["single", "double"], "bays": 6, "bay_mm": 2700, "aisle_mm": 2900,
           "levels_mm": [1700, 3400], "pallet": {"width_mm": 800, "depth_mm": 1200, "height_mm": 1450}}


def said(**changes):
    step = {k: v for k, v in {**copy.deepcopy(RACKING), **changes}.items() if v is not None}
    job = {"schema_version": 1, "job_id": "racking", "document_type": "ifc_new", "units": "mm", "parameters": {"aisle": 3000}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, step], "validation": {}, "outputs": {"model": "racking.ifc"}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("changes", [{}, {"aisle_mm": {"param": "aisle"}}, {"truck": "turret_man_up", "aisle_mm": 1700}, {"rows": ["single"], "aisle_mm": None},
                                     {"base_mm": 0, "direction_deg": 90, "per_bay": 2, "frame_depth_mm": 1000, "back_gap_mm": 300, "beam_mm": 110, "above_mm": 600, "floor": False, "lift_mm": 6000,
                                      "clear_above_mm": 900, "material": "S355", "as": "rk", "tunnels": [{"bay": 3, "height_mm": 3200}]}])
def test_racking_that_can_be_built(changes):
    assert said(**changes) == ""


@pytest.mark.parametrize("changes, says", [
    ({"levels_mm": [1600, 3300]}, "level 1"), ({"aisle_mm": 1500}, "aisle"), ({"aisle_mm": None}, "aisle_mm"), ({"per_bay": 4}, "4 pallets"), ({"bays": 2.5}, "whole number"), ({"per_bay": 1.5}, "whole number"),
    ({"tunnels": [{"bay": 9, "height_mm": 3200}]}, "bay 9"), ({"lift_mm": 3000}, "200"), ({"truck": "crane"}, "crane"), ({"rows": []}, "rows"), ({"clear_above_mm": 100}, "457")])
def test_what_does_not_work_is_said_before_the_run(changes, says):
    assert says in said(**changes)
