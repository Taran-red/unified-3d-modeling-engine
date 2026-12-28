"""blender/listsheets.py: the line list and the valve list as tables on a sheet, and the verifier's reading of them."""
import pathlib
import sys
from xml.dom import minidom

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "blender"))
import linelist as ll  # noqa: E402
import linelistcheck as lc  # noqa: E402
import listsheets as ls  # noqa: E402

LINES = [ll.row({"name": f"P-{i}", "size": "DN100", "data": {"service": "CW", "design_bar": 10, "design_c": 60, **({"insulation": {"kind": "H", "thickness_mm": 50}} if i == 1 else {})}},
                f"DN100-CW-{100 + i}", 100 + i, ("T-1", "open end"), 4000, ["V-1"]) for i in (1, 2, 3)]
VALVES = [dict(zip(ll.VALVE_HEAD, ["V-1", "gate", "DN100", "PN16", "190", "P-1", "DN100-CW-101", "2000", "-50", "1000"]))]


def sheet(kind, rows):
    doc = minidom.getDOMImplementation().createDocument(None, "svg", None)
    doc.documentElement.appendChild(ls.table(doc, kind, rows, 10, 10))
    return minidom.parseString(doc.toxml()).documentElement


def test_the_columns_fill_the_width_of_the_other_tables():
    for kind in ls.KINDS:
        assert sum(w for _, _, w in ls.KINDS[kind][1]) == 176


def test_a_line_is_shown_by_the_name_that_the_plans_give_it():
    cells = lambda kind, rows: {t.getAttribute("data-col"): t.firstChild.data for g in sheet(kind, rows).getElementsByTagName("g") if g.getAttribute("data-item")  # noqa: E731
                                for t in g.getElementsByTagName("text")}
    assert cells("lines", LINES[:1])["name"] == "P-1" and cells("valves", VALVES)["line"] == "P-1, DN100-CW-101"


def test_a_long_list_goes_over_several_pages():
    assert [len(p) for p in ls.pages(LINES, 25)] == [2, 1] and [len(p) for p in ls.pages(LINES, float("inf"))] == [3]


def test_what_the_sheets_say_is_what_the_lists_say():
    assert lc.sheet_problems([sheet("lines", LINES[:2]), sheet("lines", LINES[2:]), sheet("valves", VALVES)], LINES, VALVES) == []


@pytest.mark.parametrize("change, says", [(lambda a, b: a[0].update(Design_bar="16"), "design"), (lambda a, b: a.pop(), "P-3"), (lambda a, b: b[0].update(X_mm="2100"), "place"),
                                          (lambda a, b: b.append({**b[0], "Valve": "V-2"}), "V-2")])
def test_a_sheet_that_says_something_else_is_named(change, says):
    drawn = [sheet("lines", LINES), sheet("valves", VALVES)]
    a, b = [dict(r) for r in LINES], [dict(r) for r in VALVES]
    change(a, b)
    got = lc.sheet_problems(drawn, a, b)
    assert len(got) == 1 and says in got[0]
