"""A flow diagram as a job, and a building's lines held against one."""
import copy
import csv
import json
import random
import sys

import pytest

from unified_3d_modeling_engine import schema, state, supervisor, warm
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "blender"), str(ROOT / "tests")]
import pidcheck  # noqa: E402
from test_flow_rules import JOB  # noqa: E402
from test_flow_sheet import BLOCK, plant  # noqa: E402


@pytest.fixture
def runs(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "RUNS", tmp_path / "runs")
    for what, name in ((warm, "pool"), (warm, "prepare"), (supervisor.hostmod, "probe")):
        monkeypatch.setattr(what, name, lambda *a: pytest.fail("a flow diagram needs no Blender"))
    return tmp_path / "runs"


@pytest.mark.parametrize("job", [JOB, {**BLOCK, "job_id": "t-block-r1"}], ids=["process", "block"])
def test_a_flow_diagram_is_drawn_checked_and_published_without_blender(runs, job):
    out = supervisor.run_job(copy.deepcopy(job))
    assert out["status"] == "verified", out
    assert set(out["checks_passed"]) == {"diagram", "stream_table", "balance", "title_block", "sheet", "drawing_picture", "drawing_dxf", "list"}
    assert {"streams.csv", "drawings.pdf", "drawings.png", "evidence.json"} <= set(out["files"])
    assert {"drawing-flow.svg", "drawing-flow.dxf"} <= {p.name for p in (runs / job["job_id"] / "verified").iterdir()}
    rows = list(csv.DictReader(open(out["files"]["streams.csv"], encoding="utf-8")))
    assert [r["Stream"] for r in rows] == [s["number"] for s in job["streams"]] and rows[0]["Flow, kg/h"] == ("5000" if job is JOB else "10000")
    assert supervisor.run_job(copy.deepcopy(job))["cache_hit"]


def test_what_was_not_added_up_is_said_in_the_result(runs):
    job = copy.deepcopy(JOB)
    del job["streams"][4]["flow_kg_h"]
    out = supervisor.run_job(job)
    assert out["status"] == "verified" and "E-101" in json.dumps(out["warnings"])


def test_a_flow_diagram_that_does_not_add_up_is_never_run(runs):
    job = copy.deepcopy(JOB)
    job["streams"][3]["flow_kg_h"] = 900
    assert supervisor.run_job(job)["status"] == "rejected"


# ---- a building and its flow diagram

LINES = [{"name": "Feed", "ends": [("open", None), ("equipment", "P-101")]}, {"name": "L2", "ends": [("equipment", "P-101"), ("equipment", "E-101", "tube")]},
         {"name": "L3", "ends": [("equipment", "E-101", "tube"), ("equipment", "T-101")]}, {"name": "L4", "ends": [("open", None), ("equipment", "E-101", "shell")]},
         {"name": "L5", "ends": [("equipment", "E-101", "shell"), ("open", None)]}, {"name": "L6", "ends": [("equipment", "T-101"), ("open", None)]}, {"name": "L7", "ends": [("equipment", "T-101"), ("open", None)]}]
KINDS = {"P-101": "pump", "E-101": "exchanger", "T-101": "column"}


def against(lines=LINES, flow=JOB, kinds=KINDS):
    return " | ".join(pidcheck.against_flow(lines, flow, kinds))


def test_a_building_with_the_lines_its_flow_diagram_shows():
    assert against() == ""


def test_a_stream_may_run_through_branches():
    lines = [q for q in LINES if q["name"] != "L3"] + [{"name": "Main", "ends": [("equipment", "E-101"), ("open", None)]}, {"name": "Branch", "ends": [("line", "Main", "end"), ("equipment", "T-101")]}]
    assert against(lines) == ""


@pytest.mark.parametrize("lines, flow, kinds, says", [
    ([q for q in LINES if q["name"] != "L3"], JOB, KINDS, "stream 3 goes from E-101 to T-101"),
    ([{**q, "ends": q["ends"][::-1]} if q["name"] == "L2" else q for q in LINES], JOB, KINDS, "stream 2 goes from P-101 to E-101"),
    ([q for q in LINES if q["name"] not in ("L6", "L7")], JOB, KINDS, "stream 6 leaves T-101"),
    (LINES, JOB, {**KINDS, "V-9": "vessel"}, "V-9 is in the model, not on the flow diagram"),
    (LINES, JOB, {"P-101": "pump", "E-101": "exchanger"}, "T-101 is on the flow diagram, not in the model"),
    (LINES, JOB, {**KINDS, "T-101": "drum"}, "T-101 is a column on the flow diagram, a drum in the model")])
def test_a_building_that_differs_from_its_flow_diagram(lines, flow, kinds, says):
    assert says in against(lines, flow, kinds)


def test_two_streams_dont_share_one_line():
    flow = copy.deepcopy(JOB)
    flow["streams"].append({"number": "9", "name": "Second way out", "from": {"equipment": "T-101"}, "to": {"sheet": "Elsewhere"}})
    assert "stream 9 leaves T-101" in against(flow=flow)
    assert against(LINES + [{"name": "L9", "ends": [("equipment", "T-101"), ("open", None)]}], flow) == ""
    by_branch = LINES + [{"name": "L9", "ends": [("line", "L6", "start"), ("open", None)]}]  # it leaves with stream 6 and goes its own way later
    assert against(by_branch, flow) == ""


def random_model(seed):
    """A random flow diagram, and lines that lead as its streams do: some off another line that leaves the same equipment, some into one that ends at the same."""
    r, flow = random.Random(seed), plant(seed, False)
    lines, first, used = [], {}, {}
    for s in flow["streams"]:
        ends = [("equipment", s[w]["equipment"]) if "equipment" in s[w] else ("open", None) for w in ("from", "to")]
        for n, way in enumerate(("from", "to")):
            if ends[n][0] == "equipment" and r.random() < 0.3 and used.get(first.get((way, ends[n])), way) == way and (way, ends[n]) in first and not any(e[0] == "line" for e in ends):
                used[first[way, ends[n]]] = way  # only branches off it, or only ones into it: which tee comes first is nobody's concern here
                ends[n] = ("line", first[way, ends[n]], ("start", "end")[n])
        name = f"L{s['number']}"
        if not any(e[0] == "line" for e in ends):
            for n, way in enumerate(("from", "to")):
                if ends[n][0] == "equipment":
                    first.setdefault((way, ends[n]), name)
        lines.append({"name": name, "ends": ends})
    r.shuffle(lines)
    return r, flow, lines, {e["tag"]: e["kind"] for e in flow["equipment"]}


@pytest.mark.parametrize("seed", range(40))
def test_random_plants_against_their_flow_diagrams(seed):
    r, flow, lines, kinds = random_model(seed)
    assert against(lines, flow, kinds) == ""
    free = [ln for ln in lines if not any(e[:2] == ("line", ln["name"]) for q in lines for e in q["ends"])]
    gone = r.choice(free)
    assert "but no line" in against([q for q in lines if q is not gone], flow, kinds)
    wrong = copy.deepcopy(flow)
    s, t = r.choice([(s, t) for s in wrong["streams"] if "equipment" in s["from"] for t in kinds if t not in (s["from"]["equipment"], s["to"].get("equipment"))])
    s["from"]["equipment"] = t
    s["from"].pop("side", None)
    assert "but no line" in against(lines, wrong, kinds)


def building(**more):
    job = json.loads((ROOT / "jobs/examples/demo-distillation-r1.json").read_text(encoding="utf-8")) if (ROOT / "jobs/examples/demo-distillation-r1.json").is_file() else json.loads((ROOT / "jobs/examples/demo-distillation-r2.json").read_text(encoding="utf-8"))
    job["dependencies"] = {"flow": {"kind": "flow", "job": "some-flow-r1"}, **more.pop("dependencies", {})}
    job["validation"] = {**job["validation"], "flow_diagram": "flow", **more}
    return job


def test_a_building_names_its_flow_diagram_as_a_dependency():
    assert schema.check(building()) == []
    assert any("flow_diagram" in p and "other" in p for p in schema.check(building(flow_diagram="other")))
    j = building()
    j["dependencies"]["flow"] = {"kind": "flow", "path": "C:/x.json"}
    assert any("flow" in p and "job" in p for p in schema.check(j))


def test_only_a_flow_diagram_job_may_be_that_dependency(runs):
    assert supervisor.run_job(copy.deepcopy(JOB))["status"] == "verified"
    pinned, sources = supervisor.resolve_dependencies({**building(), "dependencies": {"flow": {"kind": "flow", "job": JOB["job_id"]}}})
    assert json.loads(sources["flow"].read_text(encoding="utf-8"))["streams"] == JOB["streams"] and pinned["dependencies"]["flow"]["sha256"]
    with pytest.raises(supervisor.Rejected, match="flow"):
        supervisor.resolve_dependencies({**building(), "dependencies": {"flow": {"kind": "ifc", "job": JOB["job_id"]}}})
