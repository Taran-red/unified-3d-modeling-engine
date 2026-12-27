"""The foundation plan in a whole drawing set of a real IFC model, read back with the verifier's code. Needs IfcOpenShell 0.9 (Bonsai's version) like
test_shapes_ifc.py; skipped otherwise."""
from xml.dom import minidom

import numpy as np
import pytest

from test_cladding_ifc import HALL, SKIN  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_footings_ifc import UNDER
from test_shapes_ifc import KINDS, model

import dimensions  # noqa: E402
import drawings  # noqa: E402
import footings  # noqa: E402
import foundationcheck as fc  # noqa: E402
import gridcheck as gc  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402


@pytest.fixture(autouse=True)
def fresh():
    footings.BUILT.clear()
    yield
    footings.BUILT.clear()


def hall(version="IFC4", prefix="MILLI", turn=0):
    ifc, make = model(version, prefix)
    steel = make("steel_hall", "Hall", container="$g", **{**HALL, "direction_deg": turn})
    skin = make("hall_cladding", "Skin", hall={"guid": steel.GlobalId}, **SKIN)
    make("hall_foundations", "Base", hall={"guid": steel.GlobalId}, cladding={"guid": skin.GlobalId}, **UNDER)
    make("footing", "Press base", container="$g", at_mm=[10000, 9000], size_mm=[3000, 2000], depth_mm=800, top_mm=-20, direction_deg=turn)
    return ifc


def checked(ifc, folder, info):
    view = next(v for v in info["views"] if v["kind"] == "foundation")
    root, m = minidom.parse(str(folder / view["file"])).documentElement, dimensions.Model(ifc)
    real = {e.GlobalId: {"kind": ue.get_predefined_type(e), "name": e.Name, "verts": np.array(m.mesh(e)[0]), "faces": np.array(m.mesh(e)[1])} for e in ifc.by_type("IfcFooting")}
    columns = {e.GlobalId: [np.array(m.mesh(e)[0])[:, :2]] for e in ifc.by_type("IfcColumn")}
    return view, fc.problems(root, fc.read_csv(folder / "footings.csv"), real, columns, gc.measure(ifc), info["scale"], view.get("no_mark", ()))


@pytest.mark.parametrize("version,prefix,turn", [(*KINDS[0], 0), (*KINDS[-1], 0), (*KINDS[0], 30)])
def test_a_halls_foundations_get_a_sheet_and_a_list(tmp_path, version, prefix, turn):
    ifc = hall(version, prefix, turn)
    info = drawings.make(ifc, tmp_path, {"views": ["plans"]}, "job", "m.ifc")
    view, wrong = checked(ifc, tmp_path, info)
    assert view["name"] == "Foundation plan" and view["elements"] == len(ifc.by_type("IfcFooting")) and wrong == []


def test_only_what_the_job_made_unless_it_asks_for_all(tmp_path):
    ifc = hall()
    footings.BUILT.clear()
    kinds = lambda spec: [v["kind"] for v in drawings.make(ifc, tmp_path, {"views": ["plans"], **spec}, "job", "m.ifc")["views"]]  # noqa: E731
    assert "foundation" not in kinds({}) and "foundation" in kinds({"foundations": True})


def test_it_can_be_left_out(tmp_path):
    assert "foundation" not in [v["kind"] for v in drawings.make(hall(), tmp_path, {"views": ["plans"], "foundations": False}, "job", "m.ifc")["views"]]
    assert not (tmp_path / "footings.csv").exists()
