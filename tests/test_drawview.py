"""The drawing viewer: what view_drawing hands to its page, compared with things whose place, layer and colour the tests chose themselves."""
import json
import math
import random
import re

import ezdxf
import pytest

from unified_3d_modeling_engine import drawview, dwg, mcp_server, viewpages

ENGINE = dwg.find()
own = pytest.mark.skipif(not ENGINE or ENGINE["kind"] != "own", reason="the engine isn't built for this system")
NUM = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


def plan(seed, path):
    """Lines, circles and words at random places, some on a layer that is off, some in a block turned and scaled."""
    r = random.Random(seed)
    far = r.choice([0, 0, 4.5e6])  # as far from zero as a site's coordinates
    doc = ezdxf.new("R2010", units=4)
    names = [f"L{i} & é" if i == 2 else f"L{i}" for i in range(4)]
    for i, n in enumerate(names):
        doc.layers.add(n, color=i + 1)
    doc.layers.get(names[3]).off()
    m, lines, words = doc.modelspace(), [], []
    spot = lambda: (far + r.uniform(0, 9000), far + r.uniform(0, 6000))  # noqa: E731
    for i in range(12):
        a, b, n = spot(), spot(), r.choice(names)
        m.add_lwpolyline([a, b], dxfattribs={"layer": n})
        lines.append((n, a, b))
        at = spot()
        m.add_text(f"Room {seed}-{i}", height=120, dxfattribs={"layer": names[0], "insert": at})
        words.append((f"Room {seed}-{i}", at))
    m.add_circle(spot(), r.uniform(100, 900), dxfattribs={"layer": names[1]})
    b = doc.blocks.new("Mark")
    b.add_lwpolyline([(0, 0), (100, 0)])
    at, turn, size = spot(), r.uniform(0, 360), r.uniform(0.5, 3)
    m.add_blockref("Mark", at, dxfattribs={"layer": names[1], "rotation": turn, "xscale": size, "yscale": size, "zscale": size})
    w = math.radians(turn)
    lines.append((names[1], at, (at[0] + 100 * size * math.cos(w), at[1] + 100 * size * math.sin(w))))
    doc.saveas(path)
    return lines, words


def segments(view):
    """Every straight piece the page would draw, in the drawing's own coordinates: (layer, a, b)."""
    page, out = view["layouts"][0], []
    ox, oy = page["origin"]
    for layer, _, _, filled, path in page["items"]:
        if filled:
            continue
        for run in re.findall(r"M[^M]*", path):
            v = [float(n) for n in re.findall(NUM, run)] if not re.search("[QC]", run) else []
            p = [(x + ox, y + oy) for x, y in zip(v[::2], v[1::2])]
            out += [(view["layers"][layer]["name"], a, b) for a, b in zip(p, p[1:])]
    return out


def near(a, b, by):
    return math.dist(a, b) < by


def holds(view, lines, words, by=0.02):
    got = segments(view)
    for n, a, b in lines:
        assert any(n == m and (near(a, c, by) and near(b, d, by) or near(a, d, by) and near(b, c, by)) for m, c, d in got), (n, a, b)
    page = view["layouts"][0]
    for says, at in words:
        assert any(says == t and near(at, (x + page["origin"][0], y + page["origin"][1]), by) for t, x, y in page["texts"]), says


@pytest.mark.parametrize("seed", range(8))
def test_a_dxf_shows_every_thing_where_it_is(tmp_path, seed):
    lines, words = plan(seed, tmp_path / "a.dxf")
    holds(drawview.build(tmp_path / "a.dxf"), lines, words)


@own
@pytest.mark.parametrize("seed", range(20, 28))
def test_a_dwg_shows_every_thing_where_it_is(tmp_path, seed):
    lines, words = plan(seed, tmp_path / "a.dxf")
    dwg.write(tmp_path, ENGINE, files=[tmp_path / "a.dxf"])
    holds(drawview.build(tmp_path / "a.dwg"), lines, words)


def test_a_moved_line_is_noticed(tmp_path):
    lines, words = plan(3, tmp_path / "a.dxf")
    n, a, b = lines[4]
    lines[4] = (n, (a[0] + 1, a[1]), b)
    with pytest.raises(AssertionError):
        holds(drawview.build(tmp_path / "a.dxf"), lines, words)


def test_layers_keep_their_state_and_what_is_off_can_be_switched_on(tmp_path):
    plan(1, tmp_path / "a.dxf")
    v = drawview.build(tmp_path / "a.dxf")
    on = {n["name"]: n["on"] for n in v["layers"]}
    assert on["L3"] is False and on["L0"] and on["L1"]
    off = [i for i, n in enumerate(v["layers"]) if n["name"] == "L3"][0]
    assert any(i[0] == off for i in v["layouts"][0]["items"])
    assert v["units"] == "mm"


def test_what_it_cannot_show_is_said(tmp_path):
    doc = ezdxf.new("R2010")
    doc.modelspace().add_lwpolyline([(0, 0), (1, 1)])
    doc.saveas(tmp_path / "a.dxf")
    text = (tmp_path / "a.dxf").read_text(encoding="utf-8")
    light = "".join(f"{c}\n{v}\n" for c, v in ((0, "LIGHT"), (5, "FF01"), (330, doc.modelspace().layout_key), (100, "AcDbEntity"), (8, "0"), (100, "AcDbLight"), (1, "Lamp")))
    (tmp_path / "a.dxf").write_text(text.replace("  0\nLWPOLYLINE\n", light + "  0\nLWPOLYLINE\n", 1), encoding="utf-8")
    assert drawview.build(tmp_path / "a.dxf")["not_shown"] == {"LIGHT": 1}


def test_a_picture_named_in_a_drawing_is_not_opened(tmp_path, monkeypatch):
    import PIL.Image
    PIL.Image.new("RGB", (4, 4), "red").save(tmp_path / "secret.png")
    doc = ezdxf.new("R2010")
    doc.modelspace().add_image(doc.add_image_def("secret.png", (4, 4)), (0, 0), (40, 40))
    doc.saveas(tmp_path / "a.dxf")
    monkeypatch.setattr(PIL.Image, "open", lambda *a, **k: pytest.fail("it opened the picture"))
    assert drawview.build(tmp_path / "a.dxf")["not_shown"] == {"IMAGE": 1}


def test_an_empty_drawing_is_an_error_in_plain_words(tmp_path):
    ezdxf.new("R2010").saveas(tmp_path / "a.dxf")
    with pytest.raises(ValueError, match="nothing to show"):
        drawview.build(tmp_path / "a.dxf")


def test_paper_sheets_are_shown_beside_the_model(tmp_path):
    doc = ezdxf.new("R2010")
    doc.modelspace().add_lwpolyline([(0, 0), (1, 1)])
    sheet = doc.layouts.get("Layout1")
    sheet.add_lwpolyline([(0, 0), (297, 210)])
    doc.saveas(tmp_path / "a.dxf")
    assert [(p["name"], p["paper"]) for p in drawview.build(tmp_path / "a.dxf")["layouts"]] == [("Model", False), ("Layout1", True)]


def test_words_in_a_drawing_cannot_become_part_of_the_page(tmp_path):
    doc = ezdxf.new("R2010")
    bad = "</script><script>alert(1)</script>"
    doc.modelspace().add_text(bad, height=5)
    doc.saveas(tmp_path / "a.dxf")
    page = viewpages.page("drawing", drawview.build(tmp_path / "a.dxf"))
    assert "alert(1)</script>" not in page and "alert(1)" in page
    inside = page.split('<script type="application/json" id="data">')[1].split("</script>")[0]
    assert json.loads(inside)["layouts"][0]["texts"][0][0] == bad


def test_an_unknown_dwg_says_what_would_open_it(tmp_path, monkeypatch):
    (tmp_path / "a.dwg").write_bytes(b"AC1032" + bytes(200))
    monkeypatch.setattr(dwg, "installed", lambda *a, **k: None)
    with pytest.raises(ValueError, match="AutoCAD 2018.*libredwg"):
        drawview.build(tmp_path / "a.dwg")


def test_the_parts_add_up_to_the_whole(tmp_path, monkeypatch):
    plan(5, tmp_path / "a.dxf")
    monkeypatch.setattr(viewpages, "PART", 1000)
    first = json.loads(mcp_server.viewer_data(path=str(tmp_path / "a.dxf")))
    rest = [json.loads(mcp_server.viewer_data(path=str(tmp_path / "a.dxf"), part=i)) for i in range(1, first["parts"])]
    assert first["parts"] > 2
    assert json.loads("".join(p["text"] for p in [first, *rest])) == drawview.build(tmp_path / "a.dxf")


def test_a_changed_file_is_read_again(tmp_path):
    plan(5, tmp_path / "a.dxf")
    one = mcp_server.viewer_data(path=str(tmp_path / "a.dxf"))
    plan(6, tmp_path / "a.dxf")
    assert mcp_server.viewer_data(path=str(tmp_path / "a.dxf")) != one


@pytest.mark.parametrize("bad", [{}, {"path": "a.dwg"}, {"path": "C:/x/a.txt"}, {"path": "C:/x/a.dwg", "job_id": "b"}])
def test_it_takes_one_drawing(bad):
    with pytest.raises(ValueError):
        mcp_server.view_drawing(**bad)


def windows(seed, path, off=False):
    """A sheet with two windows on the model, and where one line of the model lies in each of them."""
    r = random.Random(seed)
    doc = ezdxf.new("R2010", units=4)
    doc.layers.add("Plan")
    at = (r.uniform(-5000, 5000), r.uniform(-5000, 5000))
    to = (at[0] + r.uniform(300, 900), at[1] + r.uniform(300, 900))
    doc.modelspace().add_lwpolyline([at, to], dxfattribs={"layer": "Plan"})
    sheet, want = doc.layouts.get("Layout1"), []
    sheet.add_lwpolyline([(0, 0), (420, 0), (420, 297)])
    for n in range(2):
        mid, scale = (110 + 200 * n, r.uniform(80, 200)), r.choice([0.02, 0.05, 0.1])
        look = (at[0] + 400, at[1] + 400)
        v = sheet.add_viewport(mid, (190, 150), look, 150 / scale)
        if off and n:
            v.dxf.flags |= 0x20000
            v.dxf.status = 0
        else:
            want.append(("Plan", *(tuple(m + (p - c) * scale for m, p, c in zip(mid, q, look)) for q in (at, to))))
    doc.saveas(path)
    return want


def on_sheet(view):
    return {**view, "layouts": [p for p in view["layouts"] if p["paper"]]}


@pytest.mark.parametrize("seed", range(6))
def test_a_sheet_shows_the_model_through_its_windows(tmp_path, seed):
    want = windows(seed, tmp_path / "a.dxf")
    holds(on_sheet(drawview.build(tmp_path / "a.dxf")), want, [], by=0.1)


@own
@pytest.mark.parametrize("seed", range(40, 46))
def test_a_dwg_sheet_shows_the_model_through_its_windows(tmp_path, seed):
    want = windows(seed, tmp_path / "a.dxf")
    dwg.write(tmp_path, ENGINE, files=[tmp_path / "a.dxf"])
    holds(on_sheet(drawview.build(tmp_path / "a.dwg")), want, [], by=0.1)


def test_a_window_that_is_off_stays_off(tmp_path):
    want = windows(9, tmp_path / "a.dxf", off=True)
    view = on_sheet(drawview.build(tmp_path / "a.dxf"))
    holds(view, want, [], by=0.1)
    assert sum(n == "Plan" for n, _, _ in segments(view)) == 1


def test_a_window_with_a_3d_view_is_said(tmp_path):
    windows(2, tmp_path / "a.dxf")
    doc = ezdxf.readfile(tmp_path / "a.dxf")
    doc.layouts.get("Layout1").query("VIEWPORT")[-1].dxf.view_direction_vector = (1, 1, 1)
    doc.saveas(tmp_path / "a.dxf")
    assert drawview.build(tmp_path / "a.dxf")["not_shown"] == {"VIEWPORT": 1}
