"""What an assembly job may say (unified_3d_modeling_engine/asmjob.py), before anything is made."""
import copy

import pytest

from unified_3d_modeling_engine import schema

PLATE = {"features": [{"op": "extrude", "name": "Body", "on": "xy", "from_mm": 0, "to_mm": {"param": "thick"}, "shapes": [{"rect_mm": [60, 40]}]},
                      {"op": "hole", "name": "Holes", "on": "xy", "from_mm": {"param": "thick"}, "into": "-", "at_mm": [[-20, 0], [20, 0]], "for": "M8", "through": True}],
         "material": {"name": "S235", "density_kg_m3": 7850}}
JOB = {"schema_version": 1, "job_id": "t-asm-r1", "document_type": "assembly", "units": "mm", "description": "Two plates bolted together", "parameters": {"thick": 10},
       "assembly": {"name": "Plates"},
       "parts": {"Plate": PLATE, "Screw": {"standard": "ISO 4017", "thread": "M8", "length_mm": 35}, "Washer": {"standard": "ISO 7089", "thread": "M8"},
                 "Nut": {"standard": "ISO 4032", "thread": "M8"}},
       "steps": [{"op": "place", "name": "Lower", "of": "Plate"},
                 {"op": "mate", "name": "Upper", "of": "Plate", "mates": [{"face": {"z": 0}, "against": {"item": "Lower", "face": {"z": 10}}}, {"axis": {"along": "z"}, "in_line_with": {"item": "Lower", "axis": {"along": "z"}}},
                                                                         {"way": "x+", "same_way_as": {"item": "Lower", "way": "x+"}}]},
                 {"op": "bolt", "name": "Bolts", "screw": "Screw", "holes": {"item": "Upper", "along": "z", "diameter_mm": 9, "count": 2}, "head_on": {"item": "Upper", "face": {"z": 10}}, "washer": "Washer",
                  "nut": {"part": "Nut", "item": "Lower", "face": {"z": 0}, "washer": "Washer"}}],
       "outputs": {"model": "plates.step"}}


def changed(change):
    job = copy.deepcopy(JOB)
    change(job)
    return job


def test_a_good_job_comes_out_in_plain_numbers():
    out, problems = schema.prepare(JOB)
    assert problems == []
    assert out["parts"]["Plate"]["features"][0]["to_mm"] == 10 and out["parts"]["Plate"]["features"][1]["diameter_mm"] == 9
    assert out["parts"]["Screw"] | {"length_mm": 35, "flats_mm": 13, "high_mm": 5.3, "name": "Hexagon head screw", "number": "ISO 4017 - M8 x 35", "kind": "screw"} == out["parts"]["Screw"]
    assert out["parts"]["Nut"]["high_mm"] == 6.8


@pytest.mark.parametrize("change,says", [
    (lambda j: j["steps"][1].update(of="Plat"), "Upper: there is no part 'Plat'"),
    (lambda j: j["steps"][1]["mates"][0]["against"].update(item="Bolts"), "Upper: there is no item 'Bolts' before it"),
    (lambda j: j["steps"][1].update(name="Lower"), "two items are called 'Lower'"),
    (lambda j: j["steps"].pop(0), "the first step must place"),
    (lambda j: j["parts"]["Screw"].update(thread="M10"), "Bolts: a M8 nut doesn't go on a M10 screw"),
    (lambda j: j["steps"][2].update(screw="Nut"), "Bolts: Nut is a nut, not a screw"),
    (lambda j: j["parts"]["Screw"].pop("length_mm"), "Screw: ISO 4017: give its length_mm"),
    (lambda j: j["parts"].update(Bearing={"standard": "6209"}), "bearing 6209 isn't in the list"),
    (lambda j: j["parts"].update(Spare=PLATE), "Spare: no step uses it"),
    (lambda j: j["parts"]["Plate"]["features"][1].update({"for": "M7"}), "parts/Plate/Holes: M7"),
    (lambda j: j["parts"].update(Motor={"from": "motor"}), "Motor: there is no dependency 'motor'"),
    (lambda j: j.update(validation={"may_clash": [["Lower", "Uper"]]}), "validation: there is no item 'Uper'"),
    (lambda j: j.update(validation={"count": {"Bolt": 2}}), "validation: there is no part 'Bolt'"),
    (lambda j: j.update(validation={"gaps": [{"between": ["Lower", "Upper"]}]}), "give mm or at_least_mm"),
    (lambda j: j["steps"][1]["mates"].append({"face": {"z": 0}, "againts": {"item": "Lower", "face": {"z": 10}}}), "againts"),
    (lambda j: j["steps"][1]["mates"][0].update(face={"z": 0, "x": 1}), "face: give one of x, y and z"),
    (lambda j: j["outputs"].update(drawing={"sections": [{"name": "A", "across": "y", "whole": ["Shaft"]}]}), "outputs/drawing/sections/A: there is no item 'Shaft'"),
    (lambda j: j["outputs"].update(drawing={"sections": [{"name": "A", "across": "y"}, {"name": "A", "across": "x"}]}), "outputs/drawing/sections: two are called A"),
    (lambda j: j["steps"][1]["mates"].append({"axis": {"along": "z"}, "face": {"z": 0}, "against": {"item": "Lower", "face": {"z": 10}}}), "steps/1/mates/3"),
])
def test_a_wrong_job_is_told_why(change, says):
    _, problems = schema.prepare(changed(change))
    assert any(says in p for p in problems), problems


def test_a_section_can_stand_at_a_parameter():
    job = changed(lambda j: (j.setdefault("parameters", {}).update(middle=12), j["outputs"].update(drawing={"sections": [{"name": "A", "across": "y", "at_mm": {"expr": "middle / 2"}}]})))
    out, problems = schema.prepare(job)
    assert problems == [] and out["outputs"]["drawing"]["sections"][0]["at_mm"] == 6


def test_names_that_bolts_make_can_be_used_later():
    job = changed(lambda j: j.update(validation={"gaps": [{"between": ["Bolts 1", "Bolts 2"], "at_least_mm": 20}], "count": {"Screw": 2}}))
    assert schema.prepare(job)[1] == []
