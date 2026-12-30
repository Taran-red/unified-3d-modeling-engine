"""A machine part as a job: checked, made, measured and published by the supervisor, without Blender."""
import csv
import json
import struct
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

from unified_3d_modeling_engine import schema, state, supervisor, warm
from unified_3d_modeling_engine.state import ROOT

HOUSING = json.loads((ROOT / "jobs/examples/demo-bearing-housing-r1.json").read_text(encoding="utf-8"))


@pytest.fixture
def runs(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(warm, "pool", lambda: pytest.fail("a part needs no Blender"))
    monkeypatch.setattr(warm, "prepare", lambda n: pytest.fail("a part needs no Blender"))
    monkeypatch.setattr(supervisor.hostmod, "probe", lambda: pytest.fail("a part needs no Blender"))
    return tmp_path / "runs"


def block(**more):
    return {"schema_version": 1, "job_id": "t-block-r1", "document_type": "part", "units": "mm", "description": "A block", "part": {"name": "Block"},
            "features": [{"op": "extrude", "name": "Body", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"rect_mm": [40, 20]}]}],
            "outputs": {"model": "block.step"}, **more}


def pixels(path):
    """A PNG as rows x columns x 3."""
    raw, at, data = path.read_bytes(), 8, b""
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    while at < len(raw):
        long, kind = struct.unpack(">I4s", raw[at:at + 8])
        body = raw[at + 8:at + 8 + long]
        assert struct.unpack(">I", raw[at + 8 + long:at + 12 + long])[0] == zlib.crc32(kind + body)
        if kind == b"IHDR":
            wide, high, bits, colour = struct.unpack(">IIBB", body[:10])
            assert (bits, colour) == (8, 2)
        if kind == b"IDAT":
            data += body
        at += 12 + long
    rows = np.frombuffer(zlib.decompress(data), np.uint8).reshape(high, 1 + 3 * wide)
    assert not rows[:, 0].any()
    return rows[:, 1:].reshape(high, wide, 3)


def test_the_housing_is_made_checked_and_published_without_blender(runs):
    out = supervisor.run_job(json.loads(json.dumps(HOUSING)))
    assert out["status"] == "verified", out
    assert {"solid", "edges", "faces", "features", "holes", "asked"} <= set(out["checks_passed"])
    assert {"bearing-housing.step", "bearing-housing.stl", "holes.csv", "preview.png", "evidence.json"} <= set(out["files"])
    assert out["measured"]["size_mm"] == [130, 130, 40] and 2 < out["measured"]["mass_kg"] < 4
    rows = list(csv.reader(open(out["files"]["holes.csv"], encoding="utf-8")))
    assert len(rows) == 1 + 9 and sum(r[1] == "M6 thread" for r in rows) == 4
    picture = pixels(Path(out["files"]["preview.png"]))
    assert picture.shape[0] >= 600 and picture.shape[1] >= 800
    for part in (p for half in np.array_split(picture, 2, 0) for p in np.array_split(half, 2, 1)):
        assert 0.1 < (part < 235).any(2).mean() < 0.9  # each of the four views shows the part, with room round it
    assert supervisor.run_job(json.loads(json.dumps(HOUSING)))["cache_hit"]


def test_a_part_that_cannot_be_made_says_which_feature_and_why(runs):
    job = block()
    job["features"].append({"op": "fillet", "name": "Round", "radius_mm": 30, "edges": {"along": "z"}, "count": 4})
    out = supervisor.run_job(job)
    assert out["status"] == "failed" and "Round" in out["failure"] and "30 mm" in out["failure"]
    assert "hint" in supervisor.run_job(job)


def test_a_part_that_is_not_as_asked_is_not_published(runs):
    out = supervisor.run_job(block(validation={"size_mm": [40, 20, 12]}))
    assert out["status"] == "failed" and list(out["checks_failed"]) == ["asked"]
    assert "along z: 10.000 mm, asked for 12" in out["checks_failed"]["asked"]["problems"][0]
    assert not (runs / "t-block-r1" / "verified").exists()


def test_a_part_without_holes_has_no_list_of_them(runs):
    out = supervisor.run_job(block())
    assert out["status"] == "verified" and "holes.csv" not in out["files"] and "preview.png" in out["files"]


def test_check_job_knows_parts():
    assert schema.report(HOUSING) == {"problems": []}
    assert any("there is no parameter 'wide'" in p for p in schema.check(block(validation={"size_mm": [{"param": "wide"}, 20, 10]})))
    assert "job_id" in " ".join(schema.check({"document_type": "part"}))


def test_a_program_that_is_not_blender_never_gets_a_waiting_blender(tmp_path, monkeypatch):
    monkeypatch.setattr(warm, "pool", lambda: pytest.fail("took a standby"))
    with open(tmp_path / "log", "wb") as log:
        proc, was_warm = warm.launch([sys.executable, "-c", "print('x')"], tmp_path / "log", log)
        assert proc.wait(30) == 0 and not was_warm


def test_the_engine_covers_everything_that_makes_and_checks_a_part():
    assert {"sidecar/make_part.py", "sidecar/check_part.py", "sidecar/partpoints.py", "sidecar/partpicture.py", "unified_3d_modeling_engine/partjob.py"} <= set(supervisor.ENGINE)


def test_a_finished_part_can_go_into_a_building(runs):
    assert supervisor.run_job(block())["status"] == "verified"
    job = {"schema_version": 1, "job_id": "t-uses-part-r1", "document_type": "ifc_new", "units": "mm", "description": "A part in a model", "parameters": {},
           "dependencies": {"block": {"kind": "step", "job": "t-block-r1"}},
           "features": [{"op": "new_project", "name": "P", "schema": "IFC4", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "ground"}]},
                        {"op": "insert_step", "dependency": "block", "container": "$ground", "ifc_class": "IfcBuildingElementProxy", "name": "Block", "location_mm": [0, 0, 0], "as": "b"}],
           "outputs": {"model": "m.ifc"}, "validation": {}}
    assert schema.check(job) == []
    pinned, sources = supervisor.resolve_dependencies(job)
    assert sources["block"].name == "block.step" and len(pinned["dependencies"]["block"]["sha256"]) == 64


DRAWN = {"views": ["top"], "sections": [{"name": "A", "across": "y", "at_mm": 0}], "tolerances": [{"of": "Seat", "fit": "H7", "ra_um": 1.6}],
         "general_tolerance": "ISO 2768-mK", "title_block": {"drawn_by": "A. Maker", "date": "2026-01-15"}}


def drawn(**more):
    job = json.loads(json.dumps(HOUSING))
    job["outputs"]["drawing"] = {**DRAWN, **more}
    return job


def test_a_part_with_a_drawing(runs):
    out = supervisor.run_job(drawn())
    assert out["status"] == "verified", out
    assert {"drawing", "drawing_dxf", "drawing_picture"} <= set(out["checks_passed"])
    assert {"drawings.png", "drawings.pdf"} <= set(out["files"])
    folder = runs / HOUSING["job_id"] / "verified"
    assert (folder / "drawing-part.svg").is_file()
    import ezdxf
    flat = ezdxf.readfile(folder / "drawing-part.dxf")
    assert {"Outlines", "Dimensions", "Hatching", "Centre lines", "Notes", "Title block"} <= {e.dxf.layer for space in (flat.modelspace(), flat.paperspace()) for e in space}
    lines = [e for e in flat.modelspace() if e.dxf.layer == "Outlines" and e.dxftype() == "LWPOLYLINE"]
    longest = max(max(p[0] for p in e.get_points()) - min(p[0] for p in e.get_points()) for e in lines)
    assert abs(longest - 130) < 30.1  # the part's own mm, not the paper's


def test_sizes_the_sheet_leaves_out_are_told(runs):
    """A bent rod's sizes don't fit in its views: the sheet says so, and so must the result, or nobody tells the user."""
    out = supervisor.run_job({"schema_version": 1, "job_id": "test-rod-drawing", "document_type": "part", "units": "mm", "description": "A bent rod.", "part": {"name": "Rod"},
                              "features": [{"op": "sweep", "name": "Rod", "diameter_mm": 8, "bend_mm": 10, "path_mm": [[0, 0, 0], [60, 0, 0], [60, 40, 0]]}],
                              "outputs": {"model": "rod.step", "drawing": True}})
    assert out["status"] == "verified", out
    assert any("Not all sizes of Rod" in w for w in out["warnings"]["drawing"])


def test_a_changed_drawing_is_found_by_the_checker(runs, tmp_path):
    import shutil
    import subprocess
    assert supervisor.run_job(drawn())["status"] == "verified"
    folder = tmp_path / "changed"
    shutil.copytree(runs / HOUSING["job_id"] / "verified", folder)
    sheet = folder / "drawing-part.svg"
    sheet.write_text(sheet.read_text(encoding="utf-8").replace(">22<", ">32<"), encoding="utf-8")
    done = subprocess.run([sys.executable, "-I", str(ROOT / "sidecar/check_part.py"), str(folder)], capture_output=True, text=True)
    found = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    assert done.returncode == 1 and {"drawing", "drawing_dxf"} <= set(found["failed"]) and any("32" in p for p in found["checks"]["drawing"]["problems"])


@pytest.mark.parametrize("more,says", [
    ({"tolerances": [{"of": "Set", "fit": "H7"}]}, "no feature 'Set'"),
    ({"sections": [{"name": "A", "across": "y"}, {"name": "A", "across": "x"}]}, "two are called A"),
    ({"scale": "1:3"}, "outputs/drawing/scale"),
])
def test_a_drawing_that_cannot_be_is_refused_before_it_runs(runs, more, says):
    out = supervisor.run_job(drawn(**more))
    assert out["status"] == "rejected" and says in json.dumps(out), out


@pytest.mark.parametrize("more,says", [
    ({"sections": [{"name": "A", "across": "y", "at_mm": 90}]}, "doesn't cut the part"),
    ({"paper": "A4", "scale": "2:1"}, "doesn't fit"),
    ({"views": ["front"], "sections": []}, "no view shows the y axis"),
    ({"tolerances": [{"of": "Seat", "size": "chamfer", "fit": "H7"}]}, "no such size"),
])
def test_a_drawing_that_does_not_work_says_what_to_change(runs, more, says):
    out = supervisor.run_job(drawn(**more))
    assert out["status"] == "failed" and out["stage"] == "drawing" and says in out["failure"], out


def test_a_part_goes_out_for_a_browser_and_for_printing(runs):
    job = json.loads(json.dumps(HOUSING))
    job["outputs"] = {"model": "bearing-housing.step", "glb": True, "3mf": True}
    out = supervisor.run_job(job)
    assert out["status"] == "verified", out
    assert {"glb", "3mf"} <= set(out["checks_passed"]) and {"bearing-housing.glb", "bearing-housing.3mf"} <= set(out["files"])
    folder = runs / job["job_id"] / "verified"
    sys.path.insert(0, str(ROOT / "sidecar"))
    import check_part
    (folder / "bearing-housing.3mf").write_bytes(b"PK")
    glb = (folder / "bearing-housing.glb").read_bytes()
    (folder / "bearing-housing.glb").write_bytes(glb.replace(b'"translation":[', b'"translation":[1'))
    checks = check_part.check(json.loads((folder / "job.json").read_text(encoding="utf-8")), folder / "bearing-housing.step", json.loads((folder / "native.json").read_text(encoding="utf-8")))["checks"]
    assert not checks["glb"]["ok"] and not checks["3mf"]["ok"]
