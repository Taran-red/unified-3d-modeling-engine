"""An assembly as a job: checked, put together, measured and published by the supervisor, without Blender."""
import copy
import csv
import json

import pytest

from unified_3d_modeling_engine import state, supervisor, warm
from unified_3d_modeling_engine.state import ROOT

UNIT = json.loads((ROOT / "jobs/examples/demo-bearing-unit-r1.json").read_text(encoding="utf-8"))
HOUSING = json.loads((ROOT / "jobs/examples/demo-bearing-housing-r1.json").read_text(encoding="utf-8"))
del HOUSING["outputs"]["drawing"]


@pytest.fixture
def runs(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "RUNS", tmp_path / "runs")
    for what, name in ((warm, "pool"), (warm, "prepare"), (supervisor.hostmod, "probe")):
        monkeypatch.setattr(what, name, lambda *a: pytest.fail("an assembly needs no Blender"))
    return tmp_path / "runs"


def test_the_bearing_unit_is_made_checked_and_published_without_blender(runs):
    out = supervisor.run_job(copy.deepcopy(UNIT))
    assert out["status"] == "verified", out
    assert {"items", "parts", "mates", "clashes", "threads", "asked", "drawing", "drawing_picture", "drawing_dxf"} <= set(out["checks_passed"])
    assert {"bearing-unit.step", "parts.csv", "preview.png", "evidence.json", "drawings.pdf", "drawings.png"} <= set(out["files"])
    assert (runs / UNIT["job_id"] / "verified" / "drawing-assembly.dxf").is_file()
    assert out["measured"]["items"] == 25 and 8 < out["measured"]["mass_kg"] < 10
    assert supervisor.run_job(copy.deepcopy(UNIT))["cache_hit"]


def test_a_verified_part_goes_in_with_its_material(runs):
    assert supervisor.run_job(copy.deepcopy(HOUSING))["status"] == "verified"
    job = {"schema_version": 1, "job_id": "t-two-r1", "document_type": "assembly", "units": "mm", "description": "A housing and a bearing", "assembly": {"name": "Two"},
           "dependencies": {"housing": {"kind": "step", "job": HOUSING["job_id"]}},
           "parts": {"Housing": {"from": "housing"}, "Bearing": {"standard": "6208"}},
           "steps": [{"op": "place", "name": "Housing", "of": "Housing"},
                     {"op": "mate", "name": "Bearing", "of": "Bearing", "mates": [{"axis": {"along": "z"}, "in_line_with": {"item": "Housing", "axis": {"along": "z"}}},
                                                                                {"face": {"z": 0}, "against": {"item": "Housing", "face": {"z": 22}}}]}],
           "outputs": {"model": "two.step"}}
    out = supervisor.run_job(job)
    assert out["status"] == "verified", out
    row = next(r for r in csv.DictReader(open(out["files"]["parts.csv"], encoding="utf-8")) if r["Part"] == "Housing")
    assert row["Material"] == HOUSING["part"]["material"]["name"] and row["Number"] == HOUSING["part"].get("number", "") and float(row["All kg"]) > 1


def test_what_the_maker_cannot_do_comes_back_in_words(runs):
    job = copy.deepcopy(UNIT)
    del job["outputs"]["drawing"]
    job["steps"][6]["holes"]["count"] = 6
    out = supervisor.run_job(job)
    assert out["status"] == "failed" and "Cover has 4 round holes of 6.6 along z, the job says 6" in out["failure"]


def test_the_drive_set_is_made_checked_and_drawn(runs):
    job = json.loads((ROOT / "jobs/examples/demo-drive-set-r1.json").read_text(encoding="utf-8"))
    out = supervisor.run_job(job)
    assert out["status"] == "verified", out
    rows = list(csv.DictReader(open(out["files"]["parts.csv"], encoding="utf-8")))
    assert out["measured"]["items"] == 22 == sum(int(r["Qty"]) for r in rows) and len(rows) == 10


def test_an_assembly_goes_out_for_a_browser_and_for_printing(runs):
    job = copy.deepcopy(UNIT)
    job["outputs"] = {"model": "bearing-unit.step", "glb": True, "3mf": True}
    out = supervisor.run_job(job)
    assert out["status"] == "verified", out
    assert {"glb", "3mf"} <= set(out["checks_passed"]) and {"bearing-unit.glb", "bearing-unit.3mf"} <= set(out["files"])
    said = json.loads((runs / job["job_id"] / "verified" / "evidence.json").read_text(encoding="utf-8"))["checks"]
    assert said["glb"]["things"] == said["3mf"]["bodies"] == 25
