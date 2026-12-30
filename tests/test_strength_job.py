"""strength in a job: what check_job says of it, and the lists it promises. Without Blender."""
import copy
import json
import re

import pytest

from test_dwg import ROOT
from unified_3d_modeling_engine import schema, supervisor

CASE = {"name": "Snow", "joints": "pinned", "yield_mpa": 355, "loads": [{"on": ["B*"], "kn_m": [0, 0, -12]}]}


def prepared(*cases, features=None):
    j = json.loads((ROOT / "jobs/examples/demo-frame-r2.json").read_text(encoding="utf-8"))
    j["strength"] = copy.deepcopy(list(cases))
    j["features"] = j["features"] if features is None else j["features"][:features]
    return schema.prepare(j)


def test_a_case_brings_both_lists():
    job, problems = prepared({**CASE, "feet": "fixed", "pinned": ["B1"], "supports": [{"on": ["B2"], "end": "both", "kind": "sliding"}], "max_deflection_ratio": 250})
    assert not problems and {"strength.csv", "support_loads.csv"} <= set(supervisor.declared_outputs(job))


@pytest.mark.parametrize("cases, says", [([{k: v for k, v in CASE.items() if k != "joints"}], "joints"), ([CASE, CASE], "Snow"), ([{**CASE, "loads": [{"on": ["B1"]}]}], "loads"),
                                         ([{**CASE, "loads": [{"on": ["B1"], "kn": [0, 0, -1], "kn_m": [0, 0, -1]}]}], "loads"), ([{**CASE, "yield_mpa": 20}], "yield_mpa")])
def test_what_is_wrong_is_said_before_the_run(cases, says):
    assert re.search(says, " ".join(prepared(*cases)[1]))


def test_a_job_without_steel_has_nothing_to_check():
    assert "strength" in " ".join(prepared(CASE, features=1)[1])
