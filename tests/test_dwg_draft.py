"""Drafting's drawings as DWG by the project's own engine: single lines, blocks with attributes, linked dimensions and their styles, patterns. What comes back
through the separate reader has to look the same, thing by thing, in every block too; a file with something changed has to be refused."""
import io
import json
import random
import subprocess
import sys

import ezdxf
import pytest
from draftfiles import VERSIONS, base, random_job
from test_dxf import ROOT

from unified_3d_modeling_engine import dwg, dwgread, system, tools

sys.path.insert(0, str(ROOT / "sidecar"))
import check_draft  # noqa: E402
import draftcheck  # noqa: E402
import draftnew  # noqa: E402

try:
    OWN = {"kind": "own", "to_dwg": [system.engine()], "to_dxf": []}
except ValueError as e:
    pytest.skip(str(e), allow_module_level=True)


def made(folder, data):
    """What is wrong with the DWG of a DXF file, as the check of a job says it."""
    (folder / "a.dxf").write_bytes(data)
    dwg.write(folder, OWN, files=[folder / "a.dxf"])
    return check_draft.dwg(folder, "a.dxf", draftcheck.load(data)[0])[0]


@pytest.mark.parametrize("seed", range(8))
def test_new_drawings_come_back_the_same(tmp_path, seed):
    assert made(tmp_path, draftnew.write(random_job(seed))) == []


def test_the_example_comes_back_the_same(tmp_path):
    assert made(tmp_path, draftnew.write(json.loads((ROOT / "jobs/examples/demo-shop-plan-r1.json").read_text(encoding="utf-8")))) == []


@pytest.mark.parametrize("version", VERSIONS)
def test_files_of_others_come_back_the_same(tmp_path, version):
    assert made(tmp_path, base(version, rough=True)[0]) == []


def test_what_it_cannot_write_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(dwg, "installed", lambda *a, **k: None)  # a converter would step in
    doc = ezdxf.new("R2010", setup=True)
    doc.modelspace().add_ray((0, 0), (1, 0))
    s = io.StringIO()
    doc.write(s)
    with pytest.raises(OSError, match="RAY"):
        made(tmp_path, s.getvalue().encode())


def test_every_kind_of_dimension_and_leaders(tmp_path):
    doc = ezdxf.new("R2010", setup=True)
    m = doc.modelspace()
    for d in (m.add_radius_dim((1, 2), radius=5, angle=30), m.add_diameter_dim((3, 4), radius=6, angle=200), m.add_angular_dim_2l((5, 5), ((0, 0), (4, 1)), ((0, 0), (1, 4))),
              m.add_angular_dim_3p((9, 9), (0, 0), (8, 1), (1, 8)), m.add_ordinate_x_dim((3, 7), (0, 5)), m.add_ordinate_y_dim((3, 7), (6, 0)),
              m.add_linear_dim((0, 30), (0, 0), (20, 5), angle=20), m.add_aligned_dim((0, 0), (9, 5), 3)):
        d.render()
    m.add_leader([(0, 0), (5, 5), (9, 5)], dimstyle="EZDXF", dxfattribs={"path_type": 1, "color": 3})
    m.add_leader([(1, 0), (5, 9)], dxfattribs={"has_arrowhead": 0})
    curve = m.add_hatch(color=2).paths.add_edge_path()
    curve.add_spline(control_points=[(0, 0), (5, 9), (9, 2), (12, 0)], degree=3, knot_values=[0, 0, 0, 0, 1, 1, 1, 1])
    curve.add_line((12, 0), (0, 0))
    s = io.StringIO()
    doc.write(s)
    data = s.getvalue().encode()
    assert made(tmp_path, data) == []
    for change in (lambda x: x.query("DIMENSION")[2].dxf.__setattr__("defpoint5", (1, 1)), lambda x: x.query("DIMENSION")[4].dxf.__setattr__("dimtype", 6 | 32),
                   lambda x: x.query("LEADER")[1].dxf.__setattr__("has_arrowhead", 1), lambda x: x.query("DIMENSION")[0].dxf.__setattr__("leader_length", 4)):
        now = draftcheck.load(data)[0]
        change(now.modelspace())
        assert check_draft.dwg(tmp_path, "a.dxf", now)[0]


def test_things_out_of_the_ordinary(tmp_path):
    """Widths, thickness, a mirrored plane, heights above the plane, rows of a block, a rational curve, a second outline."""
    doc = ezdxf.new("R2010", setup=True)
    m, on = doc.modelspace(), {"extrusion": (0, 0, -1), "thickness": 3}
    m.add_lwpolyline([(0, 0, 1, 2, 0.5), (10, 0, 0, 0, 0), (10, 10, 3, 1, -1)], close=True, dxfattribs={"elevation": 7, **on})
    m.add_lwpolyline([(0, 0), (5, 5)], dxfattribs={"const_width": 2, "flags": 128})
    m.add_line((0, 0, 1), (5, 5, 2), dxfattribs={"thickness": 2})
    for add in (lambda d: m.add_circle((1, 2, 3), 4, d), lambda d: m.add_arc((1, 2, 3), 4, 20, 300, dxfattribs=d), lambda d: m.add_text("mirror", dxfattribs=d).set_placement((3, 4, 5)),
                lambda d: m.add_solid([(0, 0, 2), (1, 0, 2), (0, 1, 2)], d), lambda d: m.add_polyline2d([(0, 0, 1, 1, 0.3), (4, 0, 0, 0, 0)], format="xyseb", dxfattribs=d)):
        add(dict(on))
        add({})
    b = doc.blocks.new("Bolt", base_point=(1, 1))
    b.add_circle((0, 0), 1)
    m.add_blockref("Bolt", (5, 5), {"row_count": 2, "column_count": 3, "row_spacing": 10, "column_spacing": 20, "xscale": 1, "yscale": -1, "zscale": 2, "rotation": 30})
    m.add_blockref("Bolt", (5, 5, 6), {"xscale": 2, "yscale": 3, **{"extrusion": (0, 0, -1)}})
    m.add_rational_spline([(0, 0), (1, 5, 2), (5, 5), (9, 0)], weights=[1, 2, 1, 1])
    m.add_ellipse((3, 3, 3), (0, 5), 0.3, 1, 5)
    h = m.add_hatch(color=3, dxfattribs={"extrusion": (0, 0, -1), "elevation": (0, 0, 4)})
    h.set_pattern_fill("BRICK", scale=0.5, angle=20)
    h.paths.add_polyline_path([(0, 0), (9, 0, 0.5), (9, 9)])
    h.paths.add_polyline_path([(5, 1), (6, 1), (6, 2)], flags=16)
    e = m.add_hatch(color=2).paths.add_edge_path()
    e.add_ellipse((0, 0), (5, 1), 0.4, 0, 180)
    e.add_line((-5, -1), (5, 1))
    s = io.StringIO()
    doc.write(s)
    assert made(tmp_path, s.getvalue().encode()) == []


def test_a_dimension_keeps_its_style(tmp_path):
    job = {"units": "mm", "layers": [{"name": "Sizes"}], "features": [{"id": "d", "op": "dimension", "layer": "Sizes", "from": [0, 0], "to": [400, 0], "line_at": [0, -50],
                                                                       "direction": "horizontal", "text_height": 12, "decimals": 1}]}
    assert made(tmp_path, draftnew.write(job)) == []
    doc = draftcheck.load((tmp_path / dwg.BACK / "a.dxf").read_bytes())[0]
    d = doc.modelspace().query("DIMENSION").first
    style = doc.dimstyles.get(d.dxf.dimstyle).dxf
    assert d.dxf.actual_measurement == 400 and d.dxf.dimtype & 32 and [style.dimtxt, style.dimdec, style.dimasz, style.dimtad, style.dimgap, style.dimdsep, style.dimtxsty] == [
        12, 1, pytest.approx(9.6), 1, pytest.approx(4.2), 46, "Standard"]


FAULTS = {
    "a line in a block": lambda d: d.blocks.get("Door 900").query("LINE CIRCLE ARC LWPOLYLINE TEXT HATCH").first.destroy(),
    "an attribute": lambda d: setattr(d.modelspace().query("INSERT")[0].attribs[0].dxf, "text", "D99") if d.modelspace().query("INSERT")[0].attribs else setattr(
        next(i for i in d.modelspace().query("INSERT") if i.attribs).attribs[0].dxf, "text", "D99"),
    "a turned block": lambda d: setattr(d.modelspace().query("INSERT")[0].dxf, "rotation", 12),
    "a dimension's number": lambda d: setattr(d.modelspace().query("DIMENSION")[0].get_geometry_block().query("MTEXT").first, "text", "12"),
    "a dimension's length": lambda d: setattr(d.modelspace().query("DIMENSION")[0].dxf, "actual_measurement", 12),
    "a dimension's arrow size": lambda d: setattr(d.dimstyles.get(d.modelspace().query("DIMENSION")[0].dxf.dimstyle).dxf, "dimasz", 12),
    "a pattern": lambda d: setattr(next(h for h in d.modelspace().query("HATCH") if h.pattern).pattern.lines[0], "angle", 11),
    "a layer's colour": lambda d: setattr(d.layers.get("Marked").dxf, "color", 9),
    "the order": lambda d: d.modelspace().entity_space.entities.reverse(),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_the_check_sees_what_differs(tmp_path, fault):
    job = random_job(3)
    job["layers"].append({"name": "Marked", "color": 4})
    job["features"] += [{"id": "p", "op": "hatch", "layer": "Marked", "points": [[0, 0], [900, 0], [0, 900]], "pattern": "ANSI31", "scale": 20}]
    good = draftnew.write(job)
    assert made(tmp_path, good) == []
    doc = draftcheck.load(good)[0]
    FAULTS[fault](doc)
    for space in (doc.modelspace(), *doc.blocks):
        space.purge()
    assert check_draft.dwg(tmp_path, "a.dxf", doc)[0]


def test_a_changed_file_is_refused(tmp_path):
    made(tmp_path, draftnew.write(random_job(5)))
    good, r, missed = (tmp_path / "a.dwg").read_bytes(), random.Random(1), []
    first, bad = dwgread.read(tmp_path / "a.dwg"), tmp_path / "bad.dwg"
    for _ in range(100):
        i = r.randrange(len(good))
        bad.write_bytes(good[:i] + bytes([good[i] ^ 1 << r.randrange(8)]) + good[i + 1:])
        try:
            if dwgread.read(bad) != first:
                missed.append(i)
        except ValueError:
            pass
    assert not missed


REFEREE = tools.program("libredwg", "dwg2dxf")


@pytest.mark.skipif(not REFEREE, reason="LibreDWG isn't installed")
@pytest.mark.parametrize("seed", [40, 41, 42, "R2018"])
def test_libredwg_reads_them_without_a_word(tmp_path, seed):
    assert made(tmp_path, base(seed)[0] if isinstance(seed, str) else draftnew.write(random_job(seed))) == []
    out = tmp_path / "libre.dxf"
    said = subprocess.run([REFEREE, "-y", "-o", str(out), str(tmp_path / "a.dwg")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert "ERROR" not in said.stderr + said.stdout and out.is_file()


def test_an_installed_converter_takes_what_the_engine_refuses(tmp_path, monkeypatch):
    from test_dwg import converter
    monkeypatch.setattr(dwg, "installed", lambda *a, **k: converter(tmp_path, "oda"))
    doc = ezdxf.new("R2010", setup=True)
    doc.modelspace().add_ray((0, 0), (1, 0))
    doc.saveas(tmp_path / "a.dxf")
    assert dwg.write(tmp_path, OWN, files=[tmp_path / "a.dxf"]) == ["a.dwg"]
    assert (tmp_path / dwg.BACK / "a.dxf").is_file()
