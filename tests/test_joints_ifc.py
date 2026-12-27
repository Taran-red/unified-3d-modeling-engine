"""Saw cuts in the floor slabs of real IFC models, measured by the verifier's own code and seen on the plan. Needs IfcOpenShell 0.9 like
test_shapes_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_cladding_ifc import item  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_pits_ifc import plain
from test_shapes_ifc import KINDS, model

import ifcopenshell.validate  # noqa: E402
import jointcheck as jc  # noqa: E402
from test_pitplan_ifc import drawn  # noqa: E402

AREA = [[0, 0], [18000, 0], [18000, 12000], [0, 12000]]
WANT = {"x": [4500, 9000, 13500], "y": [4000, 8000], "depth": 50, "width": 5}


def floor(version="IFC4", prefix="MILLI", outline=AREA, top=0, **f):
    ifc, make = model(version, prefix)
    slab = make("slab", "Floor", container="$g", outline_mm=outline, depth_mm=200, top_mm=top)
    made = make("floor_joints", "Joints", floor={"guid": slab.GlobalId}, **(f or {"largest_bay_mm": 5000}))
    return ifc, make, slab, made


@pytest.mark.parametrize("version,prefix", KINDS)
def test_a_floor_gets_its_joints(version, prefix):
    ifc, _, slab, made = floor(version, prefix, top=-100)
    assert made.is_a("IfcOpeningElement") and made.ObjectType == "Floor joints"
    assert jc.problems(item(slab, plain), WANT) == []
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


def test_a_floor_with_a_corner_out_and_a_pit_in_it():
    ifc, make, slab, _ = floor(outline=[[0, 0], [18000, 0], [18000, 6000], [9500, 6000], [9500, 12000], [0, 12000]], x_mm=[6000, 12000], y_mm=[4000, 8000], depth_mm=60)
    make("pit", "Pit", floor={"guid": slab.GlobalId}, at_mm=[6500, 4500], size_mm=[2000, 1500], depth_mm=900)
    assert jc.problems(item(slab, plain), {"x": [6000, 12000], "y": [4000, 8000], "depth": 60, "width": 5}) == []


@pytest.mark.parametrize("change,said", [({"x": [4500, 9000, 13510]}, "13510"), ({"x": [4500, 9000]}, "13500"), ({"y": [4000, 6000, 8000]}, "6000"), ({"depth": 60}, "60 mm deep"), ({"depth": 45}, "45 mm deep"),
                                         ({"width": 8}, "8 mm wide")])
def test_the_check_sees_a_joint_that_is_wrong(change, said):
    ifc, _, slab, _ = floor()  # noqa: F841  (the slab is gone with its model)
    assert any(said in p for p in jc.problems(item(slab, plain), {**WANT, **change})), jc.problems(item(slab, plain), {**WANT, **change})


def test_the_floor_of_a_warehouse():
    ifc, make = model()
    slab = make("slab", "Floor", container="$g", outline_mm=[[0, 0], [60000, 0], [60000, 30000], [0, 30000]], depth_mm=200)
    make("floor_joints", "Joints", floor={"guid": slab.GlobalId}, largest_bay_mm=6000)
    assert jc.problems(item(slab, plain), {"x": [6000 * i for i in range(1, 10)], "y": [6000 * i for i in range(1, 5)], "depth": 50, "width": 5}) == []


def test_a_joint_beside_a_pit_or_under_a_bund_is_no_gap():
    import ifcopenshell.util.element as ue
    import pitcheck as pc
    ifc, make, slab, _ = floor(x_mm=[4500, 9000, 13500], y_mm=[3000, 9000])
    to = {"guid": slab.GlobalId}
    trench = make("pit", "Drain", floor=to, start_mm=[2000, 1500], end_mm=[16000, 1500], width_mm=400, depth_mm=600)
    bund = make("bund", "Bund", floor=to, at_mm=[4500, 6000], size_mm=[6000, 5600], height_mm=600)
    parts = lambda w: [item(p, plain) for p in ue.get_parts(w)]  # noqa: E731
    assert pc.pit(parts(trench), item(slab, plain), {"at": [9000, 1500], "direction": 0, "size": [14000, 400], "depth": 600, "wall": 200, "base": 200, "top": 0}) == []
    want = {"at": [4500, 6000], "direction": 0, "size": [6000, 5600], "height": 600, "wall": 200, "top": 0}
    assert pc.bund(parts(bund), item(slab, plain), [], want)[0] == []
    ifc2, make2 = model()  # but a floor that stops 4 mm short of a wall is
    short = make2("slab", "Floor", container="$g", outline_mm=[[0, 0], [18000, 0], [18000, 1096], [0, 1096]], depth_mm=200)
    assert any("gap" in p for p in pc.pit(parts(trench), item(short, plain), {"at": [9000, 1500], "direction": 0, "size": [14000, 400], "depth": 600, "wall": 200, "base": 200, "top": 0}))


def test_a_floor_without_any_joint_is_found():
    ifc, make = model()
    slab = make("slab", "Floor", container="$g", outline_mm=AREA, depth_mm=200)
    assert len(jc.problems(item(slab, plain), WANT)) >= 5


def test_the_plan_shows_them_and_says_what_they_are(tmp_path):
    ifc, _, _, _ = floor()
    root, _, place = drawn(ifc, tmp_path)
    assert "Thin lines on floors: saw cuts 5 wide, 50 deep." in jc.notes(root)
    assert jc.lines_missing(root, [(np.array([9000, 100, 0]), np.array([9000, 11900, 0])), (np.array([100, 4000, 0]), np.array([17900, 4000, 0]))], place) == []
    assert len(jc.lines_missing(root, [(np.array([10000, 100, 0]), np.array([10000, 11900, 0]))], place)) == 1
