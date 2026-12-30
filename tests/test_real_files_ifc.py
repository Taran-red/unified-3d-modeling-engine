"""What files from other programs do that ours don't: things found by running jobs on real buildings, rebuilt small. Needs IfcOpenShell 0.9
like the other *_ifc tests."""
import sys

import numpy as np
import pytest

from unified_3d_modeling_engine.state import ROOT

pytest.importorskip("ifcopenshell.draw")
sys.path[:0] = [str(ROOT / "blender"), str(ROOT / "tests")]
import ifcopenshell.api as api  # noqa: E402

import common  # noqa: E402
from test_drawings_ifc import build  # noqa: E402


def box(ifc, storey, cls, name, x, y, z, dx, dy, dz):
    el = api.root.create_entity(ifc, ifc_class=cls, name=name)
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    ring = ifc.createIfcPolyline([ifc.createIfcCartesianPoint(tuple(map(float, p))) for p in ((0, 0), (dx, 0), (dx, dy), (0, dy), (0, 0))])
    place = ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    solid = ifc.createIfcExtrudedAreaSolid(ifc.createIfcArbitraryClosedProfileDef("AREA", None, ring), place, ifc.createIfcDirection((0.0, 0.0, 1.0)), float(dz))
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(body, "Body", "SweptSolid", [solid]))
    m = np.eye(4)
    m[:3, 3] = x, y, z
    api.geometry.edit_object_placement(ifc, product=el, matrix=m, is_si=False)
    api.spatial.assign_container(ifc, products=[el], relating_structure=storey)
    return el


def hang_on(ifc, part, whole):
    """Give part a place that is measured from the whole's, as Revit writes openings."""
    part.ObjectPlacement = ifc.createIfcLocalPlacement(whole.ObjectPlacement, ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint((100.0, 0.0, 500.0))))


def test_nothing_is_left_of_places_that_hang_on_each_other():
    ifc, storey, _ = build()
    wall, panel, knob = (box(ifc, storey, c, c, 1000, 1000, 0, 1000, 100, 2000) for c in ("IfcWall", "IfcPlate", "IfcMember"))
    hang_on(ifc, panel, wall)
    hang_on(ifc, knob, panel)
    before = {p.id() for p in ifc.by_type("IfcLocalPlacement")}
    gone = {e.ObjectPlacement.id() for e in (wall, panel, knob)}
    common.remove_products(ifc, [wall, panel, knob])  # the wall first: its place is still in use then
    assert {p.id() for p in ifc.by_type("IfcLocalPlacement")} == before - gone


def test_a_place_that_something_still_hangs_on_stays():
    ifc, storey, _ = build()
    wall, panel = (box(ifc, storey, c, c, 1000, 1000, 0, 1000, 100, 2000) for c in ("IfcWall", "IfcPlate"))
    hang_on(ifc, panel, wall)
    common.remove_products(ifc, [wall])
    assert panel.ObjectPlacement.PlacementRelTo is not None


def test_a_wall_that_ends_level_with_the_floor_it_runs_through():
    ifc, storey, _ = build()
    wall = box(ifc, storey, "IfcWall", "through", 1000, 1000, 0, 3000, 200, 4000)
    under = box(ifc, storey, "IfcWall", "under", 1000, 2500, 0, 3000, 200, 3850)
    floor = box(ifc, storey, "IfcSlab", "floor", 0, 0, 3850, 6000, 4000, 150)
    pair = lambda a, b: tuple(sorted((a.GlobalId, b.GlobalId)))  # noqa: E731
    old = {e.GlobalId: {"kind": "part", "host": None} for e in (wall, under, floor)}
    found = common.meetings(ifc, set(old), old)
    assert pair(wall, floor) in found["cross"], "it runs through the floor"
    assert pair(under, floor) not in found["cross"] | found["into"] and pair(under, floor) in found["near"], "it only touches it"


def twin_doors():
    """A curtain wall's door that was exported twice: once in the curtain wall, once by itself."""
    ifc, storey, _ = build()
    for old in ifc.by_type("IfcDoor") + ifc.by_type("IfcWindow"):
        api.root.remove_product(ifc, product=old)
    glass = box(ifc, storey, "IfcCurtainWall", "glass", 0, 6000, 0, 4000, 50, 3000)
    loose, held, other = (box(ifc, storey, "IfcDoor", n, x, 6000, 0, 1000, 50, 2100) for n, x in (("Glass door:1", 500), ("Glass door:1", 500), ("Glass door:2", 2500)))
    api.aggregate.assign_object(ifc, relating_object=glass, products=[held])
    return ifc, loose, held, other


def test_a_door_that_is_in_the_file_twice_is_listed_once():
    import dimensions
    import schedule
    ifc, loose, held, other = twin_doors()
    listed = schedule.collect(ifc, dimensions.Model(ifc))
    assert {i["guid"] for i in listed} == {held.GlobalId, other.GlobalId}, "the one that belongs to the curtain wall stays"


def test_the_check_knows_twins_from_doors_side_by_side():
    import schedulecheck as sc
    door = np.array([[x, y, z] for x in (0.0, 900.0) for y in (0.0, 50.0) for z in (0.0, 2100.0)])
    found = {"a": ("door", "D:1", door), "b": ("door", "D:1", door + 0.2), "c": ("door", "D:1", door + [900, 0, 0]), "d": ("door", "D:2", door), "e": ("window", "D:1", door)}
    assert sc.twins(found, listed=["b", "c", "d", "e"]) == {"a": "b"}
    assert sc.twins(found, listed=["a", "b", "c", "d", "e"]) == {"b": "a"}, "listed twice: one of them is still too many"


def test_an_opening_that_is_no_box_is_dimensioned_where_the_plan_cuts_it():
    """The outline of a curtain wall that leans out at the top, cut from a wall."""
    import dimensions
    ifc, storey, _ = build()
    wall = box(ifc, storey, "IfcWall", "w", 0, 9000, 0, 6000, 300, 3000)
    hole = api.root.create_entity(ifc, ifc_class="IfcOpeningElement", name="leaning")
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    ring = ifc.createIfcPolyline([ifc.createIfcCartesianPoint(p) for p in ((1000.0, 0.0), (3000.0, 0.0), (4500.0, 3000.0), (1000.0, 3000.0), (1000.0, 0.0))])
    place = ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint((0.0, 9400.0, 0.0)), ifc.createIfcDirection((0.0, -1.0, 0.0)), ifc.createIfcDirection((1.0, 0.0, 0.0)))
    solid = ifc.createIfcExtrudedAreaSolid(ifc.createIfcArbitraryClosedProfileDef("AREA", None, ring), place, ifc.createIfcDirection((0.0, 0.0, 1.0)), 500.0)
    api.geometry.assign_representation(ifc, product=hole, representation=ifc.createIfcShapeRepresentation(body, "Body", "SweptSolid", [solid]))
    api.feature.add_feature(ifc, feature=hole, element=wall)
    plane = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 1.2], [0, 0, 0, 1]]
    opening, = dimensions._openings(dimensions.Model(ifc), [wall], plane, 0.0)
    assert opening["box"] == pytest.approx((1000, 8900, 3600, 9400), abs=0.1), "3000 + half of 1200"
