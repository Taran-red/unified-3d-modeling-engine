"""blender/linelist.py: line numbers, tags, and the rows of lines.csv and valves.csv."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "blender"))
import linelist as ll  # noqa: E402

FULL = "{size}-{service}-{number}-{spec}-{insulation}"


def line(name="P-1", size="DN100", **data):
    return {"name": name, "size": size, "data": data}


@pytest.mark.parametrize("fmt, data, tag", [
    (FULL, {"service": "CW", "number": 101, "spec": "A1", "insulation": {"kind": "H", "thickness_mm": 50}}, "DN100-CW-101-A1-H50"),
    (FULL, {"service": "CW", "number": 101}, "DN100-CW-101"),
    ("{service}{number:04}/{size}", {"service": "ST", "number": 7}, "ST0007/DN100"),
    ("{name} {service}", {"service": "ST"}, "P-1 ST")])
def test_a_tag_is_put_together_and_what_is_missing_leaves_no_dash(fmt, data, tag):
    assert ll.tag(fmt, line(**data)) == tag


def test_lines_without_a_number_get_the_next_free_one_of_their_service():
    lines = [line("a", service="CW"), line("b", service="CW", number=101), line("c", service="CW"), line("d", service="ST"), line("e")]
    assert ll.numbered(lines, 101) == {"a": 102, "b": 101, "c": 103, "d": 101}


@pytest.mark.parametrize("lines, fmt, says", [
    ([line("a", service="CW", number=101), line("b", service="CW", number=101)], FULL, "CW 101"),
    ([line("a", service="CW", size="DN50"), line("b", service="ST", size="DN50")], "{size}", "a and b would both be DN50"),
    ([line("a", service="CW")], "{size}-{colour}", "colour"), ([line("a", service="CW")], "{size", "{size"), ([line("a")], FULL, None), ([line("a", service="CW")], FULL, None)])
def test_what_is_wrong_with_the_numbers_is_said(lines, fmt, says):
    got = ll.problem(lines, fmt, 101)
    assert (got is None) if says is None else says in got


def test_the_row_of_a_line():
    a = line(service="CW", spec="A1", number=101, fluid="Cooling water", design_bar=10, design_c=60, operating_c=25.5, insulation={"kind": "H", "thickness_mm": 50})
    row = ll.row(a, "DN100-CW-101-A1-H50", 101, ("T-1", "open end"), 12345.6, ["V-1", "V-2"])
    assert row == {"Line": "P-1", "Tag": "DN100-CW-101-A1-H50", "Size": "DN100", "Service": "CW", "Number": "101", "Spec": "A1", "Fluid": "Cooling water", "From": "T-1", "To": "open end",
                   "Design_bar": "10", "Design_C": "60", "Operating_bar": "", "Operating_C": "25.5", "Insulation": "H 50 mm", "Pipe_m": "12.346", "Valves": "V-1; V-2"}
    assert list(row) == ll.LINE_HEAD
