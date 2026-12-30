"""equipment in a job: what check_job says of one, without Blender."""
import copy
import json
from pathlib import Path

import pytest

from unified_3d_modeling_engine import schema

PUMP = {"pump": {"suction": "DN100", "discharge": "DN80", "shaft_mm": 400, "suction_face_mm": 250, "discharge_face_mm": 350, "base_mm": [1400, 550, 120], "motor_mm": [320, 480]}}
UNIT = {"exchanger": {"shell_mm": 600, "length_mm": 3000, "centre_mm": 1100, "channel_mm": 500, "shell_in": "DN150", "shell_out": "DN100", "tube_in": "DN100", "tube_out": "DN100", "face_mm": 550}}
RELIEF = {"relief": {"orifice": "H", "set_barg": 10}}
OWN = {"relief": {"inlet": "DN50", "outlet": "DN80", "centre_mm": 150, "outlet_mm": 160, "height_mm": 600, "inlet_flange": "PN40", "outlet_flange": "PN16"}}
SHAPES = {"kind": "filter", "shapes": [{"cylinder_mm": [700, 1200], "at_mm": [0, 0, 0]}], "nozzles": [{"name": "In", "size": "DN80", "at_mm": [-600, 0, 800], "facing": "-x"}]}


def said(what, **changes):
    job = {"schema_version": 1, "job_id": "machines", "document_type": "ifc_new", "units": "mm", "parameters": {"shaft": 400}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]},
                        {"op": "equipment", "name": "X-1", "container": "$g", "at_mm": [0, 0], **copy.deepcopy(what), **changes}],
           "validation": {}, "outputs": {"model": "machine.ifc"}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("what", [PUMP, UNIT, SHAPES, RELIEF, OWN, {"pump": {**PUMP["pump"], "shaft_mm": {"param": "shaft"}, "casing_mm": 350}, "direction_deg": 90, "base_mm": 100, "flange": "PN40", "material": "Cast iron", "as": "p"}])
def test_equipment_that_can_be_built(what):
    assert said(what) == ""


@pytest.mark.parametrize("what, says", [
    ({"pump": {**PUMP["pump"], "shaft_mm": 200}}, "motor"), ({"pump": {**PUMP["pump"], "suction": "DN110"}}, "DN110"), ({"exchanger": {**UNIT["exchanger"], "length_mm": 700}}, "too short"),
    ({**SHAPES, "nozzles": [{"name": "In", "size": "DN80", "at_mm": [-600, 340, 800], "facing": "-x"}]}, "beside the body"), ({**SHAPES, "shapes": [{"cylinder_mm": [700, 1200], "at_mm": [0, 0, 100]}]}, "floor"),
    ({"relief": {"orifice": "H", "inlet_flange": "PN16"}}, "CLASS"), ({"relief": {"orifice": "H", "centre_mm": 100}}, "orifice"), ({"relief": {"inlet": "DN50"}}, "outlet"), ({**RELIEF, "flange": "PN16"}, "inlet_flange"),
    ({}, "equipment"), ({**PUMP, **UNIT}, "features/1"), ({**PUMP, "nozzles": SHAPES["nozzles"]}, "features/1")])
def test_what_can_t_be_built_is_said_before_the_run(what, says):
    assert says in said(what)


def test_the_distillation_example_needs_no_step_file():
    job = json.loads((Path(__file__).resolve().parent.parent / "jobs/examples/demo-distillation-r1.json").read_text(encoding="utf-8"))
    assert schema.prepare(job)[1] == [] and job["dependencies"] == {}
    assert sorted(f["name"] for f in job["features"] if f["op"] in ("vessel", "equipment")) == ["C-101", "E-101", "P-101", "P-102", "V-101"]
