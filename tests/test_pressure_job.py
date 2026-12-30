"""Flow on a pipe in a job: what check_job says of it, and the list it promises. Without Blender."""
import copy

import pytest

from unified_3d_modeling_engine import schema, supervisor

FLOW = {"m3_h": 30, "density_kg_m3": 998, "viscosity_mpa_s": 1.0}
PIPE = {"op": "pipe", "name": "P-1", "container": "$g", "size": "DN80", "from": {"at_mm": [0, 0, 1500], "facing": "-x"}, "to": {"at_mm": [9000, 0, 1500], "facing": "+x"}}
VALVE = {"name": "FV-1", "kind": "control", "near_mm": [4000, 0, 1500]}
STATION = {"name": "FV-1", "near_mm": [4500, 0, 1500], "along": "+x", "bypass": "+y"}


def prepared(**pipe):
    return schema.prepare({"schema_version": 1, "job_id": "flow", "document_type": "ifc_new", "units": "mm", "parameters": {}, "dependencies": {},
                           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, {**copy.deepcopy(PIPE), **pipe}],
                           "validation": {}, "outputs": {"model": "g.ifc"}})


def test_a_flow_brings_the_list():
    job, problems = prepared(flow={**FLOW, "roughness_mm": 0.1, "max_drop_bar": 0.5, "max_velocity_m_s": 3})
    assert not problems and "pressure_drop.csv" in supervisor.declared_outputs(job)
    assert "pressure_drop.csv" not in supervisor.declared_outputs(prepared()[0])


@pytest.mark.parametrize("more", [{"valves": [{**VALVE, "kv": 40}]}, {"stations": [{**STATION, "kv": 40}]}])
def test_a_control_valve_with_its_kv_will_do(more):
    job, problems = prepared(flow=FLOW, **more)
    assert not problems and next(v for v in job["features"][1]["valves"] if v["name"] == "FV-1")["kv"] == 40


@pytest.mark.parametrize("more, says", [({"valves": [VALVE]}, "FV-1.*kv"), ({"stations": [STATION]}, "FV-1.*kv"), ({"flow": {"m3_h": 30}}, "density"), ({"flow": {**FLOW, "m3_h": 0}}, "m3_h"),
                                        ({"flow": {**FLOW, "density_kg_m3": 1.2}}, "density_kg_m3"), ({"valves": [{**VALVE, "kv": 0}]}, "kv"), ({"flow": {**FLOW, "roughness_mm": 9}}, "roughness_mm")])
def test_what_cannot_be_worked_out_is_said_before_the_run(more, says):
    import re
    assert re.search(says, " ".join(prepared(**{"flow": FLOW, **more})[1]))
