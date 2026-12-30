"""Blender has to show every wall of a file, whichever way the file keeps its axis and its solid (blender/common.py, load_model)."""
import json
import subprocess

import pytest

from unified_3d_modeling_engine import host
from unified_3d_modeling_engine.state import ROOT

ifcopenshell = pytest.importorskip("ifcopenshell")
WALLS = 40
SCRIPT = """
import json, sys
sys.path.insert(0, sys.argv[-2])
import common
said = []
for path in json.loads(sys.argv[-1]):
    faces = [len(o.data.polygons) for o in common.load_model(path).values() if o.type == "MESH"]
    said.append([len(faces), sum(not f for f in faces)])
print("SAID " + json.dumps(said))
"""


def walls(path, solid_first):
    """Walls with their axis and their solid in one context, as older exporters write them."""
    f = ifcopenshell.file(schema="IFC2X3")
    new = f.create_entity
    guid = ifcopenshell.guid.new
    point = lambda *at: new("IfcCartesianPoint", [float(v) for v in at])  # noqa: E731
    frame = lambda *at: new("IfcAxis2Placement3D", point(*at))  # noqa: E731
    who = new("IfcOwnerHistory", new("IfcPersonAndOrganization", new("IfcPerson", FamilyName="Test"), new("IfcOrganization", Name="Test")),
              new("IfcApplication", new("IfcOrganization", Name="Test"), "1", "Test", "Test"), None, "ADDED", None, None, None, 0)
    context = new("IfcGeometricRepresentationContext", None, "Model", 3, 1e-5, frame(0, 0, 0))
    units = new("IfcUnitAssignment", [new("IfcSIUnit", None, "LENGTHUNIT", None, "METRE")])
    project = new("IfcProject", guid(), who, "Walls", RepresentationContexts=[context], UnitsInContext=units)
    storey = new("IfcBuildingStorey", guid(), who, "Ground", ObjectPlacement=new("IfcLocalPlacement", None, frame(0, 0, 0)), CompositionType="ELEMENT")
    building = new("IfcBuilding", guid(), who, "House", CompositionType="ELEMENT")
    new("IfcRelAggregates", guid(), who, None, None, project, [building])
    new("IfcRelAggregates", guid(), who, None, None, building, [storey])
    made = []
    for n in range(WALLS):
        long = 2 + n / 10
        line = new("IfcPolyline", [point(0, 0), point(long, 0)])
        flat = new("IfcAxis2Placement2D", point(long / 2, 0))
        solid = new("IfcExtrudedAreaSolid", new("IfcRectangleProfileDef", "AREA", None, flat, long, 0.2), frame(0, 0, 0), new("IfcDirection", [0.0, 0.0, 1.0]), 3.0)
        shapes = [new("IfcShapeRepresentation", context, "Axis", "Curve2D", [line]), new("IfcShapeRepresentation", context, "Body", "SweptSolid", [solid])]
        shape = new("IfcProductDefinitionShape", None, None, shapes[::-1] if solid_first else shapes)
        made.append(new("IfcWallStandardCase", guid(), who, f"Wall {n}", ObjectPlacement=new("IfcLocalPlacement", None, frame(0, n, 0)), Representation=shape))
    new("IfcRelContainedInSpatialStructure", guid(), who, None, None, made, storey)
    f.write(str(path))
    return str(path)


def test_a_wall_keeps_its_solid_whichever_comes_last(tmp_path):
    if not host.blender_exe().exists():
        pytest.skip("Blender isn't here")
    script = tmp_path / "load.py"
    script.write_text(SCRIPT, encoding="utf-8")
    files = [walls(tmp_path / "axis.ifc", False), walls(tmp_path / "solid.ifc", True)]
    run = subprocess.run(host.blender_command(script, ROOT / "blender", json.dumps(files * 3)),
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, stdin=subprocess.DEVNULL)
    said = next((json.loads(line[5:]) for line in run.stdout.splitlines() if line.startswith("SAID ")), run.stdout[-2000:] + run.stderr[-2000:])
    assert said == [[WALLS, 0]] * 6  # [walls, walls without a face] for each load
