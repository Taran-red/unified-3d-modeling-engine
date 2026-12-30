"""Line data in a job: what check_job says of it, and what the verifier's own reader says of the lists. Without Blender."""
import copy
import json
import pathlib
import sys

import pytest

from unified_3d_modeling_engine import schema

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "blender"))
import linelistcheck as lc  # noqa: E402

DATA = {"service": "CW", "spec": "A1", "fluid": "Cooling water", "design_bar": 10, "design_c": 60, "insulation": {"kind": "H", "thickness_mm": 50}}


def pipe(name, y, **more):
    return {"op": "pipe", "name": name, "container": "$g", "size": "DN100", "from": {"at_mm": [0, y, 1000], "facing": "-x"}, "to": {"at_mm": [4000, y, 1000], "facing": "+x"}, **more}


def said(pipes, lists=None):
    job = {"schema_version": 1, "job_id": "lines", "document_type": "ifc_new", "units": "mm", "parameters": {}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, *copy.deepcopy(pipes)],
           "validation": {}, "outputs": {"model": "lines.ifc", **({"lists": lists} if lists else {})}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("pipes, lists", [([pipe("P-1", 0, data=DATA), pipe("P-2", 500, data={"service": "CW"}), pipe("P-3", 900)], None),
                                          ([pipe("P-1", 0, data=DATA)], {"line_tag": "{service}-{number:4}", "first_number": 2001})])
def test_line_data_that_is_right(pipes, lists):
    assert said(pipes, lists) == ""


@pytest.mark.parametrize("pipes, lists, says", [
    ([pipe("P-1", 0, data={**DATA, "number": 5}), pipe("P-2", 500, data={**DATA, "number": 5})], None, "CW 5"),
    ([pipe("P-1", 0, data=DATA)], {"line_tag": "{size}-{colour}"}, "colour"), ([pipe("P-1", 0, data={"spec": "A1"})], None, "service"),
    ([pipe("P-1", 0, data={**DATA, "colour": "red"})], None, "colour")])
def test_line_data_that_is_wrong_is_said_before_the_run(pipes, lists, says):
    assert says in said(pipes, lists)


JOB = [{"name": "P-1", "size": "DN100", "data": {**DATA, "number": 101}, "valves": [{"name": "V-1", "kind": "gate"}]}, {"name": "P-2", "size": "DN50", "data": {"service": "CW"}, "valves": []}]
SEEN = {"P-1": {"pipe_mm": 4000.0, "ends": ("T-1", "open end"), "tag": "DN100-CW-101-A1-H50"}, "P-2": {"pipe_mm": 900.0, "ends": ("P-1", "open end"), "tag": "DN50-CW-102"}}
VALVES = {"V-1": {"at": [2000.0, 0.0, 1000.0], "long": 190.0, "flange": "PN16"}}


def lists():
    import linelist as ll
    tags = ll.tags(JOB)
    lines = [ll.row(ln, *tags[ln["name"]], SEEN[ln["name"]]["ends"], SEEN[ln["name"]]["pipe_mm"], [v["name"] for v in ln["valves"]]) for ln in JOB]
    return lines, [dict(zip(ll.VALVE_HEAD, ["V-1", "gate", "DN100", "PN16", "190", "P-1", "DN100-CW-101-A1-H50", "2000", "0", "1000"]))]


def test_right_lists_pass():
    assert lc.problems(JOB, *lists(), SEEN, VALVES) == []


@pytest.mark.parametrize("which, row, key, wrong, says", [
    (0, 0, "Tag", "DN100-CW-102-A1-H50", "Tag"), (0, 1, "Number", "101", "Number"), (0, 0, "From", "T-2", "From"), (0, 0, "Pipe_m", "4.100", "Pipe_m"), (0, 0, "Design_bar", "16", "Design_bar"),
    (0, 0, "Valves", "", "Valves"), (1, 0, "X_mm", "2100", "X_mm"), (1, 0, "Line", "P-2", "Line"), (1, 0, "Kind", "ball", "Kind")])
def test_one_wrong_cell_is_named(which, row, key, wrong, says):
    both = lists()
    both[which][row][key] = wrong
    got = lc.problems(JOB, *both, SEEN, VALVES)
    assert len(got) == 1 and says in got[0] and wrong in got[0]


def test_a_missing_and_a_double_row_and_a_wrong_tag_in_the_model_are_named():
    lines, valves = lists()
    assert "leaves out P-2" in lc.problems(JOB, lines[:1], valves, SEEN, VALVES)[0]
    assert "P-1 twice" in lc.problems(JOB, [*lines, lines[0]], valves, SEEN, VALVES)[0]
    seen = {**SEEN, "P-1": {**SEEN["P-1"], "tag": "DN100-CW-999"}}
    assert "DN100-CW-999" in lc.problems(JOB, lines, valves, seen, VALVES)[0]


def test_lines_on_a_rack_take_their_data_along():
    job = json.loads((pathlib.Path(__file__).parents[1] / "jobs/examples/demo-pipe-rack-r1.json").read_text(encoding="utf-8"))
    lines = next(f["lines"] for f in job["features"] if f["op"] == "rack_lines")
    lines[0]["data"] = DATA
    made, problems = schema.prepare(job)
    assert problems == []
    assert next(f for f in made["features"] if f["op"] == "pipe" and f["name"] == lines[0]["name"])["data"] == DATA


@pytest.mark.parametrize("more, lists, has", [({}, None, False), ({}, {}, True), ({}, {"first_number": 5}, True), ({"data": DATA}, None, True),
                                              ({"gauges": [{"name": "PI-1", "kind": "thermometer", "near_mm": [1000, 0, 1000], "facing": "+z"}]}, None, True)])
def test_the_lists_are_written_when_they_are_asked_for_or_a_pipe_has_something_for_them(more, lists, has):
    import linelist
    job = {"features": [pipe("P-1", 0, **more)], "outputs": {"model": "a.ifc", **({"lists": lists} if lists is not None else {})}}
    assert linelist.wanted(job) is has
    from unified_3d_modeling_engine import supervisor
    assert ("lines.csv" in supervisor.declared_outputs({**job, "document_type": "ifc_new"})) is has
    assert ("instruments.csv" in supervisor.declared_outputs({**job, "document_type": "ifc_new"})) is ("gauges" in more)
