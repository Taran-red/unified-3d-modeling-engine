"""duct and cable_tray in a job: what check_job says of them, without Blender."""
import copy

import pytest

from unified_3d_modeling_engine import schema

DUCT = {"op": "duct", "name": "D-1", "container": "$g", "path_mm": [[0, 0, 3000], [5000, 0, 3000], [5000, 4000, 3000]], "width_mm": 400, "height_mm": 200}
TRAY = {"op": "cable_tray", "name": "CT-1", "container": "$g", "path_mm": [[0, 0, 3000], [5000, 0, 3000], [5000, 4000, 3000]], "width_mm": 300}


def said(base, **changes):
    step = {k: v for k, v in {**copy.deepcopy(base), **changes}.items() if v is not None}
    job = {"schema_version": 1, "job_id": "ducts", "document_type": "ifc_new", "units": "mm", "parameters": {"high": 3000}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, step], "validation": {}, "outputs": {"model": "a.ifc"}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("base, changes", [
    (DUCT, {}), (DUCT, {"width_mm": None, "height_mm": None, "diameter_mm": 315}), (DUCT, {"hang_from_mm": 4000, "support_mm": 2000, "sheet_mm": 0.8, "radius_mm": 200, "material": "Galvanised steel", "as": "d"}),
    (DUCT, {"path_mm": [[0, 0, {"param": "high"}], [5000, 0, {"sum": [{"param": "high"}, 0]}]]}), (TRAY, {}), (TRAY, {"height_mm": 50, "rungs_mm": 250, "hang_from_mm": 3500})])
def test_what_can_be_built(base, changes):
    assert said(base, **changes) == ""


@pytest.mark.parametrize("base, changes, says", [
    (DUCT, {"path_mm": [[0, 0, 3000], [5000, 0, 3000], [1000, 0, 3000]]}, "turns back"), (DUCT, {"path_mm": [[0, 0, 3000], [300, 0, 3000], [300, 4000, 3000]]}, "bends need"),
    (DUCT, {"path_mm": [[0, 0, 3000]]}, "path_mm"), (DUCT, {"diameter_mm": 300}, "diameter_mm alone"), (DUCT, {"height_mm": None}, "needs width_mm and height_mm"), (DUCT, {"sheet_mm": 80}, "sheet_mm"),
    (DUCT, {"hang_from_mm": 3100}, "hang"), (DUCT, {"path_mm": [[0, 0, 3000], [3000, 0, 3000], [3000, 0, 500], [3000, 3000, 500]]}, "on its edge"), (DUCT, {"rungs_mm": 300}, "rungs_mm"),
    (TRAY, {"radius_mm": 20}, "radius_mm"), (TRAY, {"rungs_mm": 900}, "rungs_mm"), (TRAY, {"width_mm": None}, "width_mm"), (TRAY, {"sheet_mm": 2}, "sheet_mm")])
def test_what_does_not_work_is_said_before_the_run(base, changes, says):
    assert says in said(base, **changes)
