"""2D drafting as a job: a new DXF, and a change to one, drawn, checked and published without Blender."""
import copy
import csv
import json
import re
import shutil
import sys

import pytest
from draftfiles import base, random_job
from test_dwg import converter

from unified_3d_modeling_engine import dwg, schema, state, supervisor, warm
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import check_draft  # noqa: E402

NEW, CHANGE = (json.loads((ROOT / "jobs" / "examples" / f"{n}.json").read_text(encoding="utf-8")) for n in ("demo-shop-plan-r1", "demo-shop-change-r1"))


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        folder = tmp_path_factory.mktemp("jobs") / "runs"
        mp.setattr(state, "RUNS", folder)
        for what, name in ((warm, "pool"), (warm, "prepare"), (supervisor.hostmod, "probe")):
            mp.setattr(what, name, lambda *a: pytest.fail("drafting needs no Blender"))
        for job in (NEW, CHANGE):
            assert schema.check(copy.deepcopy(job)) == []
            out = supervisor.run_job(copy.deepcopy(job))
            assert out["status"] == "verified", out
        yield folder


def test_a_new_drawing_and_a_change_to_it_are_published(runs):
    a, b = (supervisor.summary(j["job_id"], supervisor.inspect(j["job_id"])) for j in (NEW, CHANGE))
    assert set(a["checks_passed"]) == {"opens", "layers", "drawn", "blocks", "picture"} and {"machine-shop.dxf", "drawings.png", "drawings.pdf"} <= set(a["files"])
    assert set(b["checks_passed"]) == {"opens", "changes", "nothing_else", "list", "picture"} and {"machine-shop-b.dxf", "changes.csv", "drawings.png"} <= set(b["files"])
    rows = list(csv.DictReader(open(b["files"]["changes.csv"], encoding="utf-8")))
    assert [r["Change"] for r in rows].count("added") == 3 and {"49 m²"} == {r["Said before"] for r in rows if r["Change"] == "deleted"}
    assert any(r["Says now"].startswith("TAG=M-203") for r in rows)


def copied(runs, tmp_path, job):
    shutil.copytree(runs / job["job_id"] / "verified", tmp_path / "v")
    return tmp_path / "v", json.loads((tmp_path / "v" / "job.json").read_text(encoding="utf-8"))


def failed(folder, job):
    return {k for k, (problems, _) in check_draft.check(folder, job).items() if problems}


@pytest.mark.parametrize("fault", ["picture of another drawing", "changes in one colour", "no page", "place", "list", "list without a row", "file"])
def test_what_is_changed_after_drawing_is_found(runs, tmp_path, fault):
    from PIL import Image
    folder, job = copied(runs, tmp_path, CHANGE)
    assert failed(folder, job) == set()
    if fault == "picture of another drawing":
        Image.new("RGB", Image.open(folder / "drawings.png").size, "white").save(folder / "drawings.png")
    elif fault == "changes in one colour":
        Image.open(folder / "drawings.png").convert("L").convert("RGB").save(folder / "drawings.png")
    elif fault == "no page":
        native = json.loads((folder / "native.json").read_text(encoding="utf-8"))
        native["drawings"]["views"] = [v for v in native["drawings"]["views"] if v["kind"] != "changes"]
        (folder / "native.json").write_text(json.dumps(native), encoding="utf-8")
    elif fault == "place":
        svg = (folder / "drawing-model.svg").read_text(encoding="utf-8")
        (folder / "drawing-model.svg").write_text(re.sub(r'data-place="(\S+)', lambda m: f'data-place="{float(m[1]) * 1.01}', svg, count=1), encoding="utf-8")
    elif fault.startswith("list"):
        rows = (folder / "changes.csv").read_text(encoding="utf-8").splitlines()
        rows = rows[:-1] if "row" in fault else [r.replace("49 m²", "48 m²") for r in rows]
        (folder / "changes.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    else:
        file = folder / job["outputs"]["model"]
        file.write_bytes(file.read_bytes().replace(b"Assembly bench", b"Assembly couch"))
    assert failed(folder, job) >= {"list" if fault.startswith("list") else "changes" if fault == "file" else "picture"}


@pytest.mark.parametrize("version, rough", [("R12", False), ("R2000", True), ("R2018", True)])
def test_a_file_from_elsewhere_is_changed(runs, tmp_path, version, rough):
    data, h = base(version, rough)
    (tmp_path / "theirs.dxf").write_bytes(data)
    job = {"schema_version": 1, "job_id": f"t-theirs-{version.lower()}", "document_type": "drafting", "description": "Somebody's plan", "dependencies": {"plan": {"kind": "dxf", "path": str(tmp_path / "theirs.dxf")}}, "base": "plan",
           "features": [{"id": "a", "op": "move", "select": {"handle": h["column"]}, "by": [100, 0], "expect": 1}, {"id": "b", "op": "set_attribute", "select": {"block": "Title", "space": "paper"}, "tag": "REV", "value": "B", "expect": 1}],
           "outputs": {"model": "theirs-b.dxf"}}
    out = supervisor.run_job(job)
    assert out["status"] == "verified", out
    views = json.loads((runs / job["job_id"] / "verified" / "native.json").read_text(encoding="utf-8"))["drawings"]["views"]
    assert [(v["kind"], v["layout"]) for v in views] == [("changes", "Model"), ("changes", "Layout1"), ("drawing", "Model"), ("drawing", "Layout1")]


def test_a_change_that_doesnt_fit_the_file_says_why(runs, tmp_path):
    job = {**copy.deepcopy(CHANGE), "job_id": "t-wrong-count"}
    job["features"][0]["select"].pop("window")
    out = supervisor.run_job(job)
    assert out["status"] == "failed" and "move-lathe" in out["failure"] and "3" in out["failure"]


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_random_drawings_are_published(runs, seed):
    job = {**random_job(seed), "job_id": f"t-random-{seed}"}
    out = supervisor.run_job(job)
    assert out["status"] == "verified", out


def test_it_also_comes_as_dwg_and_is_read_back(runs, tmp_path, monkeypatch):
    tool = converter(tmp_path, "oda")
    monkeypatch.setattr(dwg, "find", lambda *a, **k: tool)
    job = {**copy.deepcopy(NEW), "job_id": "t-shop-dwg", "outputs": {"model": "shop.dxf", "dwg": True}}
    out = supervisor.run_job(job)
    assert out["status"] == "verified" and "dwg" in out["checks_passed"] and "shop.dwg" in out["files"], out
    folder = runs / "t-shop-dwg" / "verified"
    shutil.copytree(folder, tmp_path / "v")
    back = tmp_path / "v" / "dwg_readback" / "shop.dxf"
    assert failed(tmp_path / "v", job) == set()
    back.write_bytes(back.read_bytes().replace(b"18800.0", b"18900.0"))
    assert failed(tmp_path / "v", job) == {"dwg"}


@pytest.mark.parametrize("kind", ["DASHED", "CENTER", "DOT", "HIDDEN", None])
def test_a_line_that_is_missing_in_the_picture_is_found_dashed_or_not(tmp_path, kind):
    import draftpicture
    from ezdxf import recover

    from unified_3d_modeling_engine import render
    job = {"units": "mm", "layers": [{"name": "Axes", **({"linetype": kind} if kind else {})}], "outputs": {"model": "a.dxf"}, "features": [
        {"id": "frame", "op": "polyline", "layer": "0", "points": [[0, 0], [9000, 0], [9000, 6000], [0, 6000]], "closed": True}, {"id": "ring", "op": "circle", "layer": "Axes", "center": [4000, 3000], "radius": 1500}]}
    import io

    import draftnew
    data = draftnew.write(job)
    (tmp_path / "a.dxf").write_bytes(data)
    doc, _ = recover.read(io.BytesIO(data))
    for whole in (True, False):
        if not whole:
            doc.modelspace().delete_entity(doc.modelspace().query("CIRCLE").first)
        views = draftpicture.draw(tmp_path, doc)
        (tmp_path / "native.json").write_text(json.dumps({"drawings": {"views": views}}), encoding="utf-8")
        render.render(tmp_path)
        assert ("picture" in failed(tmp_path, job)) != whole


@pytest.mark.parametrize("name", ["demo-shop-plan-r1", 21])
def test_the_projects_own_engine_makes_the_dwg(runs, name):
    """Lines, arcs, blocks with attributes, patterns and linked dimensions, without a converter on the computer."""
    job = random_job(name) if isinstance(name, int) else json.loads((ROOT / "jobs" / "examples" / f"{name}.json").read_text(encoding="utf-8"))
    job = {**job, "job_id": f"t-own-dwg-{name}", "outputs": {**job["outputs"], "dwg": True}}
    out = supervisor.run_job(job)
    assert out["status"] == "verified" and "dwg" in out["checks_passed"], out
    made = runs / job["job_id"] / "verified" / job["outputs"]["model"]
    assert made.with_suffix(".dwg").read_bytes()[:6] == b"AC1015"
    back = made.parent / "dwg_readback" / made.name
    assert failed(made.parent, job) == set()
    back.write_bytes(re.sub(rb"(AcDbLine\r?\n 10\r?\n|AcDbLine\r?\n10\r?\n)", rb"\g<1>9", back.read_bytes(), count=1))
    assert failed(made.parent, job) == {"dwg"}
