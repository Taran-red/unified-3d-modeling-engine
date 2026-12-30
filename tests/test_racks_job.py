"""pipe_rack and rack_lines in a job: what check_job says, and the pipes that rack_lines turns into. No Blender."""
import copy
import json

import pytest

from unified_3d_modeling_engine import schema

RACK = {"op": "pipe_rack", "name": "Rack", "container": "$g", "at_mm": [1000, 2000], "width_mm": 6000, "bay_mm": 6000, "bays": 3, "levels_mm": [4500, 6000], "column": "HEB240", "beam": "HEA240",
        "stringer": "HEA160", "brace": {"shape": "pipe", "diameter_mm": 88.9, "wall_mm": 4}, "as": "rack"}
LINES = {"op": "rack_lines", "rack": "$rack", "level": 1, "lines": [{"name": "P-101", "size": "DN100", "as": "p101"}, {"name": "P-102", "size": "DN50"}, {"name": "P-103", "size": "DN150"}]}


def job(*features):
    return {"schema_version": 1, "job_id": "racks", "document_type": "ifc_new", "units": "mm", "parameters": {"high": 6000}, "dependencies": {},
            "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, *copy.deepcopy(features)],
            "validation": {}, "outputs": {"model": "rack.ifc"}}


def said(*features):
    return " ".join(schema.prepare(job(*features))[1])


def pipes(*features):
    done, problems = schema.prepare(job(*features))
    assert problems == [], problems
    return [f for f in done["features"] if f["op"] == "pipe"]


def test_lines_become_pipes_that_lie_on_the_beams():
    a, b, c = pipes(RACK, LINES)
    assert [p["name"] for p in (a, b, c)] == ["P-101", "P-102", "P-103"] and a["as"] == "p101" and a["container"] == "$g"
    # 120 from the middle of the column to its face, then the lanes of racks.lanes(); half the pipe above the beam; half a metre past both ends
    assert a["from"] == {"at_mm": [500, 2260, 4557.15], "facing": "-x"} and a["to"] == {"at_mm": [19500, 2260, 4557.15], "facing": "+x"}
    assert b["from"]["at_mm"][1] == 2430 and c["from"]["at_mm"][1:] == [2630, 4584.15]


def test_a_turned_rack_a_higher_one_and_ends_of_their_own():
    a = pipes({**RACK, "direction_deg": 90, "base_mm": 300}, {**LINES, "level": 2, "lines": [{"name": "P-1", "size": "DN100", "from_mm": 3000, "to_mm": 12000, "material": "Steel"}]})[0]
    assert a["from"] == {"at_mm": [740, 5000, 6357.15], "facing": "-y"} and a["to"] == {"at_mm": [740, 14000, 6357.15], "facing": "+y"} and a["material"] == "Steel"
    a = pipes({**RACK, "levels_mm": [4500, {"param": "high"}]}, {**LINES, "level": 2, "first_mm": 1000, "beyond_mm": 0, "lines": [{"name": "P-1", "size": "DN100"}]})[0]
    assert a["from"]["at_mm"] == [1000, 3120, 6057.15]


def test_the_step_itself_stays_for_the_verifier():
    done, _ = schema.prepare(job(RACK, LINES))
    assert [f["op"] for f in done["features"]] == ["new_project", "pipe_rack", "rack_lines", "pipe", "pipe", "pipe"]


def test_a_later_step_can_join_a_line():
    branch = {"op": "pipe", "name": "B-1", "container": "$g", "size": "DN50", "from": {"on": "$p101", "near_mm": [10000, 2260, 4557], "facing": "+z"},
              "to": {"at_mm": [10000, 3500, 5200], "facing": "+y"}}
    assert said(RACK, LINES, branch) == ""


@pytest.mark.parametrize("change,words", [
    ({"level": 3}, "2 levels"), ({"lines": [{"name": "P-1", "size": "DN25"}]}, "beams_between"), ({"lines": [{"name": "P-1", "size": "DN100"}] * 2}, "P-1 twice"),
    ({"lines": [{"name": f"P-{i}", "size": "DN300"} for i in range(20)]}, "room for"), ({"spacing_mm": 100}, "too close"), ({"lines": [{"name": "P-1", "size": "DN101"}]}, "DN101"),
    ({"lines": [{"name": "P-1", "size": "DN100", "from_mm": 5000, "to_mm": 4000}]}, "from_mm"), ({"lines": []}, "lines"), ({"rack": "$g"}, "pipe_rack earlier")])
def test_lines_that_cant_be_laid_are_refused(change, words):
    text = said(RACK, {**LINES, **change})
    assert words in text and "features/2" in text.replace("features[2]", "features/2"), text


def test_a_small_pipe_goes_when_the_beams_are_closer_or_the_user_says_so():
    small = {**LINES, "lines": [{"name": "P-1", "size": "DN25"}]}
    assert len(pipes({**RACK, "beams_between": 2}, small)) == 1 and len(pipes(RACK, {**small, "most_span_mm": 3000})) == 1


def test_a_skew_rack_takes_no_lines():
    assert "along X or Y" in said({**RACK, "direction_deg": 30}, LINES) and said({**RACK, "direction_deg": 30}) == ""


@pytest.mark.parametrize("change,words", [({"levels_mm": [4500, 4700]}, "apart"), ({"bays_mm": [6000]}, "either bay_mm"), ({"beam": "HEA9"}, "HEA9"), ({"braced_bays": [7]}, "no bay 7")])
def test_a_rack_that_cant_be_built_is_refused(change, words):
    assert words in said({**RACK, **change})


def test_two_sets_of_lines_on_one_level_are_refused():
    more = {**LINES, "lines": [{"name": "P-9", "size": "DN80"}]}
    assert "level 1 already has lines" in said(RACK, LINES, more) and said(RACK, LINES, {**more, "level": 2}) == ""


def test_the_job_format_is_json():
    json.dumps(schema.prepare(job(RACK, LINES))[0])


@pytest.mark.parametrize("ends,words", [({"from_mm": 3500, "to_mm": 5000}, "no beam"), ({"from_mm": 0, "to_mm": 7500}, ""), ({"to_mm": 20500}, "sticks out"), ({"from_mm": -2000}, "")])
def test_a_line_has_to_be_held_near_its_ends(ends, words):
    text = said(RACK, {**LINES, "lines": [{"name": "P-1", "size": "DN100", **ends}]})
    assert words in text and bool(words) == bool(text), text
