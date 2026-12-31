"""2D drafting jobs: what a job may ask for."""
import copy

import pytest

from unified_3d_modeling_engine import draftjob, schema

NEW = {"schema_version": 1, "job_id": "t-draft-r1", "document_type": "drafting", "description": "A small plan.", "units": "mm",
       "layers": [{"name": "Walls", "color": 7, "lineweight_mm": 0.5}, {"name": "Doors", "color": 3}, {"name": "Axes", "color": 1, "linetype": "CENTER"}, {"name": "Text", "color": 2}, {"name": "Fill", "color": 8}, {"name": "Sizes", "color": 4}],
       "blocks": [{"name": "Door 900", "features": [{"op": "line", "layer": "0", "from": [0, 0], "to": [0, 900]}, {"op": "arc", "layer": "0", "center": [0, 0], "radius": 900, "from_deg": 0, "to_deg": 90}],
                   "attributes": [{"tag": "NUMBER", "at": [300, 300], "height": 150}]}],
       "features": [{"id": "room", "op": "polyline", "layer": "Walls", "points": [[0, 0], [6000, 0], [6000, 4000], [0, 4000]], "closed": True},
                    {"id": "apse", "op": "polyline", "layer": "Walls", "points": [[6000, 1000, 1], [6000, 3000]]},
                    {"id": "axis", "op": "line", "layer": "Axes", "from": [-500, 2000], "to": [6500, 2000]},
                    {"id": "column", "op": "circle", "layer": "Walls", "center": [3000, 2000], "radius": 200},
                    {"id": "core", "op": "hatch", "layer": "Fill", "points": [[2000, 500], [2600, 500], [2600, 900], [2000, 900]], "pattern": "ANSI31", "scale": 20},
                    {"id": "door", "op": "insert", "layer": "Doors", "block": "Door 900", "at": [1000, 0], "rotate_deg": 90, "attributes": {"NUMBER": "D1"}},
                    {"id": "name", "op": "text", "layer": "Text", "at": [3000, 3000], "text": "Workshop", "height": 250, "align": "middle_center"},
                    {"id": "wide", "op": "dimension", "layer": "Sizes", "from": [0, 0], "to": [6000, 0], "line_at": [3000, -800], "direction": "horizontal", "text_height": 200}],
       "outputs": {"model": "plan.dxf"}}
EDIT = {"schema_version": 1, "job_id": "t-edit-r1", "document_type": "drafting", "description": "Changes.", "dependencies": {"plan": {"kind": "dxf", "path": "C:/x/plan.dxf"}}, "base": "plan",
        "layers": [{"name": "New", "color": 1}],
        "features": [{"id": "shift", "op": "move", "select": {"layer": "Doors"}, "by": [500, 0], "expect": 1},
                     {"id": "more", "op": "copy", "select": {"type": "CIRCLE", "layer": "Walls"}, "by": [1000, 0], "times": 2, "expect": 1},
                     {"id": "turn", "op": "rotate", "select": {"type": "HATCH"}, "about": [0, 0], "angle_deg": 90, "expect": 1},
                     {"id": "gone", "op": "delete", "select": {"window": [-600, 1900, 6600, 2100], "type": "LINE"}, "expect": 1},
                     {"id": "word", "op": "replace_text", "select": {"text": "Workshop"}, "find": "Work", "replace": "Paint", "expect": 1},
                     {"id": "tag", "op": "set_attribute", "select": {"block": "Door 900"}, "tag": "NUMBER", "value": "D2", "expect": 1},
                     {"id": "other", "op": "change_layer", "select": {"handle": ["2F"]}, "layer": "New", "expect": 1},
                     {"id": "call", "op": "rename_layer", "from": "Text", "to": "Names"},
                     {"id": "extra", "op": "line", "layer": "New", "from": [0, 0], "to": [100, 100]}],
        "outputs": {"model": "plan-r2.dxf"}}


def problems(job):
    return schema.check(copy.deepcopy(job))


def changed(job, change):
    j = copy.deepcopy(job)
    change(j)
    return j


@pytest.mark.parametrize("job", [NEW, EDIT], ids=["new", "edit"])
def test_a_good_job_is_taken(job):
    assert problems(job) == []


BAD = {
    "no units": (NEW, lambda j: j.pop("units"), "units"),
    "a layer nobody made": (NEW, lambda j: j["features"][2].update(layer="Axis"), "layer Axis"),
    "a layer twice": (NEW, lambda j: j["layers"].append({"name": "walls"}), "walls"),
    "a layer name that DXF forbids": (NEW, lambda j: j["layers"].append({"name": "A/B"}), "A/B"),
    "a block nobody made": (NEW, lambda j: j["features"][5].update(block="Door 800"), "Door 800"),
    "an attribute the block lacks": (NEW, lambda j: j["features"][5].update(attributes={"SIZE": "1"}), "SIZE"),
    "a line without length": (NEW, lambda j: j["features"][2].update(to=[-500, 2000]), "axis"),
    "a closed outline with two points": (NEW, lambda j: j["features"][0].update(points=[[0, 0], [1, 1]]), "room"),
    "a hatch without area": (NEW, lambda j: j["features"][4].update(points=[[0, 0], [1, 1], [2, 2]]), "core"),
    "a hatch that crosses itself": (NEW, lambda j: j["features"][4].update(points=[[0, 0], [1, 1], [1, 0], [0, 1]]), "core"),
    "a dimension of nothing": (NEW, lambda j: j["features"][7].update(direction="vertical"), "wide"),
    "a dimension whose line runs through its points": (NEW, lambda j: j["features"][7].update(direction="aligned", line_at=[3000, 0]), "wide"),
    "an id twice": (NEW, lambda j: j["features"][1].update(id="room"), "room"),
    "a change to a new drawing": (NEW, lambda j: j["features"].append({"id": "m", "op": "move", "select": {"layer": "Walls"}, "by": [1, 0], "expect": 1}), "base"),
    "a block in itself": (NEW, lambda j: j["blocks"][0]["features"].append({"op": "insert", "layer": "0", "block": "Door 900", "at": [0, 0]}), "Door 900"),
    "an output that is no DXF": (NEW, lambda j: j["outputs"].update(model="plan.dwg"), "plan.dwg"),
    "a base that isn't there": (EDIT, lambda j: j.update(base="site"), "site"),
    "units for a drawing that has its own": (EDIT, lambda j: j.update(units="mm"), "units"),
    "a change without its count": (EDIT, lambda j: j["features"][0].pop("expect"), "expect"),
    "a choice of everything": (EDIT, lambda j: j["features"][0].update(select={}), "select"),
    "a move by nothing": (EDIT, lambda j: j["features"][0].update(by=[0, 0]), "shift"),
    "a window without room": (EDIT, lambda j: j["features"][3]["select"].update(window=[0, 0, 0, 5]), "gone"),
    "layer 0 renamed": (EDIT, lambda j: j["features"][7].update({"from": "0"}), "0"),
    "a text replaced by itself": (EDIT, lambda j: j["features"][4].update(replace="Work"), "word"),
    "a dimension added to somebody's file": (EDIT, lambda j: j["features"].append({**NEW["features"][7], "layer": "New"}), "dimension"),
    "a pattern added to somebody's file": (EDIT, lambda j: j["features"].append({**NEW["features"][4], "layer": "New"}), "SOLID"),
    "blocks for somebody's file": (EDIT, lambda j: j.update(blocks=NEW["blocks"]), "blocks"),
}


@pytest.mark.parametrize("name", BAD)
def test_a_bad_job_is_refused_with_its_reason(name):
    job, change, said = BAD[name]
    found = problems(changed(job, change))
    assert any(said in p for p in found), found


def test_a_layer_from_the_base_file_is_left_to_the_run():
    job = changed(EDIT, lambda j: j["features"][8].update(layer="Walls"))
    assert problems(job) == [] and draftjob.prepare(job)[0]["features"][8]["layer"] == "Walls"
