"""Changing somebody's DXF file: what is asked changes, and everything else stays byte for byte."""
import math
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sidecar"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dxfedit  # noqa: E402
from draftfiles import VERSIONS, base, load, records  # noqa: E402

near = lambda *v: pytest.approx(v, abs=1e-6)  # noqa: E731


def run(data, *features, layers=()):
    out, _ = dxfedit.apply(data, {"layers": list(layers), "features": [{"id": f"f{i}", **f} for i, f in enumerate(features)]})
    return out


def by(handle):
    return {"handle": handle}


def differing(a, b):
    """(records only in a, records only in b), $HANDSEED left out."""
    x, y = Counter(records(a)), Counter(records(b))
    keep = lambda r: b"$HANDSEED" not in r  # noqa: E731
    return [r for r in (x - y).elements() if keep(r)], [r for r in (y - x).elements() if keep(r)]


@pytest.fixture(params=[(v, r) for v in VERSIONS for r in (False, True)], ids=lambda p: f"{p[0]}-{'rough' if p[1] else 'plain'}")
def file(request):
    return base(*request.param)


def test_nothing_asked_is_nothing_changed(file):
    assert run(file[0]) == file[0]


def test_a_line_is_moved_and_only_its_record_changes(file):
    data, h = file
    out = run(data, {"op": "move", "select": by(h["wall"]), "by": [10.5, -20], "expect": 1})
    line = load(out).entitydb[h["wall"]]
    assert (line.dxf.start.x, line.dxf.start.y, line.dxf.end.x) == near(10.5, -20, 6010.5)
    assert [len(x) for x in differing(data, out)] == [1, 1]


def test_a_block_is_moved_with_its_attributes(file):
    data, h = file
    out = run(data, {"op": "move", "select": {"type": "INSERT", "layer": "doors", "window": [3900, -10, 4100, 10]}, "by": [500, 0], "expect": 1})
    was, now = load(data).entitydb[h["door2"]], load(out).entitydb[h["door2"]]
    assert now.dxf.insert.x == pytest.approx(4500) and now.attribs[0].dxf.insert.x == pytest.approx(was.attribs[0].dxf.insert.x + 500)
    assert load(out).entitydb[h["door"]].dxf.insert.x == pytest.approx(1000)


def test_a_block_is_turned_with_its_attributes(file):
    data, h = file
    out = run(data, {"op": "rotate", "select": by(h["door"]), "about": [0, 0], "angle_deg": 90, "expect": 1})
    was, now = load(data).entitydb[h["door"]], load(out).entitydb[h["door"]]
    assert now.dxf.rotation % 360 == pytest.approx(180) and (now.dxf.insert.x, now.dxf.insert.y) == near(0, 1000)
    a, b = was.attribs[0].dxf, now.attribs[0].dxf
    assert (b.insert.x, b.insert.y) == near(-a.insert.y, a.insert.x) and (b.rotation - a.rotation) % 360 == pytest.approx(90)


def test_an_old_polyline_moves_with_its_points(file):
    data, h = file
    now = load(run(data, {"op": "move", "select": by(h["old"]), "by": [1, 2], "expect": 1})).entitydb[h["old"]]
    assert [(v.dxf.location.x, v.dxf.location.y) for v in now.vertices] == [near(1, 5002), near(1001, 5002), near(1001, 6002)]


def test_an_arc_is_turned(file):
    data, h = file
    now = load(run(data, {"op": "rotate", "select": by(h["bend"]), "about": [6000, 2000], "angle_deg": 30, "expect": 1})).entitydb[h["bend"]]
    assert (now.dxf.start_angle % 360, now.dxf.end_angle % 360) == near(300, 120)


def test_copies_get_their_own_handles_and_leave_the_original(file):
    data, h = file
    out = run(data, {"op": "copy", "select": {"block": "door 900"}, "by": [0, 7000], "times": 2, "expect": 2})
    doc = load(out)
    got = sorted((round(i.dxf.insert.x), round(i.dxf.insert.y), i.attribs[0].dxf.text) for i in doc.modelspace().query("INSERT"))
    assert got == [(1000, 0, "D1"), (1000, 7000, "D1"), (1000, 14000, "D1"), (4000, 0, "D2"), (4000, 7000, "D2"), (4000, 14000, "D2")]
    handles = [e.dxf.handle for e in doc.entitydb.values()]
    assert len(handles) == len(set(handles)) and differing(data, out)[0] == []


def test_a_thing_is_deleted_and_what_pointed_at_it_forgets_it(file):
    data, h = file
    out = run(data, {"op": "delete", "select": by(h["wall"]), "expect": 1})
    assert h["wall"] not in load(out).entitydb and h["column"] in load(out).entitydb
    assert not any(line.strip() == h["wall"].encode() for r in records(out) for line in r.split(b"\n")[1::2] if b"$HANDSEED" not in r)


def test_a_thing_goes_to_a_new_layer(file):
    data, h = file
    out = run(data, {"op": "change_layer", "select": by(h["column"]), "layer": "Steel", "expect": 1}, layers=[{"name": "Steel", "color": 1, **({} if load(data).dxfversion == "AC1009" else {"lineweight_mm": 0.5})}])
    doc = load(out)
    assert doc.entitydb[h["column"]].dxf.layer == "Steel" and doc.layers.get("Steel").dxf.color == 1 and doc.layers.get("Walls").dxf.color == 7


def test_line_weights_are_refused_for_a_file_without_them():
    with pytest.raises(dxfedit.EditError, match="line weights"):
        run(base("R12")[0], layers=[{"name": "Steel", "lineweight_mm": 0.5}])


def test_words_are_replaced_and_the_rest_of_the_text_stays(file):
    data, h = file
    out = run(data, {"op": "replace_text", "select": {"text": "workshop*"}, "find": "Work", "replace": "Größe ", "expect": 1})
    assert load(out).entitydb[h["name"]].dxf.text == "Größe shop %%c40" and [len(x) for x in differing(data, out)] == [1, 1]


def test_signs_in_a_text_are_found_as_they_are_seen(file):
    data, h = file
    out = run(data, {"op": "replace_text", "select": {"text": "workshop ø40"}, "find": "shop Ø4", "replace": "shop 100 %% Ø5", "expect": 1})
    assert load(out).entitydb[h["name"]].plain_text() == "Workshop 100 %% Ø50"


def test_copies_are_drawn_in_the_order_of_the_originals(file):
    data, h = file
    out = run(data, {"op": "copy", "select": {"handle": [h["wall"], h["column"]]}, "by": [0, 9000], "times": 2, "expect": 2})
    assert [e.dxftype() for e in list(load(out).modelspace())[-4:]] == ["LINE", "CIRCLE", "LINE", "CIRCLE"]


def test_an_attribute_says_something_else(file):
    data, h = file
    out = run(data, {"op": "set_attribute", "select": {"block": "Title", "space": "paper"}, "tag": "REV", "value": "B", "expect": 1})
    title = load(out).entitydb[h["title"]]
    assert {a.dxf.tag: a.dxf.text for a in title.attribs} == {"REV": "B", "DATE": "2026-01-01"}


def test_a_layer_gets_another_name_everywhere(file):
    data, h = file
    doc = load(run(data, {"op": "rename_layer", "from": "doors", "to": "Türen"}))
    assert "Türen" in doc.layers and "Doors" not in doc.layers and doc.entitydb[h["door"]].dxf.layer == "Türen"
    assert {e.dxf.layer for e in doc.blocks.get("Door 900")} == {"0", "Türen", "Text"}


def test_a_dimension_moves_with_its_picture(file):
    data, h = file
    was, now = load(data), load(run(data, {"op": "move", "select": by(h["size"]), "by": [100, 200], "expect": 1}))
    a, b = was.entitydb[h["size"]], now.entitydb[h["size"]]
    assert (b.dxf.defpoint2.x, b.dxf.defpoint3.x, b.dxf.defpoint.y) == near(100, 6100, -600)
    ends = lambda doc, d: sorted((round(x.dxf.start.x, 6), round(x.dxf.start.y, 6)) for x in doc.blocks.get(d.dxf.geometry).query("LINE"))  # noqa: E731
    assert ends(now, b) == [near(x + 100, y + 200) for x, y in ends(was, a)]


def test_things_are_added(file):
    data, h = file
    out = run(data, {"op": "line", "layer": "Walls", "from": [1, 2], "to": [3, 4]}, {"op": "circle", "layer": "Walls", "center": [5, 6], "radius": 7},
              {"op": "arc", "layer": "New", "center": [0, 0], "radius": 5, "from_deg": 10, "to_deg": 80}, {"op": "text", "layer": "New", "at": [9, 9], "text": "Größe 5 %", "height": 3, "align": "middle_center"},
              {"op": "polyline", "layer": "New", "points": [[0, 0, 1], [10, 0], [10, 10]], "closed": True},
              {"op": "insert", "layer": "Doors", "block": "Door 900", "at": [100, 200], "rotate_deg": 90, "scale": 2, "attributes": {"NUMBER": "D9"}}, layers=[{"name": "New"}])
    doc = load(out)
    m = doc.modelspace()
    new = [e for e in m if e.dxf.handle not in {x.dxf.handle for x in load(data).modelspace()}]
    assert [e.dxftype() for e in new] == ["LINE", "CIRCLE", "ARC", "TEXT", "POLYLINE" if doc.dxfversion == "AC1009" else "LWPOLYLINE", "INSERT"]
    assert [e.dxf.layer for e in new] == ["Walls", "Walls", "New", "New", "New", "Doors"]
    assert new[3].plain_text() == "Größe 5 %" and new[3].get_placement()[1].x == pytest.approx(9)
    a = new[5].attribs[0]
    assert a.dxf.get("text_generation_flag", 0) == 0  # code 71 of a definition is its kind in files since 2018, and in a text: written backwards
    assert a.dxf.text == "D9" and (a.dxf.insert.x, a.dxf.insert.y, a.dxf.height) == near(100 - 600, 200 + 600, 300)
    assert differing(data, out)[0] == []


@pytest.fixture(scope="module", params=[False, True], ids=["plain", "rough"])
def rich(request):
    return base("R2010", request.param)


def test_an_outline_with_arcs_is_turned(rich):
    data, h = rich
    now = load(run(data, {"op": "rotate", "select": by(h["room"]), "about": [0, 0], "angle_deg": 90, "expect": 1})).entitydb[h["room"]]
    assert [tuple(p) for p in now.get_points("xyb")][2] == near(-1000, 6000, 1)


def test_a_mirrored_outline_moves_the_way_it_is_seen(rich):
    data, h = rich
    seen = lambda d: [(p.x, p.y) for p in d.entitydb[h["mirrored"]].vertices_in_wcs()]  # noqa: E731
    out = run(data, {"op": "move", "select": by(h["mirrored"]), "by": [100, 10], "expect": 1})
    assert seen(load(out)) == [near(x + 100, y + 10) for x, y in seen(load(data))]
    turned = run(data, {"op": "rotate", "select": by(h["mirrored"]), "about": [100, 0], "angle_deg": 90, "expect": 1})
    assert seen(load(turned)) == [near(100 - y, x - 100) for x, y in seen(load(data))]


@pytest.mark.parametrize("name", ["hatch", "edges"])
@pytest.mark.parametrize("change", [{"op": "move", "by": [100, 10]}, {"op": "rotate", "about": [2000, 500], "angle_deg": 37}])
def test_a_hatch_goes_where_it_should(rich, name, change):
    from ezdxf import path
    from ezdxf.math import Matrix44
    from shapely import LineString
    data, h = rich
    move = Matrix44.translate(100, 10, 0) if change["op"] == "move" else Matrix44.chain(Matrix44.translate(-2000, -500, 0), Matrix44.z_rotate(math.radians(37)), Matrix44.translate(2000, 500, 0))
    outline = lambda e: [v for p in path.from_hatch(e) for v in p.flattening(1)]  # noqa: E731
    was, now = load(data).entitydb[h[name]], load(run(data, {**change, "select": by(h[name]), "expect": 1})).entitydb[h[name]]
    ring = lambda points: LineString([(v.x, v.y) for v in points])  # noqa: E731
    want, got = ring([move.transform(v) for v in outline(was)]), ring(outline(now))
    assert want.length > 1000 and want.hausdorff_distance(got) < 1.5  # arcs are cut into other pieces, each within 1 of the arc
    assert [want.coords[0], want.coords[-1]] == [near(*got.coords[0]), near(*got.coords[-1])]
    if name == "hatch" and change["op"] == "rotate":
        assert (now.pattern.lines[0].angle - was.pattern.lines[0].angle) % 360 == pytest.approx(37)
        assert now.pattern.lines[0].offset.isclose(was.pattern.lines[0].offset.rotate_deg(37), abs_tol=1e-6)


def test_ellipses_and_splines_are_turned(rich):
    data, h = rich
    doc = load(run(data, {"op": "rotate", "select": {"handle": [h["oval"], h["curve"]]}, "about": [0, 0], "angle_deg": 90, "expect": 2}))
    oval, curve = doc.entitydb[h["oval"]].dxf, doc.entitydb[h["curve"]]
    assert (oval.center.x, oval.center.y, oval.major_axis.x, oval.major_axis.y) == near(0, 8000, -100, 500) and tuple(curve.control_points[1])[:2] == near(-400, 9500)


def test_words_in_formatted_text_are_replaced_and_its_formatting_stays(rich):
    data, h = rich
    find = {"op": "replace_text", "select": {"text": "Paint shop Level 2*"}, "expect": 1}
    assert load(run(data, {**find, "find": "Level 2", "replace": "Level {3}"})).entitydb[h["note"]].text.startswith(r"{\fArial|b0|i0;Paint \C1;shop}\PLevel \{3\} of the\~north")
    with pytest.raises(dxfedit.EditError, match="formatting"):
        run(data, {**find, "find": "Paint shop", "replace": "Store"})


def test_long_formatted_text_is_cut_into_pieces_again(rich):
    data, h = rich
    out = run(data, {"op": "replace_text", "select": by(h["note"]), "find": "Level", "replace": "x" * 249, "expect": 1})
    text = load(out).entitydb[h["note"]].text
    assert "x" * 249 in text and max(len(line) for r in records(out) if b"AcDbMText" in r for line in r.split(b"\n")) <= 251


def test_a_deleted_outline_leaves_its_hatch_and_its_group_in_order(rich):
    data, h = rich
    doc = load(run(data, {"op": "delete", "select": {"handle": [h["outline"], h["column"]]}, "expect": 2}))
    hatch = doc.entitydb[h["hatch"]]
    assert hatch.dxf.associative == 0 and hatch.paths[0].source_boundary_objects == [] and [e.dxf.handle for e in doc.groups.get("walls")] == [h["wall"]]


def test_a_copied_hatch_follows_nothing(rich):
    data, h = rich
    doc = load(run(data, {"op": "copy", "select": by(h["hatch"]), "by": [0, 1000], "expect": 1}))
    new = [x for x in doc.modelspace().query("HATCH") if x.dxf.handle not in (h["hatch"], h["edges"])]
    assert len(new) == 1 and new[0].dxf.associative == 0 and new[0].paths[0].source_boundary_objects == [] and doc.entitydb[h["hatch"]].dxf.associative == 1


def test_data_of_other_programs_goes_along(rich):
    data, h = rich
    got = load(run(data, {"op": "move", "select": by(h["column"]), "by": [10, 0], "expect": 1})).entitydb[h["column"]].get_xdata("OTHER_CAD")
    assert [tuple(v)[:2] if c > 1005 else v for c, v in got] == ["steel", near(3010, 2000), near(1, 2)]


CHOICES = [({"layer": "walls"}, 7), ({"layer": ["Walls", "Doors"], "type": ["LINE", "INSERT"]}, 3), ({"window": [2799, 1799, 3201, 2201]}, 1), ({"window": [2801, 1799, 3201, 2201]}, 0),
           ({"window": [5999, 999, 7001, 3001], "type": "ARC"}, 1), ({"window": [5999, 999, 6999, 3001], "type": "ARC"}, 0), ({"text": "*2 of the north 1/2 hall"}, 1), ({"text": "Workshop Ø40"}, 1),
           ({"text": "Workshop"}, 0), ({"layer": "RÄUME"}, 1), ({"block": "Title"}, 0), ({"block": "Title", "space": "paper"}, 1)]


@pytest.mark.parametrize("select, n", CHOICES)
def test_a_choice_finds_what_it_says(rich, select, n):
    with pytest.raises(dxfedit.EditError, match=f"f0: .*finds {n} "):
        run(rich[0], {"op": "delete", "select": select, "expect": 999})


REFUSED = [({"op": "copy", "select": {"type": "DIMENSION"}, "by": [1, 1], "expect": 1}, "dimension"), ({"op": "line", "layer": "Nowhere", "from": [0, 0], "to": [1, 1]}, "Nowhere"),
           ({"op": "insert", "layer": "0", "block": "Window", "at": [0, 0]}, "Window"), ({"op": "insert", "layer": "0", "block": "Title", "at": [0, 0], "attributes": {"SIZE": "1"}}, "SIZE"),
           ({"op": "set_attribute", "select": {"block": "Door 900"}, "tag": "WIDTH", "value": "1", "expect": 2}, "WIDTH"), ({"op": "rename_layer", "from": "Walls", "to": "doors"}, "doors"),
           ({"op": "rename_layer", "from": "Roof", "to": "Dach"}, "Roof"), ({"op": "replace_text", "select": {"type": "TEXT"}, "find": "Office", "replace": "x", "expect": 1}, "Office"),
           ({"op": "replace_text", "select": {"type": "LINE", "layer": "Walls"}, "find": "a", "replace": "x", "expect": 1}, "LINE")]


@pytest.mark.parametrize("feature, said", REFUSED)
def test_what_cannot_be_done_is_refused(rich, feature, said):
    with pytest.raises(dxfedit.EditError, match=said):
        run(rich[0], feature)


def test_a_new_layer_that_the_file_has_is_refused(rich):
    with pytest.raises(dxfedit.EditError, match="Walls"):
        run(rich[0], layers=[{"name": "Walls"}])


@pytest.mark.parametrize("data, said", [(b"AutoCAD Binary DXF\r\n\x1a\x00", "binary"), (b"AC1032\x00\x00", "DWG"), (b"hello\nworld\n", "DXF"), (b"", "DXF")])
def test_what_is_no_dxf_text_file_is_refused(data, said):
    with pytest.raises(dxfedit.EditError, match=said):
        run(data)
