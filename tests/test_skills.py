"""Skills served by the server: catalogue, served text, and api checks against this Blender's IfcOpenShell."""
import json
import re

import pytest

from unified_3d_modeling_engine import schema
from unified_3d_modeling_engine import skill_index as skills
from unified_3d_modeling_engine.state import ROOT


def test_catalogue_has_main_skill_then_reference_skills():
    cat = skills.catalogue()
    assert list(cat)[0] == "unified-3d-modeling-engine" and not cat["unified-3d-modeling-engine"]["reference"]
    assert len(cat) == 24 and all(g["reference"] == n.startswith("ifc-") for n, g in cat.items())
    for name, g in cat.items():
        assert g["description"], name
        for f in g["files"]:  # every reference file is served
            assert skills.read(name, f)


def test_served_skill_carries_the_adapter_note_and_its_mismatches():
    text = skills.read("ifc-profiles")
    assert text.startswith("> **Note.**")
    assert "model_mm" in text
    assert "no function profile.add_parameterised_profile (did you mean profile.add_parameterized_profile" in text
    main = skills.SKILLS / "unified-3d-modeling-engine" / "SKILL.md"
    assert skills.read("unified-3d-modeling-engine") == main.read_text(encoding="utf-8")  # the main skill is served as written


def test_unknown_topic_and_file_suggest():
    with pytest.raises(ValueError, match="did you mean ifc-profiles"):
        skills.read("ifc-profile")
    with pytest.raises(ValueError, match="references/examples.md"):
        skills.read("ifc-profiles", "examples.md")


def test_references_reads_both_call_spellings_with_keywords():
    text = "```python\nifcopenshell.api.run(\"spatial.assign_container\", model, product=w, relating_structure=s)\n" \
           "ifcopenshell.api.root.create_entity(model, ifc_class=\"IfcWall\")\n```\nprose: ifcopenshell.api.void.add_opening\n"
    refs = {(c, tuple(k) if k is not None else None) for c, k, _ in skills.references(text)}
    assert ("spatial.assign_container", ("product", "relating_structure")) in refs
    assert ("root.create_entity", ("ifc_class",)) in refs
    assert ("void.add_opening", None) in refs
    assert set(skills.compat(text)) == {
        "spatial.assign_container has no argument product (it takes: products, relating_structure)",
        "no module ifcopenshell.api.void"}


@pytest.mark.parametrize("call,args,expect", [
    ("root.create_entity", {"ifc_class": "IfcWall"}, None),
    ("void.add_opening", {}, "use feature (void.add_opening -> feature.add_feature"),
    ("profile.add_parameterised_profile", {}, "did you mean profile.add_parameterized_profile"),
    ("spatial.assign_container", {"product": "$w", "relating_structure": "$s"}, "has no argument product"),
    ("profile.add_parameterized_profile", {}, "needs argument ifc_class"),
    ("project.create_file", {}, "new_project"),
])
def test_job_calls_checked_against_manifest(call, args, expect):
    got = skills.check_job_call(call, args)
    assert (got == []) if expect is None else (expect in got[0]), got


def _job(*features):
    return {"schema_version": 1, "job_id": "t-r1", "document_type": "ifc_new", "units": "mm", "parameters": {},
            "dependencies": {}, "outputs": {"model": "t.ifc"}, "validation": {},
            "features": [{"op": "new_project", "name": "T", "storeys": [{"name": "G", "elevation_mm": 0, "as": "g"}]},
                         *features]}


def test_check_job_names_the_guides_and_catches_mm_in_attributes():
    probs = schema.check(_job({"op": "api", "call": "void.add_opening", "args": {}}))
    assert len(probs) == 1 and "read get_skill: ifc-api" in probs[0]
    probs = schema.check(_job(
        {"op": "api", "call": "profile.add_parameterized_profile", "args": {"ifc_class": "IfcIShapeProfileDef"}, "as": "p"},
        {"op": "api", "call": "profile.edit_profile", "args": {"profile": "$p", "attributes": {"OverallWidth": {"mm": 200}}}}))
    assert len(probs) == 1 and "model_mm" in probs[0]
    assert schema.check(json.loads((ROOT / "jobs" / "examples" / "demo-column-r2.json").read_text(encoding="utf-8"))) == []


def test_failed_api_call_points_at_skills():
    assert skills.for_call("profile.edit_profile")[:2] == ["ifc-api", "ifc-profiles"]
    assert "ifc-materials" in skills.for_call("material.add_material_set")


def test_the_machine_parts_skill_is_served_as_it_is_and_its_example_is_a_good_job():
    for name in ("machine-parts", "sheet-metal", "welded-frames", "assemblies", "flow-diagrams", "electrical-diagrams", "hydraulics-and-pneumatics", "drafting"):
        assert skills.read(name).startswith(f"---\nname: {name}")
    text = skills.read("machine-parts")
    assert text.startswith("---\nname: machine-parts")  # the note about IfcOpenShell calls is for the ifc-* skills
    job = json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))
    assert schema.report(job) == {"problems": []}
    ops = {b["properties"]["op"]["const"] for b in json.loads((ROOT / "schemas/part.schema.json").read_text(encoding="utf-8"))["$defs"]["feature"]["oneOf"]}
    assert all(f"`{op}`" in text for op in ops)


def test_the_example_in_the_assemblies_skill_is_a_valid_job():
    text = (skills.SKILLS / "assemblies" / "SKILL.md").read_text(encoding="utf-8")
    job = json.loads(re.search(r"```json\n(\{\"schema_version.*?)\n```", text, re.S)[1])
    assert job["document_type"] == "assembly" and schema.prepare(job)[1] == []


def test_the_example_in_the_sheet_metal_skill_is_a_valid_job():
    text = (skills.SKILLS / "sheet-metal" / "SKILL.md").read_text(encoding="utf-8")
    job = json.loads(re.search(r"```json\n(\{\"schema_version.*?)\n```", text, re.S)[1])
    assert job["document_type"] == "sheet_metal" and schema.report(job) == {"problems": []}


def test_the_example_in_the_flow_diagrams_skill_is_a_valid_job():
    text = (skills.SKILLS / "flow-diagrams" / "SKILL.md").read_text(encoding="utf-8")
    job = json.loads(re.search(r"```json\n(\{\"schema_version.*?)\n```", text, re.S)[1])
    assert job["document_type"] == "flow_diagram" and schema.report(job) == {"problems": []}


def test_the_example_in_the_electrical_diagrams_skill_is_a_valid_job():
    text = (skills.SKILLS / "electrical-diagrams" / "SKILL.md").read_text(encoding="utf-8")
    job = json.loads(re.search(r"```json\n(\{\"schema_version.*?)\n```", text, re.S)[1])
    assert job["document_type"] == "electrical_diagram" and schema.report(job) == {"problems": []}


def test_the_example_in_the_hydraulics_skill_is_a_valid_job():
    text = (skills.SKILLS / "hydraulics-and-pneumatics" / "SKILL.md").read_text(encoding="utf-8")
    job = json.loads(re.search(r"```json\n(\{\"schema_version.*?)\n```", text, re.S)[1])
    assert job["document_type"] == "fluid_power_diagram" and schema.report(job)["problems"] == []


def test_the_example_in_the_drafting_skill_is_a_valid_job():
    text = (skills.SKILLS / "drafting" / "SKILL.md").read_text(encoding="utf-8")
    job = json.loads(re.search(r"```json\n(\{\"schema_version.*?)\n```", text, re.S)[1])
    assert job["document_type"] == "drafting" and schema.report(job)["problems"] == []
