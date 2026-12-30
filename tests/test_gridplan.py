"""Grid lines on a sheet (blender/gridplan.py), and the verifier's reading of them (blender/gridcheck.py), without IFC."""
import math
import sys
from xml.dom import minidom

import numpy as np
import pytest

from unified_3d_modeling_engine.state import ROOT

sys.path.insert(0, str(ROOT / "blender"))
import gridcheck as gc  # noqa: E402
import gridplan as gp  # noqa: E402

SCALE, BARE, BOX = 100, (0, 0, 180, 120), (-15, -20, 190, 135)  # paper mm: the building, and with its dimensions


def grid(xs=(0, 60, 120, 180), ys=(120, 70, 0), turn=0.0):
    """Lines on paper as the drawing code gets them: 1, 2, 3 across and A, B, C up."""
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    at = lambda x, y: (x * c - y * s, x * s + y * c)  # noqa: E731
    lines = [{"name": str(i + 1), "guid": f"x{i}", "a": at(x, 130), "b": at(x, -10)} for i, x in enumerate(xs)]
    return lines + [{"name": "ABCDEFGH"[i], "guid": f"y{i}", "a": at(-10, y), "b": at(190, y)} for i, y in enumerate(ys)]


def sheet(lines, words=(), box=BOX, bare=BARE):
    doc = minidom.parseString('<svg xmlns="http://www.w3.org/2000/svg"/>')
    g = gp.drawn(doc, lines, box, bare, SCALE, words)
    if g:
        doc.documentElement.appendChild(g)
    return doc.documentElement


def wanted(lines):
    return [{"name": n["name"], "a": np.array(n["a"], float), "b": np.array(n["b"], float)} for n in lines]


def wrong(root, lines, words=(), bare=BARE):
    return gc.problems(root, wanted(lines), SCALE, bare, list(words))


def quad(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_every_line_ends_in_a_circle_with_its_name():
    lines = grid()
    root = sheet(lines)
    found = {n["name"]: n for n in gc.read(root)}
    assert set(found) == {"1", "2", "3", "4", "A", "B", "C"} and wrong(root, lines) == []
    assert all(found[k]["circle"][1] < BOX[1] - 4 for k in "1234"), "numbers above the dimensions"
    assert all(found[k]["circle"][0] < BOX[0] - 4 for k in "ABC"), "letters left of them"


def test_the_bays_and_the_whole_length_are_written_between_the_lines():
    assert sorted(d["mm"] for d in gc.bays(sheet(grid()))) == [5000, 6000, 6000, 6000, 7000, 12000, 18000]


def test_a_turned_grid_is_drawn_along_its_own_directions():
    lines = grid(turn=30)
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    at = lambda x, y: (x * c - y * s, x * s + y * c)  # noqa: E731
    pts = np.array([at(*p) for p in quad(*BARE)])
    bare = (*pts.min(0), *pts.max(0))
    root = sheet(lines, box=bare, bare=bare)
    assert wrong(root, lines, bare=bare) == [] and len(gc.read(root)) == 7


def test_circles_of_lines_close_together_stand_apart():
    lines = grid(xs=(0, 5, 10, 60))
    found = {n["name"]: n["circle"] for n in gc.read(sheet(lines))}
    for a in "123":
        for b in "123":
            assert a == b or math.dist(found[a][:2], found[b][:2]) > found[a][2] + found[b][2]
    assert wrong(sheet(lines), lines) == []


def test_a_line_stops_at_words_and_goes_on_behind_them():
    lines, word = grid(), quad(55, 60, 65, 64)
    root = sheet(lines, [word])
    assert wrong(root, lines, [word]) == []
    pieces = next(n for n in gc.read(root) if n["name"] == "2")["pieces"]
    assert len(pieces) == 2 and not any(min(p[0][1], p[1][1]) < 62 < max(p[0][1], p[1][1]) for p in pieces)


def test_a_line_that_misses_the_building_is_left_out():
    assert {n["name"] for n in gc.read(sheet(grid(xs=(0, 60, 400))))} == {"1", "2", "A", "B", "C"}


def test_without_lines_there_is_no_group():
    assert gp.drawn(minidom.Document(), [], BOX, BARE, SCALE, []) is None


@pytest.mark.parametrize("fault,says", [
    (lambda r: move(r, "2", 3, 0), "'2'"), (lambda r: rename(r, "2", "5"), "'2'"), (lambda r: node(r, "3").parentNode.removeChild(node(r, "3")), "'3'"),
    (lambda r: number(r, "6000", "6500"), "6500"), (lambda r: number(r, "7000", None), "7000"), (lambda r: circle(r, "B", 6), "'B'")])
def test_the_check_sees_a_fault(fault, says):
    lines = grid()
    root = sheet(lines)
    fault(root)
    found = wrong(root, lines)
    assert found and says in " ".join(found), found


def test_the_check_sees_a_line_through_a_word():
    lines = grid()
    assert "word" in " ".join(wrong(sheet(lines), lines, [quad(55, 60, 65, 64)]))


def node(root, name):
    return next(g for g in root.getElementsByTagName("g") if g.getAttribute("data-axis") == name)


def move(root, name, dx, dy):
    for p in node(root, name).getElementsByTagName("path"):
        v = [float(x) for x in p.getAttribute("d").replace("M", " ").replace("L", " ").replace(",", " ").split()]
        p.setAttribute("d", " ".join(f"M{a + dx},{b + dy} L{c + dx},{d + dy}" for a, b, c, d in zip(*[iter(v)] * 4)))


def rename(root, name, new):
    node(root, name).getElementsByTagName("text")[0].firstChild.data = new


def number(root, old, new):
    t = next(t for t in root.getElementsByTagName("text") if t.firstChild.data == old)
    if new is None:
        t.parentNode.parentNode.removeChild(t.parentNode)
    else:
        t.firstChild.data = new


def circle(root, name, dy):
    c = node(root, name).getElementsByTagName("circle")[0]
    c.setAttribute("cy", str(float(c.getAttribute("cy")) + dy))
