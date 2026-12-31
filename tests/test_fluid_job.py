"""A hydraulic or pneumatic diagram as a job: drawn, checked and published without Blender."""
import copy
import csv
import json
import sys

import pytest
from test_dwg import converter
from test_fluid_rules import JOB, random_circuit

from unified_3d_modeling_engine import dwg, mcp_server, schema, skill_index, state, supervisor, warm
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import check_fluid  # noqa: E402

CHECKS = {"symbols", "wiring", "words", "behaviour", "lists", "readable", "title_block", "sheet", "drawing_picture", "drawing_dxf"}
PRESS, AIR = [json.loads((ROOT / "jobs" / "examples" / f"{n}.json").read_text(encoding="utf-8")) for n in ("demo-press-hydraulics-r1", "demo-pick-and-place-air-r1")]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        folder = tmp_path_factory.mktemp("jobs") / "runs"
        mp.setattr(state, "RUNS", folder)
        for what, name in ((warm, "pool"), (warm, "prepare"), (supervisor.hostmod, "probe")):
            mp.setattr(what, name, lambda *a: pytest.fail("a circuit diagram needs no Blender"))
        yield folder


@pytest.mark.parametrize("job", [PRESS, AIR, random_circuit(901)], ids=["press", "air", "random"])
def test_a_circuit_is_drawn_checked_and_published(runs, job):
    assert schema.check(copy.deepcopy(job)) == []
    out = supervisor.run_job(copy.deepcopy(job))
    assert out["status"] == "verified", out
    assert set(out["checks_passed"]) == CHECKS
    assert {"components.csv", "axes.csv", "drawings.pdf", "drawings.png"} <= set(out["files"])
    names = {p.name for p in (runs / job["job_id"] / "verified").iterdir()}
    assert {"drawing-circuit-1.svg", "drawing-circuit-1.dxf", "drawing-components-1.dxf"} <= names
    tags = {r["Tag"] for r in csv.DictReader(open(out["files"]["components.csv"], encoding="utf-8"))}
    assert {"0P1", *(f"{n}A1" for n in range(1, len(job["axes"]) + 1))} <= tags


@pytest.mark.parametrize("file, old, new, check", [
    ("drawing-circuit-1.svg", ">H-201<", ">H-999<", "title_block"), ("drawing-circuit-1.dxf", "Turntable", "Turntabel", "drawing_dxf"), ("drawing-circuit-1.svg", ">1M1<", ">1M2<", "symbols")])
def test_what_is_changed_after_drawing_is_found(runs, tmp_path, file, old, new, check):
    src = runs / PRESS["job_id"] / "verified"
    if not src.is_dir():
        supervisor.run_job(copy.deepcopy(PRESS))
    for p in src.iterdir():
        if p.is_file():
            (tmp_path / p.name).write_bytes(p.read_bytes())
    text = (tmp_path / file).read_text(encoding="utf-8")
    assert old in text
    (tmp_path / file).write_text(text.replace(old, new, 1), encoding="utf-8")
    assert check_fluid.check(tmp_path, PRESS)[check][0]


def test_a_dashed_line_drawn_through_shows_in_the_dxf_too(runs):
    src = runs / PRESS["job_id"] / "verified"
    if not src.is_dir():
        supervisor.run_job(copy.deepcopy(PRESS))
    import ezdxf
    kinds = {e.dxf.linetype for e in ezdxf.readfile(src / "drawing-circuit-1.dxf").modelspace() if e.dxftype() in ("LINE", "LWPOLYLINE")}
    assert len(kinds) > 1  # pilot lines are dashed there as well


def test_every_sheet_also_comes_as_dwg(runs, tmp_path, monkeypatch):
    tool = converter(tmp_path, "oda")  # a stand-in that only copies
    monkeypatch.setattr(dwg, "find", lambda: tool)
    job = {**random_circuit(902), "job_id": "t-circuit-dwg-r1"}
    job["outputs"] = {**job["outputs"], "dwg": True}
    out = supervisor.run_job(copy.deepcopy(job))
    assert out["status"] == "verified" and set(out["checks_passed"]) == CHECKS | {"drawing_dwg"}, out
    assert (runs / job["job_id"] / "verified" / "drawing-circuit-1.dwg").is_file()


def test_a_circuit_that_cannot_work_is_never_run(runs):
    job = copy.deepcopy(JOB)
    job["axes"][0]["load_kn"] = {"extend": 900}
    out = supervisor.run_job(job)
    assert out["status"] == "rejected" and "900 kN" in json.dumps(out)


def test_check_job_gives_the_warnings():
    out = schema.report(copy.deepcopy(PRESS))
    assert out["problems"] == [] and any("rod side" in w for w in out["warnings"])


def test_the_skill_is_offered():
    text = skill_index.read("hydraulics-and-pneumatics", None)
    assert '"document_type": "fluid_power_diagram"' in text and "hydraulics-and-pneumatics" in mcp_server.server.instructions
