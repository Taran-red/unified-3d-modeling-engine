"""A machine part as a job: checked, made, measured and published by the supervisor, without Blender."""
import csv
import json
import struct
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

from blender_mcp import schema, state, supervisor, warm
from blender_mcp.state import ROOT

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
    assert {"sidecar/make_part.py", "sidecar/check_part.py", "sidecar/partpoints.py", "sidecar/partpicture.py", "blender_mcp/partjob.py"} <= set(supervisor.ENGINE)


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
