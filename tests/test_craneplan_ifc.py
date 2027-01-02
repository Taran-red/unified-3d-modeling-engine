"""An overhead crane above a plan's cut on the plans of real IFC models, read back with the verifier's code. Needs IfcOpenShell 0.9 like test_beamplan_ifc.py; skipped otherwise."""
import random

import numpy as np
import pytest

from test_pipeplan_ifc import plans  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_pipework_ifc import Plant, fine

import elements  # noqa: E402
import pipeplancheck as pk  # noqa: E402
from common import Resolver  # noqa: E402

KEPT = []  # an element is only good as long as its model is
STEP = {"name": "CR-1", "container": "$g", "start_mm": [0, 0], "end_mm": [12000, 0], "span_mm": 7000, "rail_top_mm": 2000, "runway": "HEA200", "supports_mm": [0, 6000, 12000], "hook_top_mm": 400}


def drawn(tmp_path, version="IFC4", prefix="MILLI", **changes):
    p = Plant(version, prefix)
    KEPT[:] = [p]
    el = elements.overhead_crane(p.ifc, Resolver(p.ifc, {}, p.aliases), p.body, {**STEP, **changes})
    return el, plans(p, tmp_path)[0]


def wrong(plan, el, shift=(0, 0), top=3000):
    root, cut, place = plan
    rings = [r + np.array(shift) for r in pk.beams(root, "overcrane", "crane").get(el.GlobalId, [])]
    return pk.outline_problems(rings, [fine(el)], cut, top, place, cap=None)


@pytest.mark.parametrize("version,prefix", [("IFC4", "MILLI"), ("IFC4", None), ("IFC2X3", "MILLI")])
def test_a_crane_above_the_cut_is_dashed(tmp_path, version, prefix):
    el, plan = drawn(tmp_path, version, prefix, capacity_t=5)
    assert wrong(plan, el) == []
    assert wrong(plan, el, shift=(0.6, 0)) and wrong(plan, el, shift=(0, 0.6))
    assert "isn't drawn" in pk.outline_problems(None, [fine(el)], plan[1], 3000, plan[2], cap=None)[0]


@pytest.mark.parametrize("seed", range(6))
def test_random_cranes_above_the_cut(tmp_path, seed):
    r = random.Random(940 + seed)
    turn, long = r.uniform(0, 6.28), r.randrange(8000, 20000, 10)
    el, plan = drawn(tmp_path, end_mm=[long * np.cos(turn), long * np.sin(turn)], supports_mm=[0, long // 2, long], span_mm=r.randrange(4000, 9000, 10), girders=r.choice([1, 2]),
                     rail_top_mm=r.randrange(1500, 2200, 10), hook_at_mm=r.randrange(-500, 500, 10))
    assert wrong(plan, el) == []
