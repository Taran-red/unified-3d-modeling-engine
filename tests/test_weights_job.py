"""outputs.weights in a job: what check_job says of it, and the list it promises. Without Blender."""
import re

import pytest

from unified_3d_modeling_engine import schema, supervisor


def prepared(weights):
    return schema.prepare({"schema_version": 1, "job_id": "w", "document_type": "ifc_new", "units": "mm", "parameters": {}, "dependencies": {},
                           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}],
                           "validation": {}, "outputs": {"model": "g.ifc", "weights": weights}})


@pytest.mark.parametrize("asked", [True, {"contents_kg_m3": 850, "materials": {"Sandwich panel": 120}, "items": {"P-101": 420, "E-101": {"empty_kg": 900, "full_kg": 1150}}}])
def test_the_list_is_promised(asked):
    job, problems = prepared(asked)
    assert not problems and "weights.csv" in supervisor.declared_outputs(job)


def test_no_list_unless_asked():
    job, problems = prepared(False)
    assert not problems and "weights.csv" not in supervisor.declared_outputs(job)


@pytest.mark.parametrize("asked, says", [({"items": {"P-101": -4}}, "P-101"), ({"items": {"P-101": {"full_kg": 100, "empty_kg": 200}}}, "P-101.*full"), ({"contents_kg_m3": 0}, "contents"),
                                         ({"items": {"P-101": {"full_kg": 100}}}, "P-101.*empty_kg"), ({"materials": {"S355": "heavy"}}, "S355"), ({"density": 7850}, "density"), ({}, "weights")])
def test_what_makes_no_sense_is_said_before_the_run(asked, says):
    assert re.search(says, " ".join(prepared(asked)[1]))


def test_both_files_go_along_into_the_frozen_copy():
    assert {"blender/weights.py", "blender/weightcheck.py"} <= set(supervisor.ENGINE)
