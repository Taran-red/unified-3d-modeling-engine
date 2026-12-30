"""The foundation plan (blender/foundationplan.py) and the verifier's reading of it (blender/foundationcheck.py), without IFC."""
import math
import re
import sys
from xml.dom import minidom

import numpy as np
import pytest

from blender_mcp.state import ROOT

sys.path.insert(0, str(ROOT / "blender"))
import foundationcheck as fc  # noqa: E402
import foundationplan as fp  # noqa: E402

SCALE = 100
BOX = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]


def block(at, size, low, high, turn=0.0):
    a = math.radians(turn)
    way, side = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
    flat = [np.array(at, float) + way * size[0] / 2 * i + side * size[1] / 2 * j for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return np.array([[*p, z] for z in (low, high) for p in flat]), np.array(BOX)


def joined(*blocks):
    n, verts, faces = 0, [], []
    for v, f in blocks:
        verts.append(v)
        faces.append(f + n)
        n += len(v)
    return np.concatenate(verts), np.concatenate(faces)


def pad(at, size=(2400, 1800), depth=600, top=-200, neck=(600, 500, 400), turn=0.0):
    """A pad with a pedestal on it (its size and height), or without one."""
    high = neck[2] if neck else 0
    parts = [block(at, size, top - high - depth, top - high, turn)]
    return joined(*parts, *([block(at, neck[:2], top - high, top, turn)] if neck else []))


def beam(a, b, wide=300, depth=500, top=-200):
    a, b = np.array(a, float), np.array(b, float)
    return block((a + b) / 2, (np.linalg.norm(b - a), wide), top - depth, top, math.degrees(math.atan2(*(b - a)[::-1])))


def base():
    """Four pads on a grid of 6 by 8 m, ground beams between them along two sides, a machine base and a strip."""
    feet = {f"p{i}": ("PAD_FOOTING", pad(at)) for i, at in enumerate(((0, 0), (6000, 0), (0, 8000), (6000, 8000)))}
    return {**feet, "g1": ("FOOTING_BEAM", beam((300, 0), (5700, 0))), "g2": ("FOOTING_BEAM", beam((300, 8000), (5700, 8000))),
            "m": ("PAD_FOOTING", pad((3100, 4200), (1500, 1000), 500, -50, None)), "s": ("STRIP_FOOTING", beam((9000, 1000), (9000, 6000), 600, 300, -500))}


GRID = [{"name": n, "a": np.array(a, float), "b": np.array(b, float)} for n, a, b in
        (("1", (0, -2000, 0), (0, 10000, 0)), ("2", (6000, -2000, 0), (6000, 10000, 0)), ("A", (-2000, 0, 0), (8000, 0, 0)), ("B", (-2000, 8000, 0), (8000, 8000, 0)))]
COLUMNS = {"c0": [np.array([(-150, -200), (150, -200), (150, 200), (-150, 200)], float)]}


def sheet(parts=None, columns=COLUMNS, grid=GRID):
    parts = base() if parts is None else parts
    items = fp.marked([fp.measured(g, g, kind, v, f) for g, (kind, (v, f)) in parts.items()])
    doc = minidom.parseString('<svg xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns"/>')
    lay = fp.lay_out(doc, items, columns, grid, SCALE)
    for g in lay["groups"]:
        doc.documentElement.appendChild(g)
    return doc.documentElement, items, lay


def wrong(root, items, parts=None, columns=COLUMNS, grid=GRID, rows=None):
    parts = base() if parts is None else parts
    real = {g: {"kind": kind, "verts": v, "faces": f} for g, (kind, (v, f)) in parts.items()}
    return fc.problems(root, rows or fp.rows(items), real, columns, grid, SCALE)


def test_a_footing_is_measured_from_its_solid():
    v, f = pad((1000, 2000), turn=30)
    m = fp.measured("g", "Pad", "PAD_FOOTING", v, f)
    close = lambda got, want: np.allclose(got, want, rtol=0, atol=0.02)  # noqa: E731  outlines are joined on a grid of 0.01 mm
    assert close(m["middle"], (1000, 2000)) and close(m["size"], (2400, 1800)) and close(m["neck_size"], (600, 500))
    assert (round(m["depth"]), round(m["neck_height"]), round(m["top"])) == (600, 400, -200) and m["volume"] == pytest.approx((2400 * 1800 * 600 + 600 * 500 * 400))
    m = fp.measured("g", "Beam", "FOOTING_BEAM", *beam((0, 0), (0, 5000)))
    assert np.allclose(m["size"], (5000, 300)) and m["neck"] is None and round(m["depth"]) == 500


def test_a_pad_keeps_which_side_runs_across_the_sheet():
    across, up = (fp.measured("g", "Pad", "PAD_FOOTING", *pad((0, 0), size, neck=None)) for size in ((2400, 1800), (1800, 2400)))
    assert np.allclose(across["size"], (2400, 1800)) and np.allclose(up["size"], (1800, 2400))
    assert len({m["mark"] for m in fp.marked([across, up])}) == 2


def test_equal_footings_share_a_mark_and_the_list_counts_them():
    items = sheet()[1]
    marks = {m["guid"]: m["mark"] for m in items}
    assert len({marks[f"p{i}"] for i in range(4)}) == 1 and marks["g1"] == marks["g2"] == "GB1" and marks["s"] == "SF1" and {marks["p0"], marks["m"]} == {"F1", "F2"}
    rows = {r["mark"]: r for r in fp.rows(items)}
    assert rows["F1"]["quantity"] == 4 and rows["GB1"]["quantity"] == 2 and rows["F1"]["concrete"] == pytest.approx(4 * (2.4 * 1.8 * 0.6 + 0.6 * 0.5 * 0.4), abs=0.006)


def test_the_plan_agrees_with_the_solids():
    root, items, _ = sheet()
    assert wrong(root, items) == []


@pytest.mark.parametrize("turn", [20, 90, 137])
def test_a_turned_foundation(turn):
    a = math.radians(turn)
    r = np.array([[math.cos(a), math.sin(a), 0], [-math.sin(a), math.cos(a), 0], [0, 0, 1]])
    parts = {g: (kind, (v @ r, f)) for g, (kind, (v, f)) in base().items()}
    grid = [{**n, "a": n["a"] @ r, "b": n["b"] @ r} for n in GRID]
    columns = {g: [ring @ r[:2, :2] for ring in rings] for g, rings in COLUMNS.items()}
    root, items, _ = sheet(parts, columns, grid)
    assert wrong(root, items, parts, columns, grid) == []


def test_without_a_grid_and_without_columns():
    root, items, _ = sheet(columns={}, grid=[])
    assert wrong(root, items, columns={}, grid=[]) == []


def test_a_strip_that_stands_alone_has_its_ends_dimensioned():
    root = sheet()[0]
    said = sorted(d["mm"] for d in fc.read(root)["dims"])
    assert 1000 in said and {3200, 1800} <= set(said), said  # from line A to its lower end, on to the machine base, and to its upper end


def test_many_pads_all_get_their_mark():
    parts = {f"p{i}.{j}": ("PAD_FOOTING", pad((i * 3000, j * 3000), (2000, 2000))) for i in range(12) for j in range(9)}
    root, items, lay = sheet(parts, {}, [])
    assert not lay["no_mark"] and len(fc.read(root)["marks"]) == 108 and wrong(root, items, parts, {}, []) == []


def tamper(what):
    """One fault on the sheet, as text."""
    root, items, _ = sheet()
    text = root.toxml()
    footing = re.search(r'<g [^>]*data-footing="p1".*?</g>', text, re.S).group()
    label = re.search(r'<g [^>]*class="blender-mcp-footing-label"[^>]*data-line="p1".*?</g>|<g [^>]*data-line="p1"[^>]*>.*?</g>', text, re.S).group()
    dim = next(d for d in re.findall(r'<g class="blender-mcp-dim">.*?</g>', text, re.S) if ">3100<" in d)
    change = {
        "gone": (footing, ""),
        "moved": (footing, re.sub(r"([\d.-]+),([\d.-]+)", lambda m: f"{float(m[1]) + 1:.4f},{m[2]}", footing)),
        "no pedestal": (footing, re.sub(r'<path [^>]*class="neck"[^>]*/>', "", footing)),
        "no mark": (label, ""),
        "another mark": (label, label.replace(">F1<", ">F2<")),
        "a wrong number": (dim, re.sub(r">(\d+)<", lambda m: f">{int(m[1]) + 100}<", dim)),
        "a dimension gone": (dim, ""),
        "a wrong size in the list": (">2400 x 1800<", ">2400 x 1900<"),
        "no column": (re.search(r'<g [^>]*data-column="c0".*?</g>', text, re.S).group(), "")}[what]
    assert text.count(change[0]) >= 1 and change[0] != change[1]
    return minidom.parseString(text.replace(change[0], change[1], 1)).documentElement, items


@pytest.mark.parametrize("what,said", [("gone", "p1"), ("moved", "p1"), ("no pedestal", "pedestal"), ("no mark", "no label at F1"), ("another mark", "F2"), ("a wrong number", "says"),
                                       ("a dimension gone", "dimension"), ("a wrong size in the list", "F1"), ("no column", "column")])
def test_the_check_names_a_fault(what, said):
    root, items = tamper(what)
    found = wrong(root, items)
    assert any(said in p for p in found), found


@pytest.mark.parametrize("key,value,said", [("quantity", 3, "F1"), ("depth", 700, "F1"), ("top", -100, "F1"), ("concrete", 9.99, "F1"), ("guids", ["p0", "p1", "p2"], "p3")])
def test_the_check_names_a_fault_in_the_list(key, value, said):
    root, items, _ = sheet()
    rows = [{**r, key: value} if r["mark"] == "F1" else r for r in fp.rows(items)]
    assert any(said in p for p in wrong(root, items, rows=rows))


def test_a_rounding_error_makes_no_second_mark():
    parts = [fp.measured(str(i), "Beam", "FOOTING_BEAM", *beam((0, i * 2000), (4700 + d, i * 2000), 300 + d)) for i, d in enumerate((0, 1e-4, -1e-4, 0.3))]
    assert {m["mark"] for m in fp.marked(parts)} == {"GB1"}
    parts.append(fp.measured("other", "Beam", "FOOTING_BEAM", *beam((0, 9000), (4710, 9000))))
    assert len({m["mark"] for m in fp.marked(parts)}) == 2


@pytest.mark.parametrize("shades,readable", [((0.62, 0.62, 0.62, 0.62, 0.62, 1.0), True), ((0.0,), False), ((1.0,), False)])
def test_a_bold_mark_on_a_small_picture_is_read_but_not_one_on_black_or_a_missing_one(shades, readable):
    """At 2 to 3 pixels per mm a bold mark leaves hardly a white spot in its box: measured on two halls, up to 83% of it is darker than 0.7, at a mean shade of 0.46 or more."""
    root, _, lay = sheet()
    k, (x0, y0, x1, y1) = 3, lay["box"]
    px = lambda q: ((q[0] - x0 + 5) * k, (q[1] - y0 + 5) * k)  # noqa: E731
    gray = np.resize(np.array(shades), (int((y1 - y0 + 10) * k), int((x1 - x0 + 10) * k)))
    unread = [p for p in fc.unseen(root, gray, px) if "can't be read" in p]
    assert (not unread) == readable
