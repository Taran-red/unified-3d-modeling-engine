"""Pits, trenches and bunds as real IFC, measured with the verifier's code, and what that code says of ones with faults. Needs IfcOpenShell 0.9 (Bonsai's
version) like test_shapes_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_cladding_ifc import item  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_shapes_ifc import KINDS, model

import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import pitcheck as pc  # noqa: E402

PIT = {"at_mm": [5000, 4000], "size_mm": [3000, 2000], "depth_mm": 1200, "wall_mm": 200, "base_mm": 250}
WANT = {"at": [5000, 4000], "direction": 0, "size": [3000, 2000], "depth": 1200, "wall": 200, "base": 250, "top": 0}
SQUARE = [[0, 0], [12000, 0], [12000, 9000], [0, 9000]]
plain = lambda v: v  # noqa: E731


def made(op="pit", version="IFC4", prefix="MILLI", top=0, **f):
    ifc, make = model(version, prefix)
    floor = make("slab", "Floor", container="$g", outline_mm=SQUARE, depth_mm=200, top_mm=top)
    whole = make(op, "P", floor={"guid": floor.GlobalId}, **f)
    return ifc, whole, floor


@pytest.mark.parametrize("version,prefix", KINDS)
@pytest.mark.parametrize("turn,top", [(0, 0), (30, -100)])
def test_a_pit_in_a_floor(version, prefix, turn, top):
    ifc, whole, floor = made(version=version, prefix=prefix, top=top, **PIT, direction_deg=turn, material="C30/37")
    parts = ue.get_parts(whole)
    assert sorted(p.is_a() for p in parts) == ["IfcSlab"] + ["IfcWall"] * 4 and {m.Name for p in parts for m in ue.get_materials(p)} == {"C30/37"}
    assert pc.pit([item(p, plain) for p in parts], item(floor, plain), {**WANT, "direction": turn, "top": top}) == []
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


def test_a_trench_runs_from_its_start_to_its_end():
    ifc, whole, floor = made(start_mm=[2000, 2000], end_mm=[8000, 5000], width_mm=500, depth_mm=600, wall_mm=150, base_mm=150)
    want = {"at": [5000, 3500], "direction": np.degrees(np.arctan2(3, 6)), "size": [np.hypot(6000, 3000), 500], "depth": 600, "wall": 150, "base": 150, "top": 0}
    assert pc.pit([item(p, plain) for p in ue.get_parts(whole)], item(floor, plain), want) == []


@pytest.mark.parametrize("change", [{"at": [5004, 4000]}, {"direction": 2}, {"size": [3010, 2000]}, {"size": [3000, 1990]}, {"depth": 1190}, {"wall": 210}, {"base": 240}, {"top": 10}])
def test_the_check_sees_any_other_size(change):
    ifc, whole, floor = made(**PIT)
    assert pc.pit([item(p, plain) for p in ue.get_parts(whole)], item(floor, plain), {**WANT, **change}) != []


def test_the_check_sees_a_missing_wall_a_missing_base_and_a_floor_left_whole():
    ifc, whole, floor = made(**PIT)
    parts, slab = [item(p, plain) for p in ue.get_parts(whole)], item(floor, plain)
    assert all(pc.pit([q for q in parts if q is not p], slab, WANT) for p in parts)
    ifc2, make = model()
    whole_floor = item(make("slab", "Floor", container="$g", outline_mm=SQUARE, depth_mm=200), plain)
    assert "0 mm deep" in " ".join(pc.pit(parts, whole_floor, WANT))


def test_a_pit_in_the_yard_needs_no_floor():
    ifc, make = model()
    whole = make("pit", "Sump", container="$g", top_mm=-300, **PIT)
    assert pc.pit([item(p, plain) for p in ue.get_parts(whole)], None, {**WANT, "top": -300}) == []


@pytest.mark.parametrize("f,said", [({**PIT, "depth_mm": 200}, "no deeper than the floor"), ({**PIT, "at_mm": [1000, 4000]}, "outside"), ({**PIT, "wall_mm": 0}, "more than 0")])
def test_what_cant_be_built_is_refused(f, said):
    with pytest.raises(ValueError, match=said):
        made(**f)


BUND = {"at_mm": [6000, 4500], "size_mm": [6000, 4000], "height_mm": 900, "wall_mm": 200}
HOLDS = {"at": [6000, 4500], "direction": 0, "size": [6000, 4000], "height": 900, "wall": 200, "top": 0}


def test_a_bund_holds_its_inside_less_what_stands_in_it():
    ifc, whole, floor = made("bund", **BUND)
    walls, slab = [item(p, plain) for p in ue.get_parts(whole)], item(floor, plain)
    assert pc.bund(walls, slab, [], HOLDS) == ([], {"holds_m3": 21.6, "stands_in_it": []})
    ring = np.array([[0, 0], [1000, 0], [1000, 2000], [0, 2000]], float) + [5000, 4000]
    verts = np.array([[*p, z] for z in (0, 3000) for p in ring])
    tank = {"name": "Tank", "verts": verts, "faces": np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])}
    outside = {**tank, "verts": verts + [9000, 0, 0]}
    problems, m = pc.bund(walls, slab, [tank, outside], {**HOLDS, "holds": 19.9})
    assert m == {"holds_m3": pytest.approx(21.6 - 1 * 2 * 0.9), "stands_in_it": ["Tank"]} and "has to hold 19.9" in problems[0]


@pytest.mark.parametrize("change", [{"at": [6005, 4500]}, {"size": [6000, 4010]}, {"height": 890}, {"wall": 190}, {"top": 20}])
def test_the_bund_check_sees_any_other_size(change):
    ifc, whole, floor = made("bund", **BUND)
    assert pc.bund([item(p, plain) for p in ue.get_parts(whole)], item(floor, plain), [], {**HOLDS, **change})[0] != []
