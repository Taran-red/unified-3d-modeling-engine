"""A pipe rack as real IFC, measured with the verifier's code (blender/rackcheck.py), and what that code says of one with faults. Needs IfcOpenShell 0.9
(Bonsai's version) like test_shapes_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_halls_ifc import drop, items, shift  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_shapes_ifc import KINDS, model

import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import rackcheck as rc  # noqa: E402

RACK = {"at_mm": [1000, 2000], "width_mm": 6000, "bay_mm": 6000, "bays": 3, "levels_mm": [4500, 6000], "column": "HEB240", "beam": "HEA240", "stringer": "HEA160",
        "brace": {"shape": "pipe", "diameter_mm": 88.9, "wall_mm": 4}, "material": "S355"}
ASKED = {"width": 6000, "bays": [6000] * 3, "levels": [4500, 6000], "column": "HEB240", "beam": "HEA240", "stringer": "HEA160", "brace": {"shape": "pipe", "diameter": 88.9, "wall": 4}}


def built(version="IFC4", prefix="MILLI", asked=(), **changes):
    ifc, make = model(version, prefix)
    rack = make("pipe_rack", "Rack", container="$g", **{**RACK, **changes})
    a = np.radians(changes.get("direction_deg", 0))
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    return ifc, rack, items(ifc, rack, lambda v: (v - [1000, 2000, changes.get("base_mm", 0)]) @ turn), {**ASKED, **dict(asked)}


@pytest.mark.parametrize("version,prefix", KINDS)
def test_a_rack(version, prefix):
    ifc, rack, parts, asked = built(version, prefix)
    found = rc.measure(parts, asked)
    assert found["problems"] == [] and found["under_mm"] == 4270 and found["parts"] == len(parts) and 5 < found["steel_t"] < 16
    assert rack.ObjectType == "Pipe rack" and ue.get_container(rack).Name == "Ground"
    names = [p["name"] for p in parts]
    assert len(set(names)) == len(names) and {"Rack column 2.1", "Rack beam 3 level 2", "Rack stringer 1.2 level 1", "Rack beam 1a level 2"} <= set(names)
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


@pytest.mark.parametrize("changes,asked", [
    ({"direction_deg": 90, "base_mm": 300}, {}), ({"direction_deg": 30, "beams_between": 2}, {"between": 2}), ({"beams_between": 0, "braced_bays": []}, {"between": 0, "braced": []}),
    ({"levels_mm": [5000], "braced_bays": [1, 3], "base_plate_mm": 0}, {"levels": [5000], "braced": [1, 3], "plate": 0})])
def test_other_racks(changes, asked):
    _, _, parts, want = built(asked=asked, **changes)
    assert rc.measure(parts, want)["problems"] == []


@pytest.mark.parametrize("spoil,said", [
    (shift("IfcColumn", [20, 0, 0]), "column"), (drop("IfcColumn"), "column"), (shift("IfcPlate", [0, 0, -5]), "plate"), (shift("IfcBeam", [0, 0, 30]), "beam"), (drop("IfcBeam"), "beam"),
    (shift("IfcBeam", [25, 0, 0], -1), "beam"), (shift("BRACE", [25, 0, 0]), "brace"), (drop("BRACE"), "brace")])
def test_faults_are_found(spoil, said):
    _, _, parts, asked = built()
    spoil(parts)
    problems = rc.measure(parts, asked)["problems"]
    words = ("beam", "stringer") if said == "beam" else (said,)  # both are beams, and the model keeps its parts in no order
    assert problems and any(w in " ".join(problems) for w in words), problems


def test_a_part_that_is_there_twice_is_named_whatever_it_is():
    _, _, parts, asked = built()
    for part in {p["name"].split()[1]: p for p in parts}.values():
        assert "Twin" in " ".join(rc.measure([*parts, {**part, "name": "Twin"}], asked)["problems"]), part["name"]


@pytest.mark.parametrize("change", [{"width": 6050}, {"levels": [4500, 6050]}, {"levels": [4500]}, {"between": 2}, {"between": 0}, {"beam": "HEA260"}, {"stringer": "HEA140"}, {"column": "HEB220"},
                                    {"braced": [1]}, {"bays": [6000, 6000, 6100]}, {"plate": 30}])
def test_a_rack_other_than_asked_for_is_found(change):
    _, _, parts, asked = built()
    assert rc.measure(parts, {**asked, **change})["problems"]


def test_a_rack_that_cant_be_built_says_why():
    with pytest.raises(ValueError, match="pipe rack 'Rack'.*apart"):
        built(levels_mm=[4500, 4700])
