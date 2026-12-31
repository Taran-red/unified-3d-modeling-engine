"""query_dxf: what a DXF drawing holds, so that a change to it can be asked for exactly."""
import json
import sys

import ezdxf
import pytest
from draftfiles import VERSIONS, base

from unified_3d_modeling_engine import dxfquery, state
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import dxfedit  # noqa: E402


def saved(tmp_path, data, name="plan.dxf"):
    (tmp_path / name).write_bytes(data)
    return tmp_path / name


@pytest.mark.parametrize("version", VERSIONS)
def test_what_a_drawing_holds(tmp_path, version):
    data, h = base(version, True)
    out = dxfquery.look(saved(tmp_path, data))
    assert out["spaces"][0]["space"] == "model" and out["spaces"][0]["things"]["INSERT"] == 2 and out["layers"]["Walls"]["things"] >= 4
    assert out["blocks"]["Door 900"] == {"used": 2, "attributes": ["NUMBER"]} and out["texts"][0]["says"] == "Workshop Ø40"
    assert out["dxf_version"] == {"R12": "AC1009", "R2000": "AC1015", "R2007": "AC1021", "R2018": "AC1032"}[version]


@pytest.mark.parametrize("version", VERSIONS)
def test_what_it_finds_is_what_a_change_would_choose(tmp_path, version):
    data, h = base(version)
    path = saved(tmp_path, data)
    for select in ({"layer": "Walls"}, {"type": ["LINE", "CIRCLE"]}, {"text": "work*"}, {"block": "Door 900"}, {"window": [900, -100, 1100, 100]}, {"space": "paper"}, {"handle": h["door"]}, {"layer": "none"}):
        out = dxfquery.look(path, select=select)
        try:
            n = len(dxfedit.choose(dxfedit.Drawing(data), select))
        except dxfedit.EditError:
            n = 0
        assert out["matched"] == n and [t["handle"] for t in out["found"]] and out["returned"] == min(n, 50) or n == out["matched"] == 0
    door = dxfquery.look(path, select={"handle": h["door"]})["found"][0]
    assert door == {"type": "INSERT", "layer": "Doors", "handle": h["door"], "space": "model", "block": "Door 900", "at": [1000, 0], "rotate_deg": 90, "attributes": {"NUMBER": "D1"}}
    wall = dxfquery.look(path, select={"handle": h["wall"]})["found"][0]
    assert (wall["box"], wall["type"]) == ([0, 0, 6000, 0], "LINE")


def test_a_long_answer_is_cut_and_says_so(tmp_path):
    doc = ezdxf.new()
    for i in range(80):
        doc.modelspace().add_line((i, 0), (i, 1))
    doc.saveas(tmp_path / "many.dxf")
    out = dxfquery.look(tmp_path / "many.dxf", select={"type": "LINE"}, limit=20)
    assert (out["matched"], out["returned"], len(out["found"])) == (80, 20, 20)


def test_two_versions_are_compared(tmp_path):
    data, h = base()
    now, _ = dxfedit.apply(data, {"features": [{"id": "a", "op": "move", "select": {"handle": h["wall"]}, "by": [5, 0], "expect": 1}, {"id": "b", "op": "delete", "select": {"handle": h["dot"]}, "expect": 1}]})
    out = dxfquery.look(saved(tmp_path, now, "now.dxf"), compare_with=saved(tmp_path, data))
    assert sorted((c["change"], c["handle"]) for c in out["changes"]) == [("changed", h["wall"]), ("deleted", h["dot"])] and out["changed"] == 2


def test_a_select_or_file_that_is_none_says_why(tmp_path):
    data, _ = base()
    path = saved(tmp_path, data)
    for bad in ({"colour": 3}, {"window": [1, 2]}, {}):
        with pytest.raises(ValueError, match="select"):
            dxfquery.look(path, select=bad)
    with pytest.raises(ValueError, match="DWG"):
        dxfquery.look(saved(tmp_path, b"AC1032\0\0\0", "x.dxf"))


def test_the_tool_takes_a_path_or_a_job(tmp_path, monkeypatch):
    from unified_3d_modeling_engine import mcp_server
    data, _ = base()
    path = saved(tmp_path, data)
    assert mcp_server.query_dxf(path=str(path))["layers"]
    folder = tmp_path / "runs" / "t-x" / "verified"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({"document_type": "drafting", "outputs": {"model": "a.dxf"}}), encoding="utf-8")
    (folder / "a.dxf").write_bytes(data)
    monkeypatch.setattr(state, "RUNS", tmp_path / "runs")
    assert mcp_server.query_dxf(job_id="t-x")["layers"]
    for bad in ({}, {"path": str(path), "job_id": "t-x"}, {"path": "plan.dxf"}):
        with pytest.raises(ValueError):
            mcp_server.query_dxf(**bad)
