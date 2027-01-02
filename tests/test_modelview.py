"""The 3D viewer: what view_model hands to its page, compared with boxes, pipes and prisms whose size, place, name and colour the tests chose themselves."""
import base64
import json
import random
import struct
import sys
import zipfile

import numpy as np
import pytest

from unified_3d_modeling_engine import mcp_server, modelview, viewpages
from unified_3d_modeling_engine.state import ROOT

sys.path.insert(0, str(ROOT / "blender"))
sys.path.insert(0, str(ROOT / "sidecar"))
import glb  # noqa: E402
import threemf  # noqa: E402
from meshes import prism, turned  # noqa: E402


def things(seed, far=True):
    """Random prisms: {key: {"name", "verts" in mm, "faces", "colour"}}."""
    r = random.Random(seed)
    base = np.array([r.uniform(-1, 1) * 2e6, r.uniform(-1, 1) * 2e6, r.uniform(-50, 50) * 100]) * far
    out = {}
    for n in range(r.randint(1, 6)):
        w, d, h = (r.uniform(20, 4000) for _ in range(3))
        verts, faces = prism([(0, 0), (w, 0), (w, d), (w / 3, d * 1.5)], h)
        verts = np.asarray(turned(np.asarray(verts, float), r.uniform(0, 360)), float) + base + [r.uniform(-9000, 9000) for _ in range(3)]
        out[f"k{n}"] = {"name": f"Thing {n} é <i>", "verts": verts, "faces": np.asarray(faces), "colour": tuple(round(r.random(), 2) for _ in range(3))}
    return out


def unpack(view):
    """[(name, group, corners in mm where the model has them, triangles, colour of the first look)]."""
    out = []
    for t in view["things"]:
        v = np.frombuffer(base64.b64decode(t["verts"]), "<f4").reshape(-1, 3).astype(float) + view["origin"]
        f = np.concatenate([np.frombuffer(base64.b64decode(k[1]), "<u4").reshape(-1, 3) for k in t["looks"]])
        out.append((t["name"], t["group"], v, f, t["looks"][0][0]))
    return out


def volume(v, f):
    a, b, c = (v[f[:, i]] - v[0] for i in range(3))
    return abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def same(view, want, by=0.6, colours=True, names=True):
    got = unpack(view)
    assert len(got) == len(want)
    for (name, _, v, f, colour), t in zip(got, want.values()):
        assert not names or name == t["name"]
        assert np.allclose([v.min(0), v.max(0)], [t["verts"].min(0), t["verts"].max(0)], atol=by), name
        assert volume(v, f) == pytest.approx(volume(t["verts"], t["faces"]), rel=5e-3), name
        assert not colours or np.allclose(colour[:3], t["colour"], atol=0.02), name


@pytest.mark.parametrize("seed", range(8))
def test_a_glb_shows_every_thing_as_it_is(tmp_path, seed):
    want = things(seed)
    glb.write(tmp_path / "a.glb", want)
    same(modelview.build(tmp_path / "a.glb"), want)


@pytest.mark.parametrize("seed", range(10, 16))
def test_a_3mf_shows_every_thing_as_it_is(tmp_path, seed):
    want = things(seed, far=False)
    threemf.write(tmp_path / "a.3mf", want)
    same(modelview.build(tmp_path / "a.3mf"), want, colours=False)


def stl(path, want, text):
    rows = [t["verts"][f] for t in want.values() for f in t["faces"]]
    if text:
        path.write_text("solid a\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join("vertex %r %r %r\n" % tuple(map(float, p)) for p in t) + "endloop\nendfacet\n" for t in rows) + "endsolid a\n")
    else:
        path.write_bytes(b"solid but binary".ljust(80) + struct.pack("<I", len(rows)) + b"".join(struct.pack("<12fH", 0, 0, 0, *np.ravel(t), 0) for t in rows))


@pytest.mark.parametrize("text", [True, False])
@pytest.mark.parametrize("seed", range(20, 23))
def test_an_stl_shows_its_body(tmp_path, seed, text):
    one = dict([next(iter(things(seed, far=False).items()))])
    stl(tmp_path / "a.stl", one, text)
    same(modelview.build(tmp_path / "a.stl"), one, colours=False, names=False)


@pytest.mark.parametrize("seed", range(30, 33))
def test_a_step_assembly_shows_its_parts_by_name(tmp_path, seed):
    from build123d import Box, Color, Compound, Pos, export_step
    r, parts, want = random.Random(seed), [], {}
    for n in range(3):
        size, at, c = [r.uniform(5, 400) for _ in range(3)], [r.uniform(-900, 900) for _ in range(3)], [round(r.random(), 2) for _ in range(3)]
        b = Pos(*at) * Box(*size)
        b.label, b.color = f"Part {n}", Color(*c)
        parts.append(b)
        want[n] = (f"Part {n}", np.array(at) - np.array(size) / 2, np.array(at) + np.array(size) / 2, c)
    export_step(Compound(label="All", children=parts), str(tmp_path / "a.step"))
    got = unpack(modelview.build(tmp_path / "a.step"))
    for (name, _, v, _, colour), (wanted, low, high, c) in zip(got, want.values(), strict=True):
        assert name == wanted and np.allclose([v.min(0), v.max(0)], [low, high], atol=0.01) and np.allclose(colour[:3], c, atol=0.02)


def test_a_building_shows_its_elements_by_class_and_not_its_holes_and_rooms():
    import ifcopenshell
    f = ifcopenshell.open(str(ROOT / "samples" / "small-office.ifc"))
    got = unpack(modelview.build(ROOT / "samples" / "small-office.ifc"))
    walls = {w.Name for w in f.by_type("IfcWall")}
    assert {n for n, g, *_ in got if g in ("Wall", "WallStandardCase")} == walls
    assert not {g for _, g, *_ in got} & {"OpeningElement", "Space"}
    low, high = (x([y([v[:, 2].min(), v[:, 2].max()]) for *_, v, _, _ in got]) for x, y in ((min, min), (max, max)))
    assert -1000 < low < high < 20000  # mm


PCF = """UNITS-BORE MM
UNITS-CO-ORDS MM
PIPELINE-REFERENCE Feed
PIPE
    END-POINT {0} 0 0 100
    END-POINT {1} 0 0 100
ELBOW
    END-POINT {1} 0 0 100
    END-POINT {2} 152 0 100
    CENTRE-POINT {2} 0 0
VALVE
    END-POINT {2} 152 0 100
    END-POINT {2} 452 0 100
    NAME V-1
TEE
    END-POINT {2} 452 0 100
    END-POINT {2} 662 0 100
    CENTRE-POINT {2} 557 0
    BRANCH1-POINT {2} 557 98 80
SUPPORT
    CO-ORDS {0} 0 0 100
"""


@pytest.mark.parametrize("x", [0, 41234])
def test_a_pcf_shows_its_line_piece_by_piece(tmp_path, x):
    (tmp_path / "a.pcf").write_text(PCF.format(x, x + 2000, x + 2152))
    got = {n: (v, g) for n, g, v, *_ in unpack(modelview.build(tmp_path / "a.pcf"))}
    od = 114.3
    assert np.allclose([got["Pipe 1"][0].min(0), got["Pipe 1"][0].max(0)], [[x, -od / 2, -od / 2], [x + 2000, od / 2, od / 2]], atol=1.5)
    bend = got["Elbow 1"][0]
    assert np.allclose([bend.min(0)[1], bend.max(0)[0]], [-od / 2, x + 2152 + od / 2], atol=1.5)
    assert got["V-1"][1] == "Valves" and got["Tee 1"][0][:, 2].max() == pytest.approx(98, abs=0.1)


def test_inches_in_a_pcf(tmp_path):
    (tmp_path / "a.pcf").write_text("UNITS-BORE INCH\nUNITS-CO-ORDS INCH\nPIPELINE-REFERENCE A\nPIPE\n    END-POINT 0 0 0 4\n    END-POINT 10 0 0 4\n")
    v = unpack(modelview.build(tmp_path / "a.pcf"))[0][2]
    assert np.ptp(v, axis=0) == pytest.approx([254, 114.3, 114.3], abs=1.5)


def test_moved_things_are_noticed(tmp_path):
    want = things(3)
    glb.write(tmp_path / "a.glb", want)
    want["k0"]["verts"] = want["k0"]["verts"] + [0, 0, 2]
    with pytest.raises(AssertionError):
        same(modelview.build(tmp_path / "a.glb"), want)


def test_edges_are_where_the_shape_turns(tmp_path):
    verts, faces = prism([(0, 0), (100, 0), (100, 50), (0, 50)], 30)
    glb.write(tmp_path / "a.glb", {"a": {"name": "Box", "verts": verts, "faces": faces}})
    t = modelview.build(tmp_path / "a.glb")["things"][0]
    assert len(base64.b64decode(t["edges"])) // 8 == 12


@pytest.mark.parametrize("name,data,says", [
    ("a.glb", b"glTF" + bytes(20), "can't be read"), ("a.stl", b"hello", "can't be read"), ("a.3mf", b"PK", "can't be read"),
    ("a.step", b"ISO-10303-21;", "can't be read"), ("a.ifc", b"nothing", "can't be read"), ("a.pcf", b"PIPE\n", "nothing to show")])
def test_a_broken_file_is_an_error_in_plain_words(tmp_path, name, data, says):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(ValueError, match=says):
        modelview.load(tmp_path / name)


def test_a_3mf_cannot_define_its_own_entities(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.3mf", "w") as z:
        z.writestr("3D/3dmodel.model", '<!DOCTYPE a [<!ENTITY b SYSTEM "file:///c:/windows/win.ini">]><model>&b;</model>')
    with pytest.raises(ValueError, match="can't be read"):
        modelview.load(tmp_path / "a.3mf")


def test_the_page_holds_the_model_and_names_stay_data(tmp_path):
    glb.write(tmp_path / "a.glb", {"a": things(1)["k0"] | {"name": "</script><script>alert(1)</script>"}})
    page = viewpages.page("model", modelview.load(tmp_path / "a.glb"))
    assert "alert(1)</script>" not in page and "alert(1)" in page and "<!--chat-->" not in page


def test_the_chat_gets_it_in_parts(tmp_path, monkeypatch):
    glb.write(tmp_path / "a.glb", things(6))
    monkeypatch.setattr(viewpages, "PART", 400)
    get = lambda n: json.loads(mcp_server.viewer_data(path=str(tmp_path / "a.glb"), part=n))  # noqa: E731
    first = get(0)
    assert json.loads("".join([first["text"]] + [get(n)["text"] for n in range(1, first["parts"])])) == modelview.build(tmp_path / "a.glb")


@pytest.mark.parametrize("bad", [{}, {"path": "a.glb"}, {"path": "C:/x/a.dwg"}, {"path": "C:/x/a.glb", "job_id": "b"}])
def test_it_takes_one_model(bad):
    with pytest.raises(ValueError):
        mcp_server.view_model(**bad)


def test_a_relative_path_is_found(tmp_path, monkeypatch):
    glb.write(tmp_path / "a.glb", things(2))
    monkeypatch.chdir(tmp_path)
    assert modelview.load("a.glb")["things"]


@pytest.mark.parametrize("name", ["small-office.ifc", "tank-dn100.step"])
def test_a_file_that_was_cut_off_is_said(tmp_path, name):
    raw = (ROOT / "samples" / name).read_bytes()
    (tmp_path / name).write_bytes(raw[:len(raw) * 2 // 3])
    with pytest.raises(ValueError, match="can't be read"):
        modelview.load(tmp_path / name)


def test_a_saved_page_never_replaces_another_file(tmp_path, monkeypatch):
    monkeypatch.setattr(viewpages.render, "_headless", lambda *a: (_ for _ in ()).throw(OSError("no browser here")))
    glb.write(tmp_path / "a.glb", things(1))
    (tmp_path / "mine.html").write_text("<p>my page</p>")
    with pytest.raises(ValueError, match="already"):
        mcp_server.view_model(path=str(tmp_path / "a.glb"), save_page_as=str(tmp_path / "mine.html"))
    assert (tmp_path / "mine.html").read_text() == "<p>my page</p>"
    for _ in range(2):  # its own page may be made again
        mcp_server.view_model(path=str(tmp_path / "a.glb"), save_page_as=str(tmp_path / "new.html"))


def test_a_read_only_server_saves_no_page_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIFIED_3D_MODE", "read_only")
    glb.write(tmp_path / "a.glb", things(1))
    with pytest.raises(ValueError, match="read_only"):
        mcp_server.view_model(path=str(tmp_path / "a.glb"), save_page_as=str(tmp_path / "new.html"))
    assert not (tmp_path / "new.html").exists()
