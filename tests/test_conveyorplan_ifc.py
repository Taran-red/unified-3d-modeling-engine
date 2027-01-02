"""Conveyors above a plan's cut on the plans of real IFC models, read back with the verifier's code. Needs IfcOpenShell 0.9 like test_beamplan_ifc.py; skipped otherwise."""
import random

import numpy as np
import pytest

from test_pipeplan_ifc import plans  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_pipework_ifc import Plant, fine

import conveyorcheck as ck  # noqa: E402
import elements  # noqa: E402
import pipeplancheck as pk  # noqa: E402
from common import Resolver  # noqa: E402

LOAD = {"length_mm": 400, "width_mm": 400, "height_mm": 400}


KEPT = []  # an element is only good as long as its model is


def drawn(tmp_path, *steps, version="IFC4", prefix="MILLI"):
    p = Plant(version, prefix)
    KEPT[:] = [p]
    res = Resolver(p.ifc, {}, p.aliases)
    made = [elements.conveyor(p.ifc, res, p.body, {"name": f"CV-{i}", "container": "$g", "width_mm": 500, "load": LOAD, "drive": "none", **s}) for i, s in enumerate(steps, 1)]
    return made, plans(p, tmp_path)[0]


def wrong(plan, el, shift=(0, 0), top=3000):
    root, cut, place = plan
    rings = [r + np.array(shift) for r in pk.beams(root, "overconveyor", "conveyor").get(el.GlobalId, [])]
    return pk.outline_problems(rings, ck.above(*fine(el), cut, top), cut, top, place, cap=None)


@pytest.mark.parametrize("version,prefix", [("IFC4", "MILLI"), ("IFC4", None), ("IFC2X3", "MILLI")])
def test_what_runs_above_the_cut_is_one_dashed_shape(tmp_path, version, prefix):
    (high, rising, low), plan = drawn(tmp_path, {"kind": "roller", "start_mm": [0, 0], "end_mm": [6000, 0], "top_mm": 2300}, {"kind": "belt", "start_mm": [0, 2000], "end_mm": [6000, 2000], "top_mm": 750, "end_top_mm": 2300},
                                      {"kind": "roller", "start_mm": [0, 4000], "end_mm": [6000, 4000], "top_mm": 750}, version=version, prefix=prefix)
    found = pk.beams(plan[0], "overconveyor", "conveyor")
    assert set(found) == {high.GlobalId, rising.GlobalId} and all(len(r) == 1 for r in found.values()), "the low one is drawn already"
    assert wrong(plan, high) == [] and wrong(plan, rising) == [] and wrong(plan, low) == []
    assert wrong(plan, high, shift=(0, 0.6)) and wrong(plan, rising, shift=(0.6, 0))


@pytest.mark.parametrize("seed", range(4))
def test_random_conveyors_above_the_cut(tmp_path, seed):
    r = random.Random(930 + seed)
    steps = []
    for i in range(3):
        turn, long, top = r.uniform(0, 6.28), r.randrange(2000, 9000, 10), r.randrange(500, 2400, 10)
        start = [r.randrange(0, 8000), i * 20000]
        steps.append({"kind": "belt", "surface": "rough", "start_mm": start, "end_mm": [start[0] + long * np.cos(turn), start[1] + long * np.sin(turn)], "top_mm": top, "end_top_mm": min(2800, top + long * r.uniform(0, 0.5))})
    made, plan = drawn(tmp_path, *steps)
    assert [wrong(plan, el) for el in made] == [[], [], []]


def test_one_that_is_missing_is_found(tmp_path):
    (el,), (root, cut, place) = drawn(tmp_path, {"kind": "roller", "start_mm": [0, 0], "end_mm": [6000, 0], "top_mm": 2300})
    assert "isn't drawn" in pk.outline_problems(None, ck.above(*fine(el), cut, 3000), cut, 3000, place, cap=None)[0]
