"""Footings as real IFC, measured with the verifier's code, and what that code says of ones with faults. Needs IfcOpenShell 0.9 (Bonsai's version)
like test_shapes_ifc.py; skipped otherwise."""
import copy

import numpy as np
import pytest

from test_cladding_ifc import HALL, SKIN, item  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_shapes_ifc import KINDS, model

import elements  # noqa: E402
import footcheck as fk  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402

UNDER = {"pad": {"size_mm": [1800, 2400], "depth_mm": 600}, "post_pad": {"size_mm": [1100, 1400], "depth_mm": 500}, "pedestal": {"size_mm": [600, 1100], "height_mm": 400},
         "top_mm": -200, "ground_beam": {"width_mm": 300, "depth_mm": 500, "top_mm": -200}}
ASKED = {"span": 24000, "spans": 1, "bays": [6000] * 3, "column": (300, 390), "pad": {"size": [1800, 2400], "depth": 600}, "post_pad": {"size": [1100, 1400], "depth": 500},
         "pedestal": {"size": [600, 1100], "height": 400}, "top": -200, "beam": {"width": 300, "depth": 500, "top": -200}, "outer": [195 + 200 + 80, 150 + 200 + 80]}


@pytest.mark.parametrize("version,prefix", KINDS)
def test_a_pad_with_a_pedestal(version, prefix):
    ifc, make = model(version, prefix)
    el = make("footing", "F", container="$g", at_mm=[4000, 3000], size_mm=[2000, 1500], depth_mm=500, top_mm=-100, direction_deg=30, pedestal={"size_mm": [500, 400], "height_mm": 700}, material="C30/37")
    assert el.is_a("IfcFooting") and ue.get_predefined_type(el) == "PAD_FOOTING" and [m.Name for m in ue.get_materials(el)] == ["C30/37"]
    p = item(el, lambda v: v)
    want = {"at": [4000, 3000], "direction": 30, "size": [2000, 1500], "depth": 500, "top": -100, "pedestal": {"size": [500, 400], "height": 700}}
    assert fk.block(p, want) == []
    for change in ({"at": [4004, 3000]}, {"direction": 31}, {"size": [2000, 1510]}, {"depth": 510}, {"top": -110}, {"pedestal": None}, {"pedestal": {"size": [500, 410], "height": 700}},
                   {"pedestal": {"size": [500, 400], "height": 690}}):
        assert fk.block(p, {**want, **change}), change
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


@pytest.mark.parametrize("kind,sort", [("strip", "STRIP_FOOTING"), ("ground_beam", "FOOTING_BEAM")])
def test_a_strip_and_a_ground_beam(kind, sort):
    ifc, make = model()
    el = make("footing", "S", container="$g", start_mm=[0, 0], end_mm=[3000, 4000], width_mm=600, depth_mm=300, top_mm=-500, kind=kind)
    assert ue.get_predefined_type(el) == sort
    assert fk.block(item(el, lambda v: v), {"at": [1500, 2000], "direction": np.degrees(np.arctan2(4, 3)), "size": [5000, 600], "depth": 300, "top": -500, "pedestal": None}) == []


def built(turn=0, **changes):
    ifc, make = model()
    steel = make("steel_hall", "Hall", container="$g", **{**HALL, "direction_deg": turn})
    skin = make("hall_cladding", "Skin", hall={"guid": steel.GlobalId}, **SKIN)
    whole = make("hall_foundations", "Base", hall={"guid": steel.GlobalId}, cladding={"guid": skin.GlobalId}, **{**UNDER, **changes})
    a = np.radians(turn)
    r = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    back = lambda v: (v - [1000, 2000, 0]) @ r  # noqa: E731
    stand = [e for e in [*ue.get_decomposition(steel), *ue.get_parts(skin)] if e.is_a("IfcColumn") or e.is_a("IfcPlate")]
    return ifc, whole, [item(e, back) for e in ue.get_parts(whole)], [item(e, back) for e in stand]


FLOOR = {"name": "Floor", "class": "IfcSlab", "kind": "FLOOR", "verts": np.array([[x, y, z] for z in (-200, 0) for x, y in ((-900, -900), (19000, -900), (19000, 25000), (-900, 25000))], float),
         "faces": np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])}
PLAIN = []


def plain():
    if not PLAIN:
        PLAIN.extend(built()[2:])
    return copy.deepcopy(PLAIN)


@pytest.mark.parametrize("turn", [0, 90])
def test_the_foundations_of_a_hall(turn):
    ifc, whole, parts, stand = built(turn)  # the model has to outlive its parts
    found = fk.hall(parts, stand, [FLOOR], ASKED)
    assert found["problems"] == [] and found["pads"] == 8 + 6 and found["beams"] == 6 + 8
    assert whole.is_a("IfcElementAssembly") and ue.get_container(whole).Name == "Ground"
    assert found["concrete_m3"] == pytest.approx(8 * (1.8 * 2.4 * .6 + .6 * 1.1 * .4) + 6 * (1.1 * 1.4 * .5 + .6 * 1.1 * .4) + sum(np.prod(np.ptp(p["verts"], 0)) for p in parts if "beam" in p["name"]) / 1e9, abs=0.01)


def test_a_column_that_hangs_over_its_pad_is_found():
    parts, stand = plain()
    assert any("200 mm above" in p for p in fk.hall(parts, stand, [], ASKED)["problems"])


def moved(test, by, n=0):
    def spoil(parts):
        p = [p for p in parts if test(p["name"])][n]
        p["verts"] = p["verts"] + np.array(by, float)
    return spoil


def gone(test, n=0):
    return lambda parts: parts.remove([p for p in parts if test(p["name"])][n])


@pytest.mark.parametrize("spoil,said", [
    (moved(lambda n: "pad column" in n, [15, 0, 0]), "column"), (moved(lambda n: "pad column" in n, [0, 0, -9]), "top"), (gone(lambda n: "pad column" in n, 2), "nothing under"),
    (gone(lambda n: "pad post" in n), "nothing under"), (gone(lambda n: "beam" in n, 3), "no ground beam"), (moved(lambda n: "beam first line" in n, [12, 0, 0]), "ground beam"),
    (moved(lambda n: "beam last line" in n, [0, 12, 0]), "ground beam"), (moved(lambda n: "beam" in n, [0, 0, 12], 1), "ground beam"),
    (lambda parts: parts.append({**parts[0], "name": "Twin"}), "Twin"), (lambda parts: parts.append({**parts[-1], "name": "Twin"}), "Twin")])
def test_faults_are_found(spoil, said):
    parts, stand = plain()
    spoil(parts)
    problems = fk.hall(parts, stand, [FLOOR], ASKED)["problems"]
    assert problems and said in " ".join(problems), problems


@pytest.mark.parametrize("change", [{"pad": {"size": [1800, 2500], "depth": 600}}, {"post_pad": {"size": [1100, 1400], "depth": 600}}, {"pedestal": None}, {"top": -190}, {"beam": None},
                                    {"beam": {"width": 350, "depth": 500, "top": -200}}, {"outer": [195, 150]}])
def test_foundations_other_than_asked_for_are_found(change):
    parts, stand = plain()
    assert fk.hall(parts, stand, [FLOOR], {**ASKED, **change})["problems"]
