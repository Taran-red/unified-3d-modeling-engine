"""PCF files as an output of a job: which files it promises, and what is refused before a run."""
import copy
import json
import pathlib

import pytest

from unified_3d_modeling_engine import schema, supervisor

ROOT = pathlib.Path(__file__).parents[1]


@pytest.fixture
def plant():
    job = json.loads((ROOT / "jobs/examples/demo-pipe-instruments-r1.json").read_text(encoding="utf-8"))
    job["outputs"]["pcf"] = True
    for d in job.get("dependencies", {}).values():
        if "path" in d:
            d["path"] = str((ROOT / "jobs/examples" / d["path"]).resolve())
    return job


def checked(job):
    return schema.prepare(copy.deepcopy(job))


def test_every_line_and_the_bypass_of_its_station_has_a_file(plant):
    ready, problems = checked(plant)
    assert not problems
    names = [n for n in supervisor.declared_outputs(ready) if n.endswith(".pcf")]
    assert {"Suction.pcf", "Feed.pcf"} < set(names) and len(names) == sum(f["op"] == "pipe" for f in ready["features"]) > 2


def test_two_lines_that_would_share_a_file_are_refused(plant):
    pipes = [f for f in plant["features"] if f["op"] == "pipe"]
    pipes[0]["name"], pipes[1]["name"] = "P/1", "p 1"
    assert any("P-1.pcf" in p and "outputs.pcf" in p for p in checked(plant)[1])


def test_a_job_without_pipes_is_refused():
    job = json.loads((ROOT / "jobs/examples/demo-column-r2.json").read_text(encoding="utf-8"))
    job["outputs"]["pcf"] = True
    assert any("outputs.pcf" in p for p in checked(job)[1])
