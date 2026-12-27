"""Names of pits, trenches and bunds on the plans of real IFC models, with how deep or how high they are, read back with the verifier's code.
Needs IfcOpenShell 0.9 like test_shapes_ifc.py; skipped otherwise."""
import json
from xml.dom import minidom

import numpy as np
import pytest

from test_cladding_ifc import item  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_shapes_ifc import KINDS, model

import drawcheck as dc  # noqa: E402
import drawings  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.util.placement as up  # noqa: E402
import pitcheck as pc  # noqa: E402
import pipeplancheck as pk  # noqa: E402
from test_pits_ifc import plain  # noqa: E402


def hall(version="IFC4", prefix="MILLI", **bund):
    ifc, make = model(version, prefix)
    floor = {"guid": make("slab", "Floor", container="$g", outline_mm=[[0, 0], [18000, 0], [18000, 12000], [0, 12000]], depth_mm=200).GlobalId}
    make("wall", "South", container="$g", start_mm=[0, 0], end_mm=[18000, 0], height_mm=3000, thickness_mm=200)
    make("pit", "Pump pit", floor=floor, at_mm=[12000, 8000], size_mm=[3000, 2000], direction_deg=30, depth_mm=1500)
    make("pit", "Drain", floor=floor, start_mm=[1000, 11000], end_mm=[17000, 11000], width_mm=400, depth_mm=600)
    make("bund", "Tank bund", floor=floor, at_mm=[5000, 5000], size_mm=[7000, 4000], height_mm=600, **bund)
    return ifc


def drawn(ifc, folder, scale=100, **spec):
    info = drawings.make(ifc, folder, {"views": ["plans"], "scale": scale, **spec}, "t-r1", "t.ifc")
    view = next(v for v in info["views"] if v["kind"] == "plan")
    root = minidom.parse(str(folder / view["file"])).documentElement
    group = next(g for g in root.childNodes if g.nodeType == 1 and g.getAttribute("ifc:plane"))
    page = np.array(json.loads(group.getAttribute("ifc:matrix3")))

    def place(q):  # as the verifier's: a point in the room, not on the floor
        x, y, _ = q
        return np.array([page[0][2] + x / scale, page[1][2] - y / scale])
    return root, view, place


def real(ifc, place):
    wholes = [{"guid": e.GlobalId, "name": e.Name, "kind": e.ObjectType, "says": e.Description, "way": np.array(up.get_local_placement(e.ObjectPlacement))[:2, 0],
               "parts": [item(p, plain) for p in ue.get_parts(e) if e.ObjectType != "Platform" or p.ObjectType == "Deck"]} for e in ifc.by_type("IfcElementAssembly")]
    return pc.plan_names(wholes, place)


def problems(ifc, root, place):
    dims = dc.dims(root)
    return pk.label_problems(pk.labels(root, "pit"), real(ifc, place), None, None, None, [d["box"] for d in dims], [s for d in dims for s in zip(d["line"], d["line"][1:])], from_words=True)


@pytest.mark.parametrize("version,prefix", KINDS)
def test_every_pit_trench_and_bund_is_named_on_its_plan(tmp_path, version, prefix):
    ifc = hall(version, prefix, holds_m3=10)
    root, view, place = drawn(ifc, tmp_path)
    assert sorted(t["text"] for t in pk.labels(root, "pit")) == ["Drain, 600 deep", "Pump pit, 1500 deep", "Tank bund, 600 high, holds 10 m³"]
    assert problems(ifc, root, place) == [] and "no_pit" not in view


def test_a_bund_that_need_not_hold_anything_says_how_high_it_is(tmp_path):
    root, _, _ = drawn(hall(), tmp_path)
    assert "Tank bund, 600 high" in [t["text"] for t in pk.labels(root, "pit")]


def test_the_name_of_a_trench_runs_along_it(tmp_path):
    ifc, make = model()
    make("pit", "Drain", container="$g", start_mm=[1000, 1000], end_mm=[1000, 15000], width_mm=400, depth_mm=600)
    root, _, _ = drawn(ifc, tmp_path)
    assert abs(pk.labels(root, "pit")[0]["box"][3] @ [0, 1]) == pytest.approx(1)


@pytest.mark.parametrize("change,said", [((" 1500", " 1400"), "stands beside Pump pit, 1500"), (("Drain", "Pump pit"), "stands beside Drain"), (("holds 10", "holds 12"), "stands beside Tank bund")])
def test_the_check_names_a_wrong_label(tmp_path, change, said):
    ifc = hall(holds_m3=10)
    root, _, place = drawn(ifc, tmp_path)
    for t in root.getElementsByTagName("text"):
        if t.parentNode.getAttribute("class") == "blender-mcp-pit-label":
            t.firstChild.data = t.firstChild.data.replace(*change)
    assert any(said in p for p in problems(ifc, root, place)), problems(ifc, root, place)


def test_the_check_misses_a_label_that_is_gone(tmp_path):
    ifc = hall()
    root, _, place = drawn(ifc, tmp_path)
    one = next(g for g in root.getElementsByTagName("g") if g.getAttribute("class") == "blender-mcp-pit-label")
    one.parentNode.removeChild(one)
    assert any("no label at" in p for p in problems(ifc, root, place))


def test_small_scales_have_no_names(tmp_path):
    root, view, _ = drawn(hall(), tmp_path, scale=500)
    assert pk.labels(root, "pit") == []
