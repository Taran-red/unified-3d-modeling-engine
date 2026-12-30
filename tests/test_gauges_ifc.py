"""Gauges on a real pipe run as IFC, measured with the checker's code. Needs IfcOpenShell 0.9 like test_shapes_ifc.py; skipped otherwise."""
import csv

import numpy as np
import pytest

from test_shapes_ifc import model  # noqa: I001  (skips without IfcOpenShell 0.9)

import ifcopenshell.geom  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import gaugecheck  # noqa: E402
import pipework  # noqa: E402
from common import Resolver  # noqa: E402

GAUGES = [{"name": "PT-102", "kind": "pressure_transmitter", "near_mm": [4000, 0, 1500], "facing": "+y"}, {"name": "PI-101", "kind": "pressure_gauge", "near_mm": [1000, 0, 1500], "facing": "+z"},
          {"name": "TI-103", "kind": "thermometer", "near_mm": [5000, 1500, 1500], "facing": "+x", "case_mm": 80}]


def made(version="IFC4", prefix="MILLI"):
    pipework.RUNS.clear()
    ifc, make = model(version, prefix)
    pad = make("slab", "Floor", container="$g", outline_mm=[[-1000, -1000], [8000, -1000], [8000, 5000], [-1000, 5000]], depth_mm=200, top_mm=0)
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    run = pipework.pipe(ifc, Resolver(ifc, {}, {"g": ue.get_container(pad)}), body, {"name": "P-1", "container": "$g", "size": "DN80", "gauges": GAUGES, "supports": {},
                        "from": {"at_mm": [0, 0, 1500], "facing": "-x"}, "via": [{"x_mm": 5000}], "to": {"at_mm": [5000, 3000, 1500], "facing": "+y"}})
    pipework.finish(ifc)
    return ifc, run


def mesh(el):
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    s.set("mesher-linear-deflection", 0.0002)
    g = ifcopenshell.geom.create_shape(s, el).geometry
    return np.array(g.verts).reshape(-1, 3) * 1000, np.array(g.faces).reshape(-1, 3)


@pytest.mark.parametrize("version, prefix", [("IFC4", "MILLI"), ("IFC4X3", None), ("IFC2X3", "MILLI")])
def test_gauges_stand_on_their_pipe(version, prefix):
    ifc, run = made(version, prefix)
    x, y, z = np.eye(3)
    for g, at, way, up in ((GAUGES[1], (1000, 0, 1500), x, z), (GAUGES[0], (4000, 0, 1500), x, y), (GAUGES[2], (5000, 1500, 1500), y, x)):
        el, = (e for e in ifc.by_type("IfcElement") if e.Name == g["name"])
        assert gaugecheck.measure(*mesh(el), g["kind"], 88.9, at, way, up, case=g.get("case_mm"))["problems"] == []
        assert ue.get_container(el).Name and ue.get_psets(el)["BlenderMCP_Instrument"]["Line"] == "P-1"
        if version != "IFC2X3":
            assert (el.is_a(), el.PredefinedType) == {"PT-102": ("IfcSensor", "PRESSURESENSOR"), "PI-101": ("IfcFlowInstrument", "PRESSUREGAUGE"), "TI-103": ("IfcFlowInstrument", "THERMOMETER")}[g["name"]]
        assert any(r.RelatingElement in pipework.members(run) for r in el.ConnectedFrom)
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert [s for s in log.statements if any(g["name"] in str(s) for g in GAUGES)] == []


def test_the_list_and_the_order_along_the_line(tmp_path):
    ifc, _ = made()
    pipework.write_lines(ifc, tmp_path, {})
    rows = list(csv.DictReader((tmp_path / "instruments.csv").open(encoding="utf-8", newline="")))
    assert [(r["Instrument"], r["Kind"], r["Line"], r["X_mm"], r["Y_mm"]) for r in rows][:2] == [("PI-101", "pressure gauge", "P-1", "1000", "0"), ("PT-102", "pressure transmitter", "P-1", "4000", "224")]
    run = next(iter(pipework.RUNS.values()))
    assert [p.get("name") for p in pipework.with_gauges(run) if p["kind"] == "gauge"] == ["PI-101", "PT-102", "TI-103"]


def test_a_pipe_without_gauges_writes_no_instrument_list(tmp_path):
    ifc, _ = made()
    for run in pipework.RUNS.values():
        run["gauges"] = []
    pipework.write_lines(ifc, tmp_path, {})
    assert not (tmp_path / "instruments.csv").exists()
