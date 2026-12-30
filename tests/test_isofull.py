"""What a pipe shop needs on an isometric besides its lengths: weld numbers, numbered cut pieces, the way it flows, gaskets, bolts and the line's data.
Drawn by blender/isometric.py, read back with the verifier's code (blender/isocheck.py). Pure numpy and SVG."""
import re
from xml.dom import minidom

import numpy as np
import pytest

import test_isometric as ti  # noqa: I001  (also puts blender/ on the path)
import isocheck  # noqa: E402
import isometric  # noqa: E402

DATA = {"Tag": "DN100-CW-101-A1-H50", "Fluid": "Cooling water", "Design": "10 bar, 60 °C", "Insulation": "H 50 mm"}
EXTRA = [("Gasket PN16 3 mm DN100", "4"), ("Bolt M16 x 60 DN100", "32")]


def full(name="detour", back=False, **more):
    points, how = ti.RUNS[name]
    line, measured = ti.two_lines(points, **{**how, **more})
    for p in line["pieces"]:
        p["enters"] = p["ends"][1 if back else 0]
        if p["kind"] == "flange" and np.linalg.norm(p["ends"][0] - points[0]) > 1:  # its first end is its face, which the line leaves by
            p["enters"] = p["ends"][0 if back else 1]
    measured["flow"] = {p["guid"]: p["enters"] for p in line["pieces"]}
    line["data"], line["extra"] = dict(DATA), list(EXTRA)
    measured["data"], measured["extra"] = dict(DATA), list(EXTRA)
    return line, measured


@pytest.mark.parametrize("name", ti.RUNS)
def test_a_full_sheet_reads_back(name):
    line, measured = full(name)
    doc, drawn = ti.sheet(line)
    assert ti.wrong_with(doc, drawn, measured) == []
    assert drawn["paper"] == "A3" and drawn["numbered"]
    assert [w["no"] for w in drawn["welds"]] == [f"W{i + 1}" for i in range(sum(n["weld"] for n in measured["nodes"]))]
    assert isocheck.weld_list_problems(isocheck.read(minidom.parseString(doc.toxml()).documentElement), measured, isometric.weld_rows(line, drawn["welds"])) == []


def test_a_line_welded_to_another_marks_that_weld_and_an_open_end_has_none():
    line, measured = ti.two_lines([(0, 0, 1000), (2000, 0, 1000)], flanges=(None, None), to=("P-104", "open end"))
    assert sum(n["weld"] for n in measured["nodes"]) == 1 and len(isometric.stops(line)[1]) == 1


def test_the_branch_of_a_tee_is_welded_on_the_other_lines_sheet():
    line, _ = full()
    tee = next(p for p in line["pieces"] if p["kind"] == "tee")
    assert min(np.linalg.norm(w - tee["ends"][2]) for w in isometric.stops(line)[1]) > 10


def test_cut_pieces_are_numbered_and_listed_with_their_lengths():
    line, _ = full()
    doc, _ = ti.sheet(line)
    s = isocheck.read(minidom.parseString(doc.toxml()).documentElement)
    pipes = {p["guid"]: np.linalg.norm(np.subtract(*p["ends"])) for p in line["pieces"] if p["kind"] == "pipe"}
    said = " ".join(v for r in s["rows"] for k, v in r.items() if k.startswith("cuts"))
    for b in s["balloons"]:
        if b["guid"] in pipes:
            assert re.search(rf"(?<![\d.]){re.escape(b['number'])} {pipes[b['guid']]:.0f}\b", said), (b["number"], said)
    assert len({b["number"] for b in s["balloons"] if b["guid"] in pipes}) == len(pipes)


def change(what):
    line, measured = full()
    if what == "flow":
        measured = full(back=True)[1]
    elif what == "no flow":
        for p in line["pieces"]:
            p["enters"] = None
    elif what == "data":
        line["data"]["Design"] = "16 bar, 60 °C"
    elif what == "no data":
        line["data"] = {}
    elif what == "gasket":
        line["extra"][0] = (EXTRA[0][0], "3")
    elif what == "no bolts":
        line["extra"].pop()
    return line, measured


@pytest.mark.parametrize("what, says", [("flow", "flow"), ("no flow", "flow"), ("data", "Design"), ("no data", "Tag"), ("gasket", "Gasket"), ("no bolts", "Bolt")])
def test_the_check_sees_what_is_wrong_in_the_line(what, says):
    line, measured = change(what)
    doc, drawn = ti.sheet(line)
    assert any(says in p for p in ti.wrong_with(doc, drawn, measured))


@pytest.mark.parametrize("old, new, says", [(">W3<", ">W4<", "W4"), (">W3<", ">X3<", "weld"), (r">1\.2<", ">1.3<", "1.3"), (r"1\.2 (\d)", r"1.2 9\1", "cut")])
def test_the_check_sees_what_is_wrong_on_the_sheet(old, new, says):
    line, measured = full()
    doc, drawn = ti.sheet(line)
    assert any(says in p for p in ti.wrong_with(ti.edit(doc, old, new), drawn, measured))


def test_the_check_sees_a_wrong_row_in_the_weld_list():
    line, measured = full()
    doc, drawn = ti.sheet(line)
    s, rows = isocheck.read(minidom.parseString(doc.toxml()).documentElement), isometric.weld_rows(line, drawn["welds"])
    for k, v in (("X_mm", "9999"), ("Size", "DN50"), ("Weld", "W99"), ("Between", "nothing")):
        assert isocheck.weld_list_problems(s, measured, [{**rows[2], k: v}, *rows[:2], *rows[3:]]), k
    assert isocheck.weld_list_problems(s, measured, rows[1:]) and isocheck.weld_list_problems(s, measured, [*rows, rows[0]])


def test_a_line_that_says_nothing_of_this_still_gets_its_sheet():
    line, measured = ti.two_lines(*[ti.RUNS["detour"][0]], **ti.RUNS["detour"][1])
    doc, drawn = ti.sheet(line)
    assert ti.wrong_with(doc, drawn, measured) == [] and "Line data" not in doc.toxml()


def test_a_weld_on_the_axis_has_no_minus_nought():
    rows = isometric.weld_rows({"name": "P"}, [{"no": "W1", "size": "DN80", "between": ("a", "b"), "at": (-0.2, -1.4, 0.0)}])
    assert [rows[0][k] for k in ("X_mm", "Y_mm", "Z_mm")] == ["0", "-1", "0"]
