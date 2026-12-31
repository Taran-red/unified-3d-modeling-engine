"""Drawings as DWG by an installed converter instead of the project's own engine (test_dwg_own.py): finding it, running it, and reading the result
back. No converter is needed: small stand-ins take its place, which only copy the file."""
import json
import sys
from pathlib import Path

import pytest

from test_dxf import ROOT, SHEET, dxf  # noqa: F401
from unified_3d_modeling_engine import dwg, schema, supervisor

FAKE = '''import pathlib, shutil, sys
a = sys.argv[1:]
MODE
'''
ODA = 'src, out, version, kind, deep, audit, names = a\nfor p in pathlib.Path(src).glob(names):\n    shutil.copy(p, pathlib.Path(out) / (p.stem + "." + kind.lower()))'
LIBRE = 'shutil.copy(a[-1], a[a.index("-o") + 1])'


def converter(tmp_path, kind, body=None):
    script = tmp_path / f"{kind}.py"
    script.write_text(FAKE.replace("MODE", body or (ODA if kind == "oda" else LIBRE)), encoding="utf-8")
    run = [sys.executable, str(script)]
    return {"kind": kind, "to_dwg": run, "to_dxf": run}


@pytest.fixture
def sheets(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir()
    for n in ("drawing-plan", "drawing-section a"):
        (folder / f"{n}.svg").write_text(SHEET, encoding="utf-8")
    dxf.write(folder)
    return folder


@pytest.mark.parametrize("kind", ["oda", "libredwg"])
def test_every_dxf_gets_a_dwg_and_is_read_back(sheets, tmp_path, kind):
    assert dwg.write(sheets, converter(tmp_path, kind)) == ["drawing-plan.dwg", "drawing-section a.dwg"]
    for n in ("drawing-plan", "drawing-section a"):
        assert (sheets / dwg.BACK / f"{n}.dxf").read_bytes() == (sheets / f"{n}.dxf").read_bytes() == (sheets / f"{n}.dwg").read_bytes()


@pytest.mark.parametrize("kind", ["oda", "libredwg"])
def test_a_converter_that_makes_nothing_is_an_error(sheets, tmp_path, kind):
    with pytest.raises(OSError, match="drawing-plan"):
        dwg.write(sheets, converter(tmp_path, kind, "print('cannot do this'); sys.exit(1)"))


def test_where_it_looks(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIFIED_3D_TOOLS", str(tmp_path / "none"))
    oda = tmp_path / "ODA" / "ODAFileConverter 27.1.0" / "ODAFileConverter.exe"
    oda.parent.mkdir(parents=True)
    oda.write_text("")
    none = lambda name: None  # noqa: E731

    def missing():
        raise ValueError("not built")
    assert dwg.find({}, none, [str(oda)], missing) == {"kind": "oda", "to_dwg": [str(oda)], "to_dxf": [str(oda)]}
    assert dwg.find({}, none, [], missing) is None
    assert dwg.find({}, lambda n: f"/usr/bin/{n}" if n in ("dxf2dwg", "dwg2dxf") else None, [], missing)["to_dxf"] == ["/usr/bin/dwg2dxf"]
    assert dwg.find({}, lambda n: "/usr/bin/dxf2dwg" if n == "dxf2dwg" else None, [], missing) is None, "it couldn't be read back"
    assert dwg.find({"UNIFIED_3D_DWG_CONVERTER": str(oda)}, none, [])["kind"] == "oda"
    assert dwg.find({}, none, [str(oda)], lambda: "engine")["kind"] == "own"


def job(**outputs):
    j = json.loads((ROOT / "jobs/examples/demo-column-r2.json").read_text(encoding="utf-8"))
    j["outputs"].update(outputs)
    return j


def test_a_job_that_asks_for_dwg_where_nothing_can_make_it_is_refused(monkeypatch):
    monkeypatch.setattr(dwg, "find", lambda: None)
    wants = job(dwg=True, drawings=True)
    assert "engine" in " ".join(schema.report(wants)["problems"]) and supervisor.run_job(wants)["status"] == "rejected"
    assert not schema.report(job(drawings=True))["problems"]
    monkeypatch.setattr(dwg, "find", lambda: {"kind": "oda"})
    assert not schema.report(wants)["problems"]
    assert "drawings" in " ".join(schema.report(job(dwg=True, drawings=False))["problems"])


@pytest.mark.parametrize("kind", ["part", "assembly", "flow", "electrical"])
def test_the_other_kinds_of_job_know_it_too(kind):
    assert json.loads((ROOT / f"schemas/{kind}.schema.json").read_text(encoding="utf-8"))["properties"]["outputs"]["properties"]["dwg"]["type"] == "boolean"
