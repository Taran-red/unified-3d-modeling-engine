"""Assemblies put together (sidecar/make_assembly.py) and measured again from the STEP file by a second program (sidecar/check_assembly.py)."""
import copy
import csv
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sidecar"))

import check_assembly  # noqa: E402
import make_assembly  # noqa: E402

from unified_3d_modeling_engine import schema  # noqa: E402

UNIT = json.loads((ROOT / "jobs/examples/demo-bearing-unit-r1.json").read_text(encoding="utf-8"))
del UNIT["outputs"]["drawing"]  # its sheet is looked at in test_assemblydrawing.py and test_assembly_job.py


def made(job, folder):
    """The job's folder with its STEP file; the maker's error if it stopped."""
    out, problems = schema.prepare(copy.deepcopy(job))
    assert problems == []
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "job.json").write_text(json.dumps(out), encoding="utf-8")
    make_assembly.main(folder)
    return json.loads((folder / "native.json").read_text(encoding="utf-8")).get("error")


def verdict(job, folder, instead=None):
    """What the check says of the file made from `instead`, or from the job itself."""
    assert made(instead or job, folder) is None
    (folder / "job.json").write_text(json.dumps(schema.prepare(copy.deepcopy(job))[0]), encoding="utf-8")
    check_assembly.main(folder)
    return json.loads((folder / "evidence.json").read_text(encoding="utf-8"))


def failed(found):
    return {k: c["problems"] for k, c in found["checks"].items() if not c["ok"]}


def step(job, name):
    return next(s for s in job["steps"] if s["name"] == name)


@pytest.fixture(scope="module")
def unit(tmp_path_factory):
    folder = tmp_path_factory.mktemp("unit")
    return folder, verdict(UNIT, folder)


def test_every_copy_has_its_own_name_and_shares_one_part(unit):
    whole, items = check_assembly.read(unit[0] / "bearing-unit.step")
    assert whole == "Bearing unit"
    assert {i.name for i in items} >= {"Shaft", "Housing bolt 1", "Housing bolt 4", "Housing bolt nut washer 3", "Cover screw 2"} and len({i.name for i in items}) == len(items) == 25
    assert {i.of for i in items} == set(UNIT["parts"])
    text = (unit[0] / "bearing-unit.step").read_text(encoding="utf-8")
    assert text.count("= PRODUCT(") == 1 + len(UNIT["parts"])


def test_the_bearing_unit_passes(unit):
    found = unit[1]
    assert failed(found) == {} and set(found["checks"]) >= {"items", "parts", "mates", "threads", "clashes", "asked"}
    assert found["measured"]["items"] == 25 and found["measured"]["size_mm"][:2] == pytest.approx([220, 160], abs=0.001)
    assert (unit[0] / "preview.png").stat().st_size > 5000


def test_threads_say_how_far_they_reach(unit):
    threads = {t["screw"]: t for t in unit[1]["measured"]["threads"]}
    assert threads["Cover screw 1"]["into"] == "Housing" and threads["Cover screw 1"]["reach_mm"] == pytest.approx(8, abs=0.01)
    assert threads["Housing bolt 2"]["into"] == "Housing bolt nut 2" and threads["Housing bolt 2"]["reach_mm"] == pytest.approx(10.8, abs=0.01)


def test_the_parts_list_counts_and_weighs(unit):
    rows = list(csv.DictReader(open(unit[0] / "parts.csv", encoding="utf-8")))
    assert [r["Pos"] for r in rows] == [str(i + 1) for i in range(len(rows))] and {r["Part"]: int(r["Qty"]) for r in rows} == {
        "Base plate": 1, "Housing": 1, "Bearing": 1, "Shaft": 1, "Cover": 1, "Housing bolt": 4, "M12 washer": 8, "M12 nut": 4, "Cover screw": 4}
    bolt = next(r for r in rows if r["Part"] == "Housing bolt")
    assert bolt["Number"] == "ISO 4014 - M12 x 55" and float(bolt["All kg"]) == pytest.approx(4 * float(bolt["Each kg"]), abs=0.002)
    assert sum(float(r["All kg"]) for r in rows) == pytest.approx(unit[1]["measured"]["mass_kg"], abs=0.01)
    assert next(r for r in rows if r["Part"] == "Shaft")["Material"] == "C45"


def test_a_shaft_that_can_turn_is_told_not_refused(unit):
    assert "Shaft" in unit[1]["measured"]["can_turn"] and "Cover" not in unit[1]["measured"]["can_turn"]


# ---- files that differ from their job

def changed(change):
    job = copy.deepcopy(UNIT)
    change(job)
    return job


FAULTS = {
    "a cover left 1 mm up": (lambda j: step(j, "Cover")["mates"][0].update(gap_mm=1), "mates", "Cover"),
    "a shaft at the wrong end of the bearing": (lambda j: step(j, "Shaft")["mates"][0]["against"].update(face={"z": 18}), "mates", "Shaft"),
    "a housing a quarter turn round": (lambda j: step(j, "Housing")["mates"][2]["axis"].update(at_mm=[-50, 50]), "mates", "Housing"),
    "bolts from below": (lambda j: j["steps"][5].update(head_on={"item": "Base plate", "face": {"z": 0}}, nut={"part": "M12 nut", "item": "Housing", "face": {"z": 15}, "washer": "M12 washer"}), "mates", "Housing bolt"),
    "no washers under the heads": (lambda j: j["steps"][5].pop("washer"), "items", "Housing bolt washer 1"),
    "a thinner cover": (lambda j: j["parameters"].update(cover=7), "parts", "Cover"),
    "another bearing": (lambda j: (j["parts"]["Bearing"].update(standard="6207"), step(j, "Shaft")["mates"].pop(1), step(j, "Shaft")["mates"].append(
        {"axis": {"along": "z"}, "in_line_with": {"item": "Housing", "axis": {"along": "z"}}})), "parts", "Bearing"),
    "longer screws": (lambda j: j["parts"]["Cover screw"].update(length_mm=20), "parts", "Cover screw"),
}


@pytest.mark.parametrize("what", FAULTS)
def test_a_fault_is_named(what, tmp_path):
    change, check, word = FAULTS[what]
    problems = failed(verdict(UNIT, tmp_path, changed(change)))
    assert any(word in p for p in problems.get(check, [])), problems


# ---- jobs that ask for something that doesn't fit

ASKED = {
    "a screw that hits the bottom of its hole": (lambda j: j["parts"]["Cover screw"].update(length_mm=25), "clashes", "Housing and Cover screw 1"),
    "a screw longer than the thread": (lambda j: j["parts"]["Cover screw"].update(length_mm=22), "threads", "Cover screw 1"),
    "a bolt too short for its nut": (lambda j: j["parts"]["Housing bolt"].update(length_mm=50), "threads", "Housing bolt 1"),
    "a nut that runs out of thread": (lambda j: (j["parameters"].update(plate=5), j["parts"]["Housing bolt"].update(length_mm=60)), "threads", "Housing bolt 1"),
    "a screw into a plain hole": (lambda j: j["parts"]["Housing"]["features"][5].update({"diameter_mm": 6.6, "depth_mm": 16}) or [j["parts"]["Housing"]["features"][5].pop(k) for k in ("thread", "thread_mm")], "threads", "Cover screw 1"),
    "a shaft too thick for the cover": (lambda j: j["parts"]["Cover"]["features"][1].update(diameter_mm=39), "clashes", "Shaft and Cover"),
    "a wrong gap": (lambda j: j["validation"]["gaps"][0].update(mm=10), "asked", "Shaft and Cover"),
    "a wrong count": (lambda j: j["validation"]["count"].update({"M12 nut": 6}), "asked", "M12 nut"),
}


@pytest.mark.parametrize("what", ASKED)
def test_what_does_not_fit_is_named(what, tmp_path):
    change, check, word = ASKED[what]
    problems = failed(verdict(changed(change), tmp_path))
    assert any(word in p for p in problems.get(check, [])), problems


def test_a_screw_that_clashes_is_told_once(tmp_path):
    assert set(failed(verdict(changed(ASKED["a screw that hits the bottom of its hole"][0]), tmp_path))) == {"clashes"}


def test_a_clash_may_be_allowed(tmp_path):
    job = changed(lambda j: (j["parts"]["Cover"]["features"][1].update(diameter_mm=39), j["validation"].update(may_clash=[["Shaft", "Cover"]], gaps=[])))
    assert failed(verdict(job, tmp_path)) == {}


# ---- what the maker refuses, in words that say what to do

REFUSED = {
    "a face that isn't there": (lambda j: step(j, "Cover")["mates"][0].update(face={"z": 3}), "Cover has no flat face at z = 3; it has them at 0, 8"),
    "fewer holes": (lambda j: j["steps"][6]["holes"].update(count=6), "Cover has 4 round holes of 6.6 along z, the job says 6"),
    "nothing round there": (lambda j: step(j, "Housing")["mates"][2]["axis"].update(at_mm=[40, 50]), "Housing has nothing round along z at 40, 50"),
}


@pytest.mark.parametrize("what", REFUSED)
def test_the_maker_says_what_is_missing(what, tmp_path):
    change, words = REFUSED[what]
    assert words in made(changed(change), tmp_path)


# ---- small assemblies worked out by hand

def blocks(*steps, **more):
    return {"schema_version": 1, "job_id": "asm-r1", "document_type": "assembly", "units": "mm", "description": "blocks", "assembly": {"name": "Blocks"},
            "parts": {"Block": {"material": {"name": "S235", "density_kg_m3": 7850}, "features": [
                {"op": "extrude", "name": "B", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"rect_mm": [40, 20], "at_mm": [20, 10]}]},
                {"op": "hole", "name": "H", "on": "xy", "from_mm": 10, "into": "-", "at_mm": [[30, 10]], "diameter_mm": 8, "through": True}]}},
            "steps": [{"op": "place", "name": "A", "of": "Block"}, *steps], "outputs": {"model": "blocks.step"}, **more}


def test_a_block_turned_round_a_pin_hole(tmp_path):
    job = blocks({"op": "mate", "name": "B", "of": "Block", "turn_deg": 90, "mates": [
        {"face": {"z": 0}, "against": {"item": "A", "face": {"z": 10}}}, {"axis": {"along": "z", "at_mm": [30, 10]}, "in_line_with": {"item": "A", "axis": {"along": "z", "at_mm": [30, 10]}}}]})
    found = verdict(job, tmp_path)
    assert failed(found) == {}
    # B lies on A, turned by 90 degrees round the hole at 30, 10: its long side goes from y = -20 to 20
    assert found["measured"]["size_mm"] == pytest.approx([40, 40, 20], abs=0.001)
    assert found["measured"]["mass_kg"] == pytest.approx(2 * (8000 - math.pi * 16 * 10) * 7850e-9, abs=1e-5)
    other = copy.deepcopy(job)
    other["steps"][1]["turn_deg"] = 60
    assert any("B" in p for p in failed(verdict(job, tmp_path / "x", other))["mates"])


def test_a_block_that_touches_nothing_is_told(tmp_path):
    found = verdict(blocks({"op": "place", "name": "B", "of": "Block", "at_mm": [0, 0, 50]}), tmp_path)
    assert failed(found) == {} and found["checks"]["clashes"]["warnings"] == ["A touches nothing", "B touches nothing"]


def test_blocks_through_each_other_clash(tmp_path):
    found = verdict(blocks({"op": "place", "name": "B", "of": "Block", "at_mm": [0, 0, 9]}), tmp_path)
    assert failed(found)["clashes"] == [f"A and B go through each other: {800 - math.pi * 16:.1f} mm3"]


def test_a_part_from_a_step_file(tmp_path):
    from build123d import Box, Pos, export_step
    (tmp_path / "inputs").mkdir()
    export_step((Pos(20, 10, 5) * Box(40, 20, 10)).solids()[0], str(tmp_path / "inputs" / "bought.step"))
    job = blocks({"op": "mate", "name": "B", "of": "Bought", "mates": [{"face": {k: 0 if k == "z" else 0}, "level_with" if k != "z" else "against": {"item": "A", "face": {k: 10 if k == "z" else 0}}} for k in "xyz"]})
    job["parts"]["Bought"] = {"from": "bought"}
    job["dependencies"] = {"bought": {"kind": "step", "path": "C:/x/bought.step"}}
    found = verdict(job, tmp_path)
    assert failed(found) == {} and found["measured"]["size_mm"] == pytest.approx([40, 20, 20], abs=0.001)
    assert "mass_kg" not in found["measured"] and "Bought" in str(found["measured"]["mass_unknown"])
