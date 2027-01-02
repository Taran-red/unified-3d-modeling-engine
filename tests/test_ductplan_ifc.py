"""Ducts and cable trays on the plans of real IFC models, read back with the verifier's code. Needs IfcOpenShell 0.9 like test_ductwork_ifc.py; skipped otherwise."""
import random

import numpy as np
import pytest

from test_pipeplan_ifc import plans  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_pipework_ifc import Plant, fine

import ductcheck as dk  # noqa: E402
import ductwork  # noqa: E402
import pipeplancheck as pk  # noqa: E402
from common import Resolver  # noqa: E402

KEPT = []  # an element is only good as long as its model is
L_SHAPE = [[0, 0, 2400], [6000, 0, 2400], [6000, 5000, 2400]]


def drawn(tmp_path, *steps, version="IFC4", prefix="MILLI", **spec):
    """The first plan as (root, cut, place), and what the check should find there."""
    p = Plant(version, prefix)
    KEPT[:] = [p]
    runs = {}
    for i, f in enumerate(steps, 1):
        f = {"name": f"D-{i}", "container": "$g", **f}
        tray = "sheet_mm" not in f and f.pop("tray", False)
        system = (ductwork.cable_tray if tray else ductwork.duct)(p.ifc, Resolver(p.ifc, {}, p.aliases), p.body, f)
        els = [e for r in system.IsGroupedBy for e in r.RelatedObjects]
        w = f.get("diameter_mm", f.get("width_mm"))
        runs[system.GlobalId] = {"name": f["name"], "meshes": [fine(e) for e in els],
                                 "want": {"kind": "tray" if tray else "round duct" if "diameter_mm" in f else "duct", "points": f["path_mm"], "width": w,
                                          "height": f.get("diameter_mm", f.get("height_mm", 100)), "radius": f.get("radius_mm", 300 if tray else 150)}}
    return plans(p, tmp_path, **spec)[0], runs


def wrong(plan, runs, floor=0, top=3000):
    root, cut, place = plan
    return dk.on_plan(root, runs, cut, floor, top, place, [])


@pytest.mark.parametrize("version,prefix", [("IFC4", "MILLI"), ("IFC4", None), ("IFC2X3", "MILLI")])
def test_ducts_above_the_cut_are_dashed_named_and_have_their_height(tmp_path, version, prefix):
    plan, runs = drawn(tmp_path, {"path_mm": L_SHAPE, "width_mm": 400, "height_mm": 200}, {"path_mm": [[0, 2500, 2600], [4000, 2500, 2600]], "diameter_mm": 315},
                       {"path_mm": [[0, 4000, 2300], [4500, 4000, 2300], [4500, 7000, 2300]], "width_mm": 300, "tray": True}, version=version, prefix=prefix)
    assert sorted(t["text"] for t in pk.labels(plan[0], "duct")) == ["D-1 400 x 200", "D-2 315 dia", "D-3 300 x 100"]
    assert sorted(t["text"] for t in pk.labels(plan[0], "underside")) == ["BOD 2300", "BOD 2443", "BOT 2250"]
    assert len(pk.beams(plan[0], "overduct", "line")) == 2 and len(pk.beams(plan[0], "overtray", "line")) == 1
    assert all(len(r) == 1 for k in ("overduct", "overtray") for r in pk.beams(plan[0], k, "line").values()), "one outline, not one for each gap between rungs"
    assert wrong(plan, runs) == []


def test_what_the_plan_says_wrongly_is_found(tmp_path):
    (root, cut, place), runs = drawn(tmp_path, {"path_mm": L_SHAPE, "width_mm": 400, "height_mm": 200})
    (guid, run), = runs.items()
    other = lambda **w: {guid: {**run, "want": {**run["want"], **w}}}  # noqa: E731
    assert "400 x 200" in " ".join(wrong((root, cut, place), other(width=500)))
    assert "2300" in " ".join(wrong((root, cut, place), other(points=[[x, y, 2500] for x, y, _ in L_SHAPE])))
    assert any("outline" in p for p in wrong((root, cut, lambda q: place(q) + [0.8, 0]), runs))
    group = next(g for g in root.getElementsByTagName("g") if g.getAttribute("class") == "u3d-overducts")
    group.parentNode.removeChild(group)
    assert any("isn't drawn above the cut" in p for p in wrong((root, cut, place), runs))
    labels = next(g for g in root.getElementsByTagName("g") if g.getAttribute("class") == "u3d-duct-labels")
    labels.parentNode.removeChild(labels)
    assert any("no label at D-1 400 x 200" in p for p in wrong((root, cut, place), runs))


def test_a_ladder_drawn_too_wide_or_short_is_found(tmp_path):
    points = [[0, 0, 2400], [5000, 0, 2400], [5000, 4000, 2400]]
    (root, cut, place), runs = drawn(tmp_path, {"path_mm": points, "width_mm": 300, "tray": True})
    (guid, run), = runs.items()
    assert wrong((root, cut, place), runs) == []
    for w in ({"width": 340}, {"points": [[0, 0, 2400], [5000, 0, 2400], [5000, 4600, 2400]]}, {"radius": 500}):
        assert any("outline" in p for p in wrong((root, cut, place), {guid: {**run, "want": {**run["want"], **w}}})), w


def test_one_below_the_cut_is_named_and_not_dashed(tmp_path):
    plan, runs = drawn(tmp_path, {"path_mm": [[0, 0, 500], [6000, 0, 500]], "width_mm": 400, "height_mm": 200})
    assert pk.beams(plan[0], "overduct", "line") == {} and [t["text"] for t in pk.labels(plan[0], "duct")] == ["D-1 400 x 200"]
    assert wrong(plan, runs) == []


@pytest.mark.parametrize("seed", range(14))
def test_random_ducts_and_trays_on_a_plan(tmp_path, seed):
    r = random.Random(8800 + seed)
    steps = []
    for i in range(3):
        a, z, y = r.uniform(-0.6, 0.6), r.randrange(300, 2700, 10), i * 9000
        tray = r.random() < 0.4
        way, far = np.array([np.cos(a), np.sin(a)]), r.randrange(4000, 9000, 10)
        p = [np.array([r.randrange(0, 2000), y]), None]
        p[1] = p[0] + way * far
        points = [[*map(float, q), z] for q in p]
        if r.random() < 0.6:
            points.append([*(p[1] + np.array([-way[1], way[0]]) * r.randrange(1500, 4000)).tolist(), z])
        if r.random() < 0.4:
            points.append([*points[-1][:2], r.choice([200, 2800]) if abs(z - 1500) < 500 else 1500])
        steps.append({"path_mm": points, **({"tray": True, "width_mm": r.choice([200, 300, 600])} if tray else {"diameter_mm": r.choice([160, 250, 400])} if r.random() < 0.4 else
                                            {"width_mm": r.choice([200, 400, 800]), "height_mm": r.choice([100, 200, 300])})})
    plan, runs = drawn(tmp_path, *steps)
    assert wrong(plan, runs) == []


def test_runs_that_an_earlier_job_made_are_checked_too(tmp_path):
    plan, runs = drawn(tmp_path, {"path_mm": L_SHAPE, "width_mm": 400, "height_mm": 200}, {"path_mm": [[0, 4000, 2300], [4500, 4000, 2300], [4500, 7000, 2300]], "width_mm": 300, "tray": True})
    old = {g: {**r, "want": None, "tray": r["want"]["kind"] == "tray"} for g, r in runs.items()}
    assert wrong(plan, old) == []
    root, cut, place = plan
    assert any("outline" in p for p in wrong((root, cut, lambda q: place(q) + [0.8, 0]), old))
