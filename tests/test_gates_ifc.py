"""Sectional, roller and sliding doors as real IFC, in walls and in a hall's skin, measured with the verifier's code (blender/gatecheck.py).
Needs IfcOpenShell 0.9 like test_shapes_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_shapes_ifc import KINDS, mesh, model  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_cladding_ifc import SKIN, built  # noqa: E402

import elements  # noqa: E402
import gatecheck as gc  # noqa: E402
import ifcopenshell  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402

SECTIONAL = {"ifc_class": "IfcDoor", "kind": "sectional"}


def gate(version="IFC4", prefix="MILLI", start=(1000, 2000), end=(13000, 2000), **fill):
    """(ifc, the door) in a 12 m wall of 200 mm, its opening 3000 x 3500 at 4000 from the wall's start."""
    ifc, make = model(version, prefix)
    wall = make("wall", "W", container="$g", start_mm=list(start), end_mm=list(end), thickness_mm=200, height_mm=6000, align="left")
    door = make("opening", "Gate", host={"guid": wall.GlobalId}, offset_mm=4000, width_mm=3000, height_mm=3500, fill={**SECTIONAL, **fill})
    return ifc, door


@pytest.mark.parametrize("version,prefix", KINDS)
@pytest.mark.parametrize("fill,op", [({}, "USERDEFINED"), ({"kind": "roller", "opens_to": "right"}, "ROLLINGUP"), ({"kind": "sliding", "slides_to": "start"}, "SLIDING_TO_LEFT"),
                                     ({"kind": "sliding", "slides_to": "start", "opens_to": "right"}, "SLIDING_TO_RIGHT"), ({"kind": "sliding", "slides_to": "both"}, "DOUBLE_DOOR_SLIDING")])
def test_a_door_that_does_not_swing(version, prefix, fill, op):
    ifc, door = gate(version, prefix, **fill)
    assert ue.get_type(door).OperationType == op
    v = np.asarray(mesh(door)[0])
    assert v.min(0) == pytest.approx([5000, 2070, 0], abs=0.1) and v.max(0) == pytest.approx([8000, 2130, 3500], abs=0.1)  # only the leaf is a solid
    side = 1 if fill.get("opens_to") != "right" else -1
    frame = np.eye(4)  # the opening's: x along the wall, y into the room from the wall's face
    frame[:3, 3] = [5000, 2200 if side > 0 else 2000, 0]
    frame[1, 1] = side
    want = {"kind": "sectional", "width": 3000, "height": 3500, **{k: x for k, x in fill.items() if k != "opens_to"}}
    assert gc.differs(gc.room(ifc, door, frame), want) == []
    assert gc.differs(gc.room(ifc, door, frame), {**want, "headroom": 777})
    for link in ifc.by_type("IfcRelFillsElement") if version == "IFC2X3" else ():
        link.OwnerHistory = link.OwnerHistory or ifc.by_type("IfcOwnerHistory")[0]  # as the worker does before it saves
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


def test_the_makers_sizes_and_a_wall_at_a_slant():
    ifc, door = gate(end=(1000 + 7200, 2000 + 9600), lift_mm=600, headroom_mm=1100, side_room_mm=320, room_depth_mm=3600)
    along, left = np.array([0.6, 0.8, 0]), np.array([-0.8, 0.6, 0])
    frame = np.eye(4)
    frame[:3, 0], frame[:3, 1], frame[:3, 3] = along, left, np.array([1000, 2000, 0]) + along * 4000 + left * 200
    assert gc.differs(gc.room(ifc, door, frame), {"kind": "sectional", "width": 3000, "height": 3500, "lift": 600, "headroom": 1100, "side": 320, "depth": 3600}) == []


def test_two_of_a_kind_share_their_type():
    ifc, make = model()
    wall = make("wall", "W", container="$g", start_mm=[0, 0], end_mm=[20000, 0], thickness_mm=200, height_mm=6000, align="left")
    a, b = (make("opening", f"G{x}", host={"guid": wall.GlobalId}, offset_mm=x, width_mm=3000, height_mm=3500, fill=SECTIONAL) for x in (1000, 9000))
    assert ue.get_type(a) == ue.get_type(b) and ue.get_type(a).Name == "Sectional door"
    assert len([c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Clearance"]) == 1


def test_a_curved_wall_is_refused():
    ifc, make = model()
    wall = make("wall", "W", container="$g", start_mm=[0, 0], through_mm=[6000, 2500], end_mm=[12000, 0], thickness_mm=200, height_mm=6000)
    with pytest.raises(ValueError, match="straight wall"):
        make("opening", "Gate", host={"guid": wall.GlobalId}, offset_mm=4000, width_mm=3000, height_mm=3500, fill=SECTIONAL)


@pytest.mark.parametrize("wall,offset,origin,along,inside", [("first_line", 7000, [7000, -395, 0], [1, 0, 0], [0, 1, 0]), ("last_line", 7000, [7000, 24395, 0], [1, 0, 0], [0, -1, 0]),
                                                             ("start", 7000, [-350, 7000, 0], [0, 1, 0], [1, 0, 0]), ("end", 7000, [18350, 7000, 0], [0, 1, 0], [-1, 0, 0])])
def test_in_a_hall_the_tracks_are_inside_on_the_rails(wall, offset, origin, along, inside):
    hole = {"name": "Gate", "wall": wall, "offset_mm": offset, "width_mm": 4000, "height_mm": 4500, "fill": SECTIONAL}
    ifc, _, parts, _ = built(openings=[hole])
    door = ifc.by_type("IfcDoor")[0]
    frame = np.eye(4)
    frame[:3, 0], frame[:3, 1], frame[:3, 3] = along, inside, np.array(origin) + np.array(inside) * 200 + [1000, 2000, 0]
    assert gc.differs(gc.room(ifc, door, frame), {"kind": "sectional", "width": 4000, "height": 4500}) == []
    back = lambda v: (v - frame[:3, 3]) @ frame[:3, :3]  # noqa: E731
    boxes = gc.room(ifc, door, frame)
    hit = [p["name"] for p in [*parts["steel"], *parts["hall"], *parts["walls"].values()] if gc.blocked(boxes, back(p["verts"] + [1000, 2000, 0]), p["faces"])]
    assert hit == []


# ---- changed later, in a finished building

def changed(ifc, door, **more):
    import changeopening
    from common import Resolver
    return changeopening.change_opening(ifc, Resolver(ifc, {}, {"it": door}), {"op": "change_opening", "element": "$it", **more})


@pytest.mark.parametrize("version,prefix", KINDS)
@pytest.mark.parametrize("fill", [{}, {"lift_mm": 700, "side_room_mm": 300}, {"lift_mm": 3500}, {"kind": "roller"}, {"kind": "sliding", "slides_to": "end"}, {"kind": "sliding", "slides_to": "both"}])
@pytest.mark.parametrize("side", ["left", "right"])
def test_a_wider_and_higher_door_gets_the_room_it_needs_then(version, prefix, fill, side):
    ifc, door = gate(version, prefix, opens_to=side, **fill)
    lost = changed(ifc, door, width_mm=3600, height_mm=4000, keep="west")["lost"]
    way = 1 if side == "left" else -1
    frame = np.diag([1.0, way, 1, 1])
    frame[:3, 3] = [5000, 2200 if way > 0 else 2000, 0]
    v = np.asarray(mesh(door)[0])
    assert v.min(0) == pytest.approx([5000, 2070, 0], abs=0.1) and v.max(0) == pytest.approx([8600, 2130, 4000], abs=0.1) and lost == []
    asks = {"kind": "sectional", **{{"lift_mm": "lift", "side_room_mm": "side"}.get(k, k): x for k, x in fill.items()}, "width": 3600, "height": 4000}
    if fill.get("lift_mm") == 3500:
        asks["lift"] = 4000  # straight up before, straight up now
    assert gc.differs(gc.room(ifc, door, frame), asks) == []


def test_a_moved_door_takes_its_room_along():
    ifc, door = gate()
    changed(ifc, door, by_mm=[1500, 0])
    frame = np.eye(4)
    frame[:3, 3] = [6500, 2200, 0]
    assert gc.differs(gc.room(ifc, door, frame), {"kind": "sectional", "width": 3000, "height": 3500}) == []


def test_the_check_compares_with_the_door_as_it_was():
    was, before = gate(lift_mm=700)
    ifc = ifcopenshell.file.from_string(was.to_string())
    door = ifc.by_guid(before.GlobalId)
    changed(ifc, door, width_mm=3600, height_mm=4000)
    assert gc.changed(before, door) == []
    door.Representation.Representations = [r for r in door.Representation.Representations if r.RepresentationIdentifier == "Body"]
    assert gc.changed(before, door) == ["the room it needs is gone"]


def test_the_check_sees_a_room_that_did_not_follow():
    old = gc.wanted({"kind": "sectional", "width": 3000, "height": 3500})
    old = [(b[::2], b[1::2]) for b in old]
    good = [(b[::2], b[1::2]) for b in gc.wanted({"kind": "sectional", "width": 3600, "height": 4000})]
    assert gc.not_followed(old, good, "sectional", (3000, 3500), (3600, 4000)) == []
    assert gc.not_followed(old, old, "sectional", (3000, 3500), (3600, 4000)) and gc.not_followed(old, [], "sectional", (3000, 3500), (3600, 4000))


def test_a_copy_on_a_new_storey_has_its_room_too():
    import storeys
    from common import Resolver
    from test_moves_ifc import house
    ifc, make = house(storeys=2)
    make("wall", "inner", container="$u", start_mm=[4000, 200], end_mm=[4000, 5800], height_mm=2800, thickness_mm=100)
    make("opening", "gate", host="$inner", offset_mm=1500, width_mm=2000, height_mm=2100, fill={"ifc_class": "IfcDoor", "kind": "roller"})
    storeys.add_storey(ifc, Resolver(ifc, {}, {}), None, {"name": "Second"}, {})
    doors = {d.Name: d for d in ifc.by_type("IfcDoor") if gc.kind_said(d) == "roller"}
    assert len(doors) == 2
    rooms = [gc.room(ifc, d, np.eye(4)) for d in doors.values()]
    assert len(rooms[0]) == 3 and np.array(rooms[1]) - np.array(rooms[0]) == pytest.approx(np.tile([0, 0, 3000], (3, 2, 1)), abs=0.1)
