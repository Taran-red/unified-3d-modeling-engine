"""Isometrics of real pipe runs (blender/isometric.py) in millimetre and metre models and IFC2X3, checked against their solids with the
verifier's code (blender/isocheck.py). Needs IfcOpenShell 0.9 like test_elements_ifc.py; skipped otherwise."""
from xml.dom import minidom

import numpy as np
import pytest

from test_pipework_ifc import KINDS, Plant, fine, slab  # noqa: I001  (also puts blender/ on the path, and skips without IfcOpenShell 0.9)

import ifcopenshell.api as api  # noqa: E402
import ifcopenshell.util.placement as up  # noqa: E402
import ifcopenshell.util.system as us  # noqa: E402

import isocheck  # noqa: E402
import isometric  # noqa: E402
import pipework  # noqa: E402

FLANGED = {"flanged": (220, 180, 8, 18), "long": 20}


def plant(version="IFC4", prefix="MILLI"):
    """A tank and a pump joined by a line with everything in it, and a branch to an open end."""
    p = Plant(version, prefix)
    p.equipment("tank", [0, 0, 500], **FLANGED)
    p.equipment("pump", [5000, 2000, 700], 180, **FLANGED)
    p.pipe("p", size="DN150", material="S235", valves=[{"name": "V-1", "kind": "gate", "near_mm": [541, 0, 1450]}],
           **{"from": {"on": "$tank", "facing": "+x", "reducer": "concentric"}, "to": {"on": "$pump", "facing": "+x", "reducer": "concentric"}, "via": [{"z_mm": 2400}]})
    p.pipe("q", size="DN65", **{"from": {"on": "$p", "near_mm": [541, 1000, 2400], "facing": "-x"}, "to": {"at_mm": [-2500, 1700, 2400], "facing": "-x"},
                               "via": [{"y_mm": 1700, "diagonal": True}]})
    pipework.finish(p.ifc)
    return p


def lines_of(p):
    return {s.Name: s for s in p.ifc.by_type("IfcSystem")}


def measured(p, name, valves=()):
    """What the solids say; which way it flows is said by the ports, tested below."""
    system = lines_of(p)[name]
    flow = {q["guid"]: q["enters"] for line in isometric.collect(p.ifc, {system.GlobalId})[0] for q in line["pieces"]}
    els, seen = pipework.members(system), {}
    mesh = lambda e: seen.get(e.id()) or seen.setdefault(e.id(), fine(e))  # noqa: E731
    others = [e for e in p.ifc.by_type("IfcElement") if e.Representation and e not in els and not e.is_a("IfcFeatureElement") and not e.is_a("IfcDiscreteAccessory")]
    box = lambda e: (mesh(e)[0].min(0), mesh(e)[0].max(0))  # noqa: E731
    held = [e for e in p.ifc.by_type("IfcDiscreteAccessory") if (e.Name or "").startswith(f"{name} support ")]
    return {**isocheck.measure(els, held, dict(valves), mesh, lambda m: isocheck.whose(m, others, mesh, box)), "flow": flow}


def drawn(line):
    doc = minidom.getDOMImplementation().createDocument("http://www.w3.org/2000/svg", "svg", None)
    got = isometric.sheet(doc, line)
    for g in got["groups"]:
        doc.documentElement.appendChild(g)
    return minidom.parseString(doc.toxml()).documentElement, got["room"]


@pytest.mark.parametrize("version,prefix", KINDS)
def test_the_sheets_of_a_plant_say_what_its_solids_do(version, prefix):
    p = plant(version, prefix)
    lines, left = isometric.collect(p.ifc)
    assert left == {} and sorted(x["name"] for x in lines) == ["P", "Q"]
    p_line, q_line = sorted(lines, key=lambda x: x["name"])
    assert sorted(e["to"] for e in p_line["ends"]) == ["Q", "pump", "tank"] and sorted(e["to"] for e in q_line["ends"]) == ["P", "open end"]
    for line, valves in ((p_line, {"V-1": "gate"}), (q_line, {})):
        root, room = drawn(line)
        assert isocheck.problems(root, measured(p, line["name"], valves), *room) == [], line["name"]


def test_supports_are_listed_where_they_hold_the_pipe():
    p = Plant()
    slab(p)
    p.pipe("p", **{"from": {"at_mm": [0, 0, 1000], "facing": "-x"}, "to": {"at_mm": [9000, 0, 1000], "facing": "+x"}}, supports={"from": "floor"})
    pipework.finish(p.ifc)
    (line,), _ = isometric.collect(p.ifc)
    assert len(line["supports"]) >= 2 and {s["from"] for s in line["supports"]} == {"floor"}
    root, room = drawn(line)
    assert isocheck.problems(root, measured(p, "P"), *room) == []


def test_a_piece_moved_after_drawing_is_found():
    p = plant()
    line = next(x for x in isometric.collect(p.ifc)[0] if x["name"] == "P")
    root, room = drawn(line)
    valve = next(e for e in p.ifc.by_type("IfcValve") if e.Name == "V-1")
    at = up.get_local_placement(valve.ObjectPlacement)
    at[:3, 3] = (at[:3, 3] + [0, 0, 30]) / 1000
    api.geometry.edit_object_placement(p.ifc, product=valve, matrix=at, is_si=True)
    assert any("V-1" in s for s in isocheck.problems(root, measured(p, "P", {"V-1": "gate"}), *room))


def test_a_pump_that_is_an_assembly_is_named_at_its_end():
    p = Plant()
    p.equipment("casing", [0, 0, 500], **FLANGED)
    whole = api.root.create_entity(p.ifc, ifc_class="IfcElementAssembly", name="Pump A", predefined_type="NOTDEFINED")
    api.aggregate.assign_object(p.ifc, products=[p.aliases["casing"]], relating_object=whole)
    p.aliases["pump"] = whole
    p.pipe("p", **{"from": {"on": "$pump", "facing": "+x"}, "to": {"at_mm": [2000, 0, 500], "facing": "+x"}})
    pipework.finish(p.ifc)
    (line,), _ = isometric.collect(p.ifc)
    assert sorted(e["to"] for e in line["ends"]) == ["Pump A", "open end"]
    root, room = drawn(line)
    assert isocheck.problems(root, measured(p, "P"), *room) == []


def test_only_the_lines_asked_for():
    p = plant()
    q = lines_of(p)["Q"].GlobalId
    assert [x["name"] for x in isometric.collect(p.ifc, {q})[0]] == ["Q"]


@pytest.mark.parametrize("version,prefix", KINDS)
def test_the_ports_say_which_way_a_line_flows(version, prefix):
    """From its "from" to its "to": out of a tee into a branch that starts there, and into it from one that ends there."""
    p = Plant(version, prefix)
    p.pipe("p", **{"from": {"at_mm": [0, 0, 1000], "facing": "-x"}, "via": [{"x_mm": 4000}], "to": {"at_mm": [4000, 3000, 1000], "facing": "+y"}})
    p.pipe("out", size="DN50", **{"from": {"on": "$p", "near_mm": [1000, 0, 1000], "facing": "+z"}, "to": {"at_mm": [1000, 0, 2500], "facing": "+z"}})
    p.pipe("in", size="DN50", **{"from": {"at_mm": [2500, 0, 2500], "facing": "+z"}, "to": {"on": "$p", "near_mm": [2500, 0, 1000], "facing": "+z"}})
    pipework.finish(p.ifc)
    lines = {x["name"]: x for x in isometric.collect(p.ifc)[0]}
    for name, start in (("P", (0, 0, 1000)), ("OUT", None), ("IN", (2500, 0, 2500))):
        line = next(v for k, v in lines.items() if k.upper() == name)
        pieces = isometric.in_order(line)
        assert all(q["enters"] is not None for q in pieces), name
        if start:
            assert np.linalg.norm(pieces[0]["enters"] - start) < 0.01, name
        for one, two in zip(pieces, pieces[1:]):
            leaves = max(one["ends"][:2], key=lambda e: np.linalg.norm(e - one["enters"]))
            assert np.linalg.norm(two["enters"] - leaves) < 0.01, f"{two['name']} is entered where {one['name']} ends"
    tees = sorted((e for e in p.ifc.by_type("IfcFlowFitting") if len(us.get_ports(e)) == 3), key=lambda e: e.Name)
    ways = [next(q for q in us.get_ports(e) if q.Name.endswith("port 3")).FlowDirection for e in tees]
    assert ways == ["SOURCE", "SINK"]


def test_gauges_gaskets_and_welds_are_on_the_sheet():
    p = Plant()
    p.equipment("tank", [0, 0, 500], **FLANGED)
    p.pipe("p", gauges=[{"name": "PI-1", "kind": "pressure_gauge", "near_mm": [1500, 0, 500], "facing": "+z"}], **{"from": {"on": "$tank", "facing": "+x"}, "to": {"at_mm": [3000, 0, 500], "facing": "+x"}})
    pipework.finish(p.ifc)
    (line,), _ = isometric.collect(p.ifc)
    assert [g["name"] for g in line["gauges"]] == ["PI-1"] and np.linalg.norm(line["gauges"][0]["at"] - (1500, 0, 500)) < 0.01, "where it stands on the middle of the pipe"
    line["extra"] = pipework.joints(line["guid"])
    assert [q for _, q in line["extra"]] == ["1", "8"] and line["extra"][0][0].startswith("Gasket")
    root, room = drawn(line)
    real = {**measured(p, "P"), "gauges": [{"name": "PI-1", "at": (1500, 0, 500)}], "extra": line["extra"], "flow": {q["guid"]: q["enters"] for q in line["pieces"]}}
    assert isocheck.problems(root, real, *room) == []
    assert any("PI-2" in s for s in isocheck.problems(root, {**real, "gauges": [*real["gauges"], {"name": "PI-2", "at": (1800, 0, 500)}]}, *room))
    assert any("PI-1" in s for s in isocheck.problems(root, {**real, "gauges": [{"name": "PI-1", "at": (1600, 0, 500)}]}, *room))
    assert any("Bolt" in s for s in isocheck.problems(root, {**real, "extra": [real["extra"][0], (real["extra"][1][0], "4")]}, *room))
