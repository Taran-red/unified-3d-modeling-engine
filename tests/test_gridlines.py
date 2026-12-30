"""Named grid lines in a job (unified_3d_modeling_engine/gridlines.py): their names and places, and points such as "B/4" that become coordinates."""
import copy

import pytest

from unified_3d_modeling_engine import loops, schema
from unified_3d_modeling_engine.loops import ExpandError
from test_schema import minimal

GRID = {"op": "grid_lines", "name": "Main grid", "x": {"count": 4, "spacing_mm": 6000}, "y": {"at_mm": [0, 5000, 12000]}, "as": "lines"}


def job(*features, grid=GRID, **more):
    j = minimal()
    j["features"] = [*j["features"], *([copy.deepcopy(grid)] if grid else []), *features]
    return {**j, **more}


def column(at, **more):
    return {"op": "column", "name": "C", "container": "$g", "at_mm": at, "height_mm": 3000, "profile": "HEA200", **more}


def last(j):
    return loops.expand(j)[0]["features"][-1]


def wrong(j):
    with pytest.raises(ExpandError) as e:
        loops.expand(j)
    return str(e.value)


def test_lines_get_numbers_along_x_and_letters_along_y():
    lines = last(job())
    assert lines["x"] == {"names": ["1", "2", "3", "4"], "at_mm": [0, 6000, 12000, 18000]}
    assert lines["y"] == {"names": ["A", "B", "C"], "at_mm": [0, 5000, 12000]}


def test_letters_leave_out_i_and_o():
    names = last(job(grid={**GRID, "y": {"count": 26, "spacing_mm": 1000}}))["y"]["names"]
    assert names[7:9] == ["H", "J"] and names[12:14] == ["N", "P"] and names[23:] == ["Z", "AA", "AB"]


def test_lines_can_have_names_of_their_own():
    lines = last(job(grid={**GRID, "x": {"names": ["1", "2", "2a", "3"], "at_mm": [0, 6000, 7500, 12000]}}))
    assert lines["x"]["names"] == ["1", "2", "2a", "3"]


@pytest.mark.parametrize("name", ["B/3", "3/B", "b/3", " B / 3 "])
def test_a_crossing_is_a_point(name):
    assert last(job(column({"grid": name})))["at_mm"] == [12000, 5000]


def test_a_point_can_be_off_its_crossing_and_have_a_height():
    assert last(job(column({"grid": "A/2", "offset_mm": [150, -200]})))["at_mm"] == [6150, -200]
    place = {"op": "place", "element": "$x", "location_mm": {"grid": "C/4", "z_mm": 1200}}
    assert last(job(place))["location_mm"] == [18000, 12000, 1200]


def test_loops_can_go_from_line_to_line():
    made = loops.expand(job({"op": "repeat", "for": {"i": [0, 4], "j": {"in": ["A", "C"]}}, "features": [column({"grid": "{j}/{i+1}"}, **{"as": "c_{i}_{j}"})]}))[0]["features"]
    assert [f["at_mm"] for f in made if f["op"] == "column"][:4] == [[0, 0], [0, 12000], [6000, 0], [6000, 12000]]


def test_places_may_come_from_parameters():
    j = job(column({"grid": "A/3"}), grid={**GRID, "x": {"count": 4, "spacing_mm": {"param": "bay"}}}, parameters={"bay": 7200})
    assert last(j)["at_mm"] == [14400, 0]


@pytest.mark.parametrize("name,says", [("D/2", "'D'"), ("B/9", "'9'"), ("B", "crossing"), ("A/B", "crossing"), ("1/2", "crossing"), ("", "crossing")])
def test_a_crossing_that_is_not_there_is_named(name, says):
    text = wrong(job(column({"grid": name})))
    assert says in text and "features/" in text


def test_a_point_needs_a_grid():
    assert "grid_lines" in wrong(job(column({"grid": "A/1"}), grid=None))


def test_a_job_has_one_grid():
    assert "one grid" in wrong(job(copy.deepcopy(GRID)))


@pytest.mark.parametrize("axis,says", [
    ({"names": ["1", "2"], "at_mm": [0, 1, 2]}, "2 names for 3 lines"), ({"names": ["1", "1"], "at_mm": [0, 6000]}, "twice"),
    ({"names": ["A", "2"], "at_mm": [0, 6000]}, "twice"), ({"at_mm": [0, 6000, 6000]}, "apart"), ({"at_mm": [6000, 0]}, "order"), ({"names": ["a/b", "2"], "at_mm": [0, 6000]}, "'/'")])
def test_lines_that_cannot_be_told_apart_are_refused(axis, says):
    assert says in wrong(job(grid={**GRID, "x": axis}))


def test_a_job_with_a_grid_is_valid_and_what_is_built_has_only_numbers():
    j = job(column({"grid": "B/3"}))
    built, problems = schema.prepare(j)
    assert problems == [] and "'grid':" not in str(built)


def test_a_size_is_not_a_crossing():
    j = job({"op": "roof", "name": "R", "container": "$g", "shape": "flat", "corner_mm": [0, 0], "size_mm": {"grid": "B/3"}, "thickness_mm": 200, "base_mm": 3000})
    assert schema.prepare(j)[1]
