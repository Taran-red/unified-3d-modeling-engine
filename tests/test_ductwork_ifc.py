"""Ducts and cable trays as real IFC models, measured in their meshes with the verifier's code. Needs IfcOpenShell 0.9 like test_pipework_ifc.py; skipped otherwise."""
import random

import numpy as np
import pytest

from test_pipework_ifc import Plant, fine  # noqa: I001  (skips without IfcOpenShell 0.9)

import ductcheck as dk  # noqa: E402
import ductwork  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.util.system as us  # noqa: E402
import ifcopenshell.validate  # noqa: E402
from common import Resolver  # noqa: E402

KEPT = []  # an element is only good as long as its model is
L_SHAPE = [[0, 0, 3000], [5000, 0, 3000], [5000, 4000, 3000]]


def made(op="duct", version="IFC4", prefix="MILLI", **f):
    p = Plant(version, prefix)
    KEPT[:] = [p]
    f = {"name": "D-1", "container": "$g", "path_mm": L_SHAPE, **({"width_mm": 400} if "diameter_mm" not in f else {}), **({"height_mm": 200} if op == "duct" and "diameter_mm" not in f else {}), **f}
    system = getattr(ductwork, op)(p.ifc, Resolver(p.ifc, {}, p.aliases), p.body, f)
    els = [e for r in system.IsGroupedBy for e in r.RelatedObjects]
    return p.ifc, system, els, [e for e in p.ifc.by_type("IfcDiscreteAccessory") if e.Name.startswith("D-1 hanger ")]


def wrong(parts, hangers=(), **want):
    want = {"kind": "duct", "points": L_SHAPE, "width": 400, "height": 200, "radius": 150, "sheet": 1.0, **want}
    return dk.measure([fine(e) for e in parts], [fine(e) for e in hangers], want)["problems"]


@pytest.mark.parametrize("version,prefix", [("IFC4", "MILLI"), ("IFC4", None), ("IFC2X3", "MILLI")])
def test_a_duct_is_a_system_of_hollow_pieces(version, prefix):
    ifc, system, parts, hangers = made(version=version, prefix=prefix, hang_from_mm=4000)
    assert [e.Name for e in parts] == ["D-1 duct 1", "D-1 bend 1", "D-1 duct 2"]
    old = version == "IFC2X3"
    assert [e.is_a() for e in parts] == (["IfcFlowSegment", "IfcFlowFitting", "IfcFlowSegment"] if old else ["IfcDuctSegment", "IfcDuctFitting", "IfcDuctSegment"])
    assert ue.get_type(parts[0]).is_a("IfcDuctSegmentType") and ue.get_type(parts[0]).Name == "Duct 400 x 200 x 1"
    assert wrong(parts, hangers, hang_from=4000, spacing=2500) == []
    assert system.Name == "D-1" and all(len(us.get_ports(e)) == 2 for e in parts)
    assert all(us.get_connected_to(a) or us.get_connected_from(a) for a in parts)
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert log.statements == []


def test_a_round_duct_may_turn_any_way():
    points = [[0, 0, 3500], [3000, 0, 3500], [3000, 0, 1500], [5000, 2000, 1500]]
    _, _, parts, _ = made(diameter_mm=315, path_mm=points)
    assert len(parts) == 5 and ue.get_type(parts[0]).Name == "Duct 315 dia x 1"
    assert wrong(parts, kind="round duct", width=315, height=315, points=points) == []


@pytest.mark.parametrize("version", ["IFC4", "IFC2X3"])
def test_a_cable_ladder_has_rails_and_rungs(version):
    points = [[0, 0, 3000], [5000, 0, 3000], [5000, 4000, 3000], [5000, 4000, 1000]]
    _, _, parts, hangers = made("cable_tray", version=version, path_mm=points, hang_from_mm=4000, support_mm=2000)
    want = {"kind": "tray", "points": points, "height": 100, "radius": 300, "sheet": 1.5, "rungs": 300, "hang_from": 4000, "spacing": 2000}
    assert wrong(parts, hangers, **want) == []
    assert parts[0].is_a("IfcFlowSegment" if version == "IFC2X3" else "IfcCableCarrierSegment") and ue.get_type(parts[0]).Name == "Cable ladder 400 x 100"
    assert "apart" in " ".join(wrong(parts, hangers, **{**want, "rungs": 200}))


def test_what_cannot_be_made_names_the_duct():
    with pytest.raises(ValueError, match="duct 'D-1': it turns back"):
        made(path_mm=[[0, 0, 3000], [3000, 0, 3000], [1000, 0, 3000]])


@pytest.mark.parametrize("seed", range(8))
def test_random_ducts_and_trays(seed):
    r = random.Random(7300 + seed)
    op, way = r.choice(["duct", "cable_tray"]), r.uniform(0, 2 * np.pi)
    w, h = r.choice([200, 400, 600]), r.choice([100, 150]) if op == "cable_tray" else r.choice([100, 200, 400])
    p = np.array([r.uniform(-5000, 5000), r.uniform(-5000, 5000), 6000.0])
    points = [p.copy()]
    for _ in range(r.randrange(1, 4)):
        p = p + np.array([np.cos(way), np.sin(way), 0]) * r.uniform(2500, 6000)
        points.append(p.copy())
        if r.random() < 0.4:
            p = p - [0, 0, r.uniform(1500, 1800)]
            points.append(p.copy())
        else:
            way += r.choice([-1, 1]) * r.uniform(0.3, np.pi / 2)
    points.append(p + np.array([np.cos(way), np.sin(way), 0]) * 3000)
    points = [[float(c) for c in q] for q in points]
    _, _, parts, hangers = made(op, path_mm=points, width_mm=w, height_mm=h, hang_from_mm=7000, support_mm=2200)
    tray = {"kind": "tray", "radius": 300, "sheet": 1.5, "rungs": 300} if op == "cable_tray" else {}
    want = {"points": points, "width": w, "height": h, "hang_from": 7000, "spacing": 2200, **tray}
    assert wrong(parts, hangers, **want) == []
    assert wrong(parts[:-1], hangers, **want) and wrong(parts, hangers, **{**want, "width": w + 10}) and wrong(parts, hangers, **{**want, "hang_from": 7010})


@pytest.mark.parametrize("version", ["IFC4", "IFC2X3"])
def test_a_duct_or_a_ladder_is_not_taken_for_a_pipe_line(tmp_path, version):
    import pcfcheck
    for op in ("duct", "cable_tray"):
        ifc, *_ = made(op, version=version)
        problems, _ = pcfcheck.check(ifc, tmp_path, fine)
        assert problems == []


@pytest.mark.parametrize("op", ["duct", "cable_tray"])
def test_its_quantities_hold_its_length_and_no_empty_set(op):
    import ifc5d.qto as qto
    from common import quantify, quantities_si
    ifc, _, els, _ = made(op)
    results = quantify(ifc, set(els), qto.rules["IFC4QtoBaseQuantities"])
    for e in els:
        if e.is_a("IfcCableCarrierSegment"):
            results.setdefault(e, {})["Qto_CableCarrierSegmentBaseQuantities"] = {"Length": ductwork.length(ifc, e)}
    qto.edit_qtos(ifc, results)
    assert all(q.Quantities for q in ifc.by_type("IfcElementQuantity"))
    straight = [e for e in els if e.is_a("IfcDuctSegment") or e.is_a("IfcCableCarrierSegment")]
    got = [next(iter(quantities_si(ifc, e).values()))["Length"][0] * 1000 for e in straight]
    want = {"points": L_SHAPE, "width": 400, "height": 200 if op == "duct" else 100, "radius": 150 if op == "duct" else 300}
    assert got == pytest.approx([dk.length(fine(e), want) for e in straight], abs=1)


@pytest.mark.parametrize("op, kind, height, radius", [("duct", "duct", 200, 150), ("cable_tray", "tray", 100, 300)])
def test_the_list_says_what_was_made_and_mistakes_in_it_are_found(tmp_path, op, kind, height, radius):
    import csv
    ductwork.LISTED.clear()
    ifc, _, els, hangers = made(op, hang_from_mm=4000)
    assert ductwork.write_list(tmp_path / "ducts.csv") == 3
    with open(tmp_path / "ducts.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    want = {"kind": kind, "points": L_SHAPE, "width": 400, "height": height, "radius": radius}
    runs = {"D-1": {"want": want, "pieces": [fine(e) for e in els], "hangers": len(hangers)}}
    assert dk.list_problems(rows, runs) == []
    assert [r["Item"] for r in rows] == ["Straight", "Bend 90 deg", "Hanger"] and rows[0]["Size"] == f"400 x {height}"
    for i, key, value, says in [(0, "Cut lengths (mm)", "4650; 3700", "cut"), (0, "Quantity", "9", "m of"), (0, "Size", "500 x 200", "500 x 200"), (1, "Quantity", "2", "Bend 90 deg"),
                                (1, "Item", "Bend 45 deg", "Bend"), (2, "Quantity", "1", "Hanger"), (2, "Run", "D-9", "D-9")]:
        bad = [dict(r) for r in rows]
        bad[i][key] = value
        assert says in " ".join(dk.list_problems(bad, runs)), (key, value)
    assert dk.list_problems(rows[1:], runs)
