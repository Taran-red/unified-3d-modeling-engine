"""Loading docks as real IFC, measured with the verifier's code (blender/dockcheck.py), and what that code says of ones with faults. Needs IfcOpenShell 0.9
(Bonsai's version) like test_shapes_ifc.py; skipped otherwise."""
import copy

import numpy as np
import pytest

from test_cladding_ifc import item  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_shapes_ifc import KINDS, model

import dockcheck as dc  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402

DOCK = {"yard_mm": 1200, "canopy": {"out_mm": 3000, "clear_mm": 4700}}
WANT = {"width": 2000, "length": 2500, "deep": 600, "wall": 200, "base": 200, "yard": 1200, "bumper": {"size": [250, 500], "out": 100}, "canopy": {"out": 3000, "clear": 4700, "thick": 150}}
plain = lambda v: v  # noqa: E731


def made(version="IFC4", prefix="MILLI", turn=0, edge=300, with_wall=False, **f):
    """(ifc, the dock, floor, door wall) of a dock at a 3 m door in a 12 m wall; the floor's edge lies `edge` mm outside the wall's face. The building lies left of the wall."""
    ifc, make = model(version, prefix)
    c, s = np.cos(np.radians(turn)), np.sin(np.radians(turn))
    at = lambda x, y: [float(x * c - y * s), float(x * s + y * c)]  # noqa: E731
    floor = make("slab", "Floor", container="$g", outline_mm=[at(-500, -edge), at(12500, -edge), at(12500, 9000), at(-500, 9000)], depth_mm=200)
    wall = make("wall", "W", container="$g", start_mm=at(0, 0), end_mm=at(12000, 0), thickness_mm=200, height_mm=5000, align="left")
    door = make("opening", "Gate", host={"guid": wall.GlobalId}, offset_mm=4000, width_mm=3000, height_mm=3000, fill={"ifc_class": "IfcDoor", "kind": "sectional"})
    if with_wall:
        make("wall", "Dock wall", container="$g", start_mm=at(-500, -edge), end_mm=at(12500, -edge), thickness_mm=250, height_mm=1300, base_mm=-1500, align="left", **{"as": "dw"})
        f["dock_wall"] = "$Dock wall"
    whole = make("loading_dock", "Dock 1", door={"guid": door.GlobalId}, floor={"guid": floor.GlobalId}, **{**DOCK, **f})
    frame = np.eye(4)
    frame[:3, 0], frame[:3, 1], frame[:3, 3] = [c, s, 0], [-s, c, 0], [*at(5500, -edge), 0]
    return ifc, whole, floor, wall, frame


def looked(whole, floor, wall, frame, want=WANT):
    parts = [{**item(p, plain), "sort": dc.sort(p)} for p in ue.get_parts(whole)]
    return dc.dock(parts, item(floor, plain), item(wall, plain), frame, want)


@pytest.mark.parametrize("version,prefix", KINDS)
@pytest.mark.parametrize("turn", [0, 30])
def test_a_dock_at_a_door(version, prefix, turn):
    ifc, whole, floor, wall, frame = made(version, prefix, turn, material="C30/37")
    assert looked(whole, floor, wall, frame) == []
    parts = {p.Name: p for p in ue.get_parts(whole)}
    assert set(parts) == {"Dock 1 " + n for n in ("pit wall 1", "pit wall 2", "pit wall 3", "pit base", "leveller", "bumper 1", "bumper 2", "canopy")}
    assert whole.ObjectType == "Loading dock" and "1200 mm above the yard" in whole.Description and "312 mm" in whole.Description
    assert [m.Name for m in ue.get_materials(parts["Dock 1 pit base"])] == ["C30/37"] and not ue.get_materials(parts["Dock 1 leveller"])
    for link in [*ifc.by_type("IfcRelVoidsElement"), *ifc.by_type("IfcRelFillsElement")] if version == "IFC2X3" else ():
        link.OwnerHistory = link.OwnerHistory or ifc.by_type("IfcOwnerHistory")[0]  # as the worker does before it saves
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


def test_other_sizes_no_canopy_no_bumpers():
    ifc, whole, floor, wall, frame = made(width_mm=2200, length_mm=3000, pit_depth_mm=700, wall_mm=250, base_mm=150, bumpers=False, canopy=None)
    want = {**WANT, "width": 2200, "length": 3000, "deep": 700, "wall": 250, "base": 150, "bumper": None, "canopy": None}
    assert looked(whole, floor, wall, frame, want) == [] and len(ue.get_parts(whole)) == 5


def test_its_pit_goes_through_the_dock_wall():
    ifc, whole, floor, wall, frame = made(with_wall=True)
    dock_wall = next(w for w in ifc.by_type("IfcWall") if w.Name == "Dock wall")
    assert looked(whole, floor, wall, frame) == [] and len(dock_wall.HasOpenings) == 1
    assert dc.in_the_way([item(p, plain) for p in ue.get_parts(whole)], item(dock_wall, plain), frame) is False


@pytest.mark.parametrize("change", [{"width": 2050}, {"length": 2450}, {"deep": 590}, {"wall": 220}, {"base": 180}, {"yard": 1250}, {"bumper": None}, {"canopy": None},
                                    {"bumper": {"size": [250, 500], "out": 130}}, {"canopy": {"out": 2900, "clear": 4700, "thick": 150}}, {"canopy": {"out": 3000, "clear": 4800, "thick": 150}}])
def test_the_check_sees_any_other_size(change):
    _, whole, floor, wall, frame = made()
    assert looked(whole, floor, wall, frame, {**copy.deepcopy(WANT), **change}) != []


def test_the_check_sees_what_is_missing_or_out_of_place():
    ifc, whole, floor, wall, frame = made()
    parts = [{**item(p, plain), "sort": dc.sort(p), "name": p.Name} for p in ue.get_parts(whole)]
    look = lambda ps: dc.dock(ps, item(floor, plain), item(wall, plain), frame, WANT)  # noqa: E731
    assert look(parts) == []
    for p in parts:
        assert look([q for q in parts if q is not p]), p["name"] + " missing"
        for way in ([40, 0, 0], [0, 40, 0], [0, 0, 40]):
            assert look([q if q is not p else {**p, "verts": p["verts"] + way} for q in parts]), f"{p['name']} moved by {way}"
    aside = frame.copy()
    aside[0, 3] += 30
    assert dc.dock(parts, item(floor, plain), item(wall, plain), aside, WANT)


def test_a_door_that_is_no_dock_is_refused():
    with pytest.raises(ValueError, match="doesn't reach"):
        made(edge=-400)
    with pytest.raises(ValueError, match="yard"):
        made(yard_mm=700)


def test_a_canopy_that_would_cross_the_door_is_refused():
    with pytest.raises(ValueError, match="top of its door"):
        made(canopy={"out_mm": 3000, "clear_mm": 4000})


def test_the_verifier_finds_the_dock_from_the_door_and_the_floor():
    for turn in (0, 30, 200):
        ifc, whole, floor, wall, frame = made(turn=turn)
        door = item(next(d for d in ifc.by_type("IfcDoor")), plain)
        way = np.eye(4)
        way[:3, :3] = frame[:3, :3] @ np.diag([-1.0, -1, 1])  # the wall may just as well run the other way
        for axes in (frame, way):
            assert np.allclose(dc.where(door, item(floor, plain), axes[:3, :3], 1200), frame, atol=0.5)


def test_plans_say_how_far_it_lies_above_the_yard():
    import pitcheck as pc
    ifc, whole, floor, wall, frame = made(turn=30)
    parts = [item(p, plain) for p in ue.get_parts(whole) if dc.sort(p) in ("IfcWall", "IfcSlab")]
    said = pc.plan_names([{"guid": "g", "name": whole.Name, "kind": whole.ObjectType, "says": whole.Description, "way": frame[:2, 0], "parts": parts}], lambda p: np.asarray(p)[:2])
    assert said["g"]["text"] == "Dock 1, 1200 above yard"


def test_a_canopy_that_hangs_too_low_is_said_to_be_too_low():
    _, whole, floor, wall, frame = made()
    said = " ".join(looked(whole, floor, wall, frame, {**WANT, "canopy": {"out": 3000, "clear": 4800, "thick": 150}}))
    assert "3500 to 3650 mm in height, not 3600 to 3750" in said
