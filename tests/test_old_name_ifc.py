"""Models made while the project was called Blender MCP carry its data under that name: it is read like our own."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("ifcopenshell")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import ifcopenshell  # noqa: E402
import ifcopenshell.api.pset  # noqa: E402
import ifcopenshell.api.root  # noqa: E402

import common  # noqa: E402


@pytest.mark.parametrize("prefix", ["Unified3D_", "BlenderMCP_"])
def test_own_data_is_found_under_either_name(prefix):
    ifc = ifcopenshell.file(schema="IFC4")
    ifcopenshell.api.root.create_entity(ifc, "IfcProject", "P")
    el = ifcopenshell.api.root.create_entity(ifc, "IfcBuildingElementProxy", "Tank")
    assert common.our_data(el, "Source") == {}
    pset = ifcopenshell.api.pset.add_pset(ifc, el, prefix + "Source")
    ifcopenshell.api.pset.edit_pset(ifc, pset, properties={"File": "tank.step"})
    assert common.our_data(el, "Source")["File"] == "tank.step" and common.our_data(el, "Line") == {}


def test_nothing_reads_our_data_past_that_function():
    """Every reader goes through common.our_data, or a model made under the old name would lose its lines, gauges and exact parts."""
    here = Path(__file__).resolve().parents[1] / "blender"
    left = [f"{f.name}:{n}" for f in here.glob("*.py") for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
            if "Unified3D_" in line and "add_pset" not in line and '"""' not in line and f.name != "common.py"]
    assert left == []
