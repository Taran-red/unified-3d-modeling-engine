"""An electrical diagram as a job: drawn, checked and published without Blender."""
import copy
import csv
import json
import sys

import pytest
from test_dwg import converter
from test_elec_rules import JOB, random_panel

from unified_3d_modeling_engine import dwg, schema, state, supervisor, warm
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import check_electrical  # noqa: E402

CHECKS = {"symbols", "wiring", "behaviour", "ratings", "references", "single_line", "lists", "readable", "title_block", "sheet", "drawing_picture", "drawing_dxf"}
EXAMPLE = json.loads((ROOT / "jobs" / "examples" / "demo-motor-panel-r1.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        folder = tmp_path_factory.mktemp("jobs") / "runs"
        mp.setattr(state, "RUNS", folder)
        for what, name in ((warm, "pool"), (warm, "prepare"), (supervisor.hostmod, "probe")):
            mp.setattr(what, name, lambda *a: pytest.fail("an electrical diagram needs no Blender"))
        yield folder


@pytest.mark.parametrize("job", [EXAMPLE, {**random_panel(901), "job_id": "t-random-panel-r1"}], ids=["example", "random"])
def test_a_panel_is_drawn_checked_and_published(runs, job):
    assert schema.check(copy.deepcopy(job)) == []
    out = supervisor.run_job(copy.deepcopy(job))
    assert out["status"] == "verified", out
    assert set(out["checks_passed"]) == CHECKS
    assert {"wires.csv", "terminals.csv", "cables.csv", "parts.csv", "drawings.pdf", "drawings.png"} <= set(out["files"])
    names = {p.name for p in (runs / job["job_id"] / "verified").iterdir()}
    assert {"drawing-single-line-1.svg", "drawing-power-1.dxf", "drawing-control-1.dxf", "drawing-wires-1.dxf"} <= names
    tags = {r["Tag"] for r in csv.DictReader(open(out["files"]["parts.csv"], encoding="utf-8"))}
    assert {"-Q0", *(f"-Q{n}" for n in range(1, len(job["feeders"]) + 1))} <= tags


@pytest.mark.parametrize("file, old, new, check", [
    ("drawing-power-1.svg", ">E-101<", ">E-999<", "title_block"), ("drawing-control-1.svg", ">Control circuits, 1 of 2<", ">Control circuits, 2 of 2<", "title_block"),
    ("drawing-control-1.dxf", "Overload", "Overlord", "drawing_dxf")])
def test_what_is_changed_after_drawing_is_found(runs, tmp_path, file, old, new, check):
    src = runs / EXAMPLE["job_id"] / "verified"
    if not src.is_dir():
        supervisor.run_job(copy.deepcopy(EXAMPLE))
    for p in src.iterdir():
        if p.is_file():
            (tmp_path / p.name).write_bytes(p.read_bytes())
    text = (tmp_path / file).read_text(encoding="utf-8")
    assert old in text
    (tmp_path / file).write_text(text.replace(old, new, 1), encoding="utf-8")
    assert check_electrical.check(tmp_path, EXAMPLE)[check][0]


def test_every_sheet_also_comes_as_dwg_and_is_read_back(runs, tmp_path, monkeypatch):
    tool = converter(tmp_path, "oda")  # a stand-in that only copies
    monkeypatch.setattr(dwg, "find", lambda: tool)
    job = {**random_panel(902), "job_id": "t-panel-dwg-r1"}
    job["outputs"] = {**job["outputs"], "dwg": True}
    out = supervisor.run_job(copy.deepcopy(job))
    assert out["status"] == "verified", out
    assert set(out["checks_passed"]) == CHECKS | {"drawing_dwg"}
    names = {p.name for p in (runs / job["job_id"] / "verified").iterdir()}
    sheets = {n[:-4] for n in names if n.startswith("drawing-") and n.endswith(".svg")}
    assert len(sheets) > 3 and {f"{n}.dwg" for n in sheets} <= names


def test_a_dwg_that_is_missing_or_says_something_else_is_found(runs, tmp_path):
    src = runs / EXAMPLE["job_id"] / "verified"
    if not src.is_dir():
        supervisor.run_job(copy.deepcopy(EXAMPLE))
    for p in src.iterdir():
        if p.is_file():
            (tmp_path / p.name).write_bytes(p.read_bytes())
    job = copy.deepcopy(EXAMPLE)
    job["outputs"]["dwg"] = True
    (tmp_path / "job.json").write_text(json.dumps(job), encoding="utf-8")
    back = tmp_path / dwg.BACK
    back.mkdir()
    for p in list(tmp_path.glob("drawing-*.dxf")):
        (back / p.name).write_bytes(p.read_bytes())
        p.with_suffix(".dwg").write_bytes(p.read_bytes())
    assert check_electrical.check(tmp_path, job)["drawing_dwg"][0] == []
    turned = back / "drawing-control-1.dxf"
    turned.write_text(turned.read_text(encoding="utf-8").replace("Overload", "Overlord", 1), encoding="utf-8")
    (tmp_path / "drawing-power-1.dwg").unlink()
    said = " ".join(check_electrical.check(tmp_path, job)["drawing_dwg"][0])
    assert "Overlo" in said and "drawing-power-1.dwg" in said


def test_a_word_that_vanished_from_the_picture_or_stands_on_black_is_found(runs, tmp_path):
    from PIL import Image, ImageDraw
    src = runs / EXAMPLE["job_id"] / "verified"
    if not src.is_dir():
        supervisor.run_job(copy.deepcopy(EXAMPLE))
    for p in src.iterdir():
        if p.is_file():
            (tmp_path / p.name).write_bytes(p.read_bytes())
    views = {k: (q["file"], v) for q in json.loads((tmp_path / "sheet_layout.json").read_text(encoding="utf-8")) for k, v in q["views"].items()}
    file, (left, top, wide, _) = views["drawing-control-1.svg"]
    words = check_electrical.on_paper(check_electrical.elecdrawing.Sheet("", check_electrical.minidom.parse(str(tmp_path / "drawing-control-1.svg")).documentElement))[0]
    picture = Image.open(tmp_path / file).convert("RGB")
    for said, colour in (("Forward", "white"), ("Reverse", "black")):
        (x, y), half, high, _ = next(b for w, b in words if w == said)
        box = [left + (x - half) * wide / 420, top + (y - high) * wide / 420, left + (x + half) * wide / 420, top + (y + high) * wide / 420]
        ImageDraw.Draw(picture).rectangle(box, fill=colour)
    picture.save(tmp_path / file)
    found = check_electrical.check(tmp_path, EXAMPLE)["drawing_picture"][0]
    assert any("'Forward'" in p for p in found) and any("'Reverse'" in p for p in found) and len(found) <= 4, found


def test_a_panel_that_could_burn_a_motor_is_never_run(runs):
    job = copy.deepcopy(JOB)
    job["feeders"][0]["overload_a"] = [20, 30]
    assert supervisor.run_job(job)["status"] == "rejected"
