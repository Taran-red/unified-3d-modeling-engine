"""A hall's skin as real IFC, measured with the verifier's code, and what that code says of one with faults. Needs IfcOpenShell 0.9 (Bonsai's
version) like test_shapes_ifc.py; skipped otherwise."""
import copy

import numpy as np
import pytest

from test_shapes_ifc import KINDS, mesh, model  # noqa: I001  (skips without IfcOpenShell 0.9)

import claddingcheck as cc  # noqa: E402
import elements  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402

HALL = {"at_mm": [1000, 2000], "span_mm": 24000, "bay_mm": 6000, "bays": 3, "eaves_mm": 7000, "pitch_deg": 6, "column": "HEA400", "rafter": "IPE450",
        "eaves_beam": "HEA160", "brace": {"shape": "pipe", "diameter_mm": 114.3, "wall_mm": 5}, "material": "S355"}
BAR = {"shape": "box", "width_mm": 80, "depth_mm": 200, "wall_mm": 4}
SKIN = {"purlin": BAR, "rail": BAR, "post": "IPE300", "roof_mm": 100, "wall_mm": 80, "openings": [
    {"name": "Gate", "wall": "first_line", "offset_mm": 7000, "width_mm": 4000, "height_mm": 4500, "fill": {"ifc_class": "IfcDoor"}},
    {"name": "Strip", "wall": "last_line", "offset_mm": 4000, "width_mm": 9000, "height_mm": 1200, "sill_mm": 2500, "fill": {"ifc_class": "IfcWindow"}},
    {"name": "End gate", "wall": "end", "offset_mm": 7000, "width_mm": 4000, "height_mm": 4500}]}
BOX = {"shape": "box", "width": 80, "depth": 200, "wall": 4}
ASKED = {"span": 24000, "spans": 1, "bays": [6000] * 3, "eaves": 7000, "pitch": 6, "column": "HEA400", "purlin": BOX, "rail": BOX, "post": "IPE300", "roof": 100, "wall": 80,
         "purlin_spacing": 1500, "rail_spacing": 1800, "post_spacing": 6000, "base": 0, "overhang": 0,
         "openings": [{**{k.removesuffix("_mm"): v for k, v in o.items() if k != "fill"}, "sill": o.get("sill_mm", 0), "fill": o.get("fill", {}).get("ifc_class")} for o in SKIN["openings"]]}


def item(e, back):
    verts, faces = mesh(e)
    return {"name": e.Name, "class": e.is_a(), "kind": ue.get_predefined_type(e), "verts": back(np.asarray(verts, float)), "faces": np.asarray(faces)}


def built(version="IFC4", prefix="MILLI", hall=None, asked=None, **changes):
    ifc, make = model(version, prefix)
    size = {**HALL, **(hall or {})}
    steel = make("steel_hall", "Hall", container="$g", **size)
    a = np.radians(size.get("direction_deg", 0))
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    back = lambda v: (v - [1000, 2000, 0]) @ turn  # noqa: E731
    skin = make("hall_cladding", "Skin", hall={"guid": steel.GlobalId}, **{**SKIN, **changes})
    made = elements.SKINS[skin.GlobalId]
    by = ifc.by_guid
    fills = [r.RelatedBuildingElement for w in made["walls"].values() for v in by(w).HasOpenings for r in v.RelatedOpeningElement.HasFillings]
    parts = {"steel": [item(e, back) for e in ue.get_parts(skin)], "roof": [item(e, back) for e in ue.get_parts(by(made["roof"]))],
             "walls": {k: item(by(g), back) for k, g in made["walls"].items()}, "fills": [item(e, back) for e in fills],
             "hall": [item(e, back) for e in ue.get_decomposition(steel) if e.Representation]}
    return ifc, skin, parts, {**ASKED, **(asked or {})}


@pytest.mark.parametrize("version,prefix", KINDS)
def test_a_skin(version, prefix):
    ifc, skin, parts, asked = built(version, prefix)
    found = cc.measure(parts, asked)
    assert found["problems"] == []
    assert skin.is_a("IfcElementAssembly") and ue.get_container(skin).Name == "Ground"
    assert [w.Name for w in ifc.by_type("IfcWall")] == ["Skin first line", "Skin last line", "Skin start gable", "Skin end gable"]
    assert {ue.get_container(w).Name for w in ifc.by_type("IfcWall")} == {"Ground"} and len(ifc.by_type("IfcRoof")) == 1
    for link in ifc.by_type("IfcRelFillsElement") if version == "IFC2X3" else ():
        link.OwnerHistory = link.OwnerHistory or ifc.by_type("IfcOwnerHistory")[0]  # as the worker does before it saves
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


def test_what_is_measured_of_it():
    found = cc.measure(*plain())
    high = lambda y: 7000 + (y + 195) * np.tan(np.radians(6)) + 200 / np.cos(np.radians(6))  # noqa: E731
    long, half = 18000 + 2 * (150 + 200 + 80), 12000 + 195 + 200 + 80
    assert found["roof_m2"] == pytest.approx(2 * long * half / np.cos(np.radians(6)) / 1e6, rel=1e-3)
    assert found["walls_m2"] == pytest.approx(2 * long * high(-475) / 1e6 + (24790 * (high(-395) + high(12000))) / 1e6 - 18 - 18 - 10.8, rel=1e-3)
    assert found["purlins"] == 2 * 9 * 3 or found["purlins"] == 2 * 10 * 3


@pytest.mark.parametrize("hall,change,asked", [
    ({"spans": 2, "direction_deg": 90}, {}, {"spans": 2}), ({"pitch_deg": 0}, {}, {"pitch": 0}), ({"pitch_deg": 20, "direction_deg": 30}, {"overhang_mm": 300}, {"pitch": 20, "overhang": 300}),
    ({}, {"base_mm": 300, "openings": [], "purlin": "IPE160", "rail": "IPE140", "post_spacing_mm": 3000}, {"base": 300, "openings": [], "purlin": "IPE160", "rail": "IPE140", "post_spacing": 3000})])
def test_other_skins(hall, change, asked):
    _, _, parts, want = built(hall=hall, asked=asked, **change)
    assert cc.measure(parts, want)["problems"] == []


def test_a_gate_through_the_plinth():
    ifc, _, parts, asked = built(asked={"base": 400}, base_mm=400)
    assert cc.measure(parts, asked)["problems"] == []
    gate = next(p for p in parts["fills"] if p["name"] == "Gate")
    assert gate["verts"][:, 2].min() == pytest.approx(0, abs=0.1)


def test_materials():
    ifc, skin, _, _ = built(material="S350GD", panel_material="Sandwich panel")
    names = lambda e: {m.Name for m in ue.get_materials(e)}  # noqa: E731
    assert all("S350GD" in names(p) for p in ue.get_parts(skin)) and all(names(w) == {"Sandwich panel"} for w in ifc.by_type("IfcWall"))
    assert all(names(s) == {"Sandwich panel"} for s in ue.get_parts(ifc.by_type("IfcRoof")[0]))


PLAIN = []


def plain():
    """The parts of the usual skin, built once: each test gets lists and meshes of its own to spoil."""
    if not PLAIN:
        PLAIN.extend(built()[2:])
    parts = copy.deepcopy(PLAIN[0])
    return parts, {**PLAIN[1]}


def pick(parts, where, test, n=0):
    return [p for p in (parts[where].values() if where == "walls" else parts[where]) if test(p)][n]


def moved(where, test, by, n=0):
    def spoil(parts):
        p = pick(parts, where, test, n)
        p["verts"] = p["verts"] + np.array(by, float)
    return spoil


def gone(where, test, n=0):
    return lambda parts: parts[where].remove(pick(parts, where, test, n))


def is_kind(kind):
    return lambda p: p["kind"] == kind


def flat(p):
    return p["class"] == "IfcMember" and p["kind"] != "PURLIN" and np.ptp(p["verts"][:, 2]) < 100


def in_front(p):
    return flat(p) and "rail first line" in p["name"]


def upright(p):
    return p["class"] == "IfcMember" and np.ptp(p["verts"][:, 2]) > 1000


@pytest.mark.parametrize("spoil,said", [
    (moved("steel", is_kind("PURLIN"), [0, 0, 8]), "purlin"), (gone("steel", is_kind("PURLIN"), 7), "purlin"), (moved("steel", is_kind("PURLIN"), [40, 0, 0]), "purlin"),
    (moved("steel", in_front, [0, -6, 0]), "stands off"), (gone("steel", flat), "rail"), (moved("steel", in_front, [200, 0, 0]), "nothing holds"),
    (gone("steel", upright), "Gate"), (moved("steel", upright, [60, 0, 0]), "Gate"),
    (gone("steel", lambda p: p["class"] == "IfcColumn"), "post"), (moved("steel", lambda p: p["class"] == "IfcColumn", [0, 0, -60]), "post"),
    (moved("roof", lambda p: True, [0, 0, 12]), "roof"), (moved("walls", lambda p: True, [0, -10, 0]), "first line"), (moved("walls", lambda p: True, [0, 0, -30]), "first line"),
    (moved("fills", lambda p: p["class"] == "IfcDoor", [100, 0, 0]), "Gate"), (gone("fills", lambda p: p["class"] == "IfcWindow"), "Strip"),
    (lambda parts: parts["steel"].append({**parts["steel"][3], "name": "Twin"}), "Twin")])
def test_faults_are_found(spoil, said):
    parts, asked = plain()
    spoil(parts)
    problems = cc.measure(parts, asked)["problems"]
    assert problems and said in " ".join(problems), problems


GATE = ASKED["openings"][0]


@pytest.mark.parametrize("change", [{"purlin_spacing": 1200}, {"rail_spacing": 1500}, {"post_spacing": 4000}, {"roof": 120}, {"wall": 100}, {"base": 200}, {"overhang": 150},
                                    {"purlin": "IPE160"}, {"rail": "IPE160"}, {"post": "IPE330"}, {"openings": ASKED["openings"][1:]},
                                    {"openings": [{**GATE, "offset": 7100}, *ASKED["openings"][1:]]}, {"openings": [{**GATE, "height": 4600}, *ASKED["openings"][1:]]}])
def test_a_skin_other_than_asked_for_is_found(change):
    parts, asked = plain()
    assert cc.measure(parts, {**asked, **change})["problems"]


def test_every_piece_of_rail_counts():
    parts, asked = plain()
    rails = [p["name"] for p in parts["steel"] if flat(p) and " rail " in p["name"]]
    missed = []
    for name in rails:
        for spoiled in ("gone", "lower"):
            some = {**parts, "steel": [{**p, "verts": p["verts"] - [0, 0, 700]} if p["name"] == name and spoiled == "lower" else p for p in parts["steel"] if p["name"] != name or spoiled == "lower"]}
            if not cc.measure(some, asked)["problems"]:
                missed.append((name, spoiled))
    assert not missed, f"{len(missed)} of {2 * len(rails)}: {missed[:12]}"


def test_a_column_or_a_brace_in_a_doorway_is_found():
    parts, asked = plain()
    column = next(p for p in parts["hall"] if p["class"] == "IfcColumn" and abs(p["verts"][:, 0].mean() - 6000) < 300 and p["verts"][:, 1].mean() < 5000)
    column["verts"] = column["verts"] + [2500, 0, 0]
    assert any("Gate" in p and column["name"] in p for p in cc.measure(parts, asked)["problems"])


def test_what_cant_be_built_says_which_skin():
    with pytest.raises(ValueError, match="hall cladding 'Skin': Gate"):
        built(openings=[{**SKIN["openings"][0], "offset_mm": 500}])


def test_it_needs_a_hall_of_this_job():
    ifc, make = model()
    with pytest.raises(ValueError, match="steel_hall"):
        make("hall_cladding", "Skin", hall="$g", **SKIN)


def test_a_rooflight_in_the_panels():
    ifc, make = model()
    steel = make("steel_hall", "Hall", container="$g", **{**HALL, "at_mm": [0, 0]})
    skin = make("hall_cladding", "Skin", hall={"guid": steel.GlobalId}, **{**SKIN, "openings": []})
    roof = ifc.by_guid(elements.SKINS[skin.GlobalId]["roof"])
    light = make("roof_window", "Light", host={"guid": roof.GlobalId}, at_mm=[9000, 5000], width_mm=1200, height_mm=3000)
    assert light.is_a("IfcWindow")
    slabs = [item(e, lambda v: v) for e in ue.get_parts(roof)]
    parts = {"steel": [item(e, lambda v: v) for e in ue.get_parts(skin)], "roof": slabs, "fills": [], "hall": [item(e, lambda v: v) for e in ue.get_decomposition(steel) if e.Representation],
             "walls": {k: item(ifc.by_guid(g), lambda v: v) for k, g in elements.SKINS[skin.GlobalId]["walls"].items()}}
    cut = next(s["name"] for s in slabs if "left" in s["name"])
    asked = {**ASKED, "openings": []}
    assert cc.measure(parts, {**asked, "rooflights": {cut: 1200 * 3000}})["problems"] == []
    assert any("roof panel has" in p for p in cc.measure(parts, asked)["problems"]), "a hole nobody asked for is found"
    whole = next(s["name"] for s in slabs if "right" in s["name"])
    assert cc.measure(parts, {**asked, "rooflights": {whole: 1200 * 3000}})["problems"]
