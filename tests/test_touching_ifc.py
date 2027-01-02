"""common.touching on IFC models: what stands in the middle of a floor touches it. Needs IfcOpenShell 0.9 like test_elements_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_pipework_ifc import Plant  # noqa: I001  (also puts blender/ on the path, and skips without IfcOpenShell 0.9)

import common  # noqa: E402
import elements  # noqa: E402
import ifcopenshell.geom  # noqa: E402

FLOOR = [[0, 0], [8000, 0], [8000, 8000], [0, 8000]]


def found(gap, x=5000.0, y=2000.0, size=300.0, turn=0.0, within=5.0):
    p = Plant("IFC4")
    res = common.Resolver(p.ifc, {}, p.aliases)
    ring = [[x + size * np.cos(turn + k * np.pi / 2), y + size * np.sin(turn + k * np.pi / 2)] for k in range(4)]
    for name, outline, top in (("Floor", FLOOR, 0), ("Box", [[float(a), float(b)] for a, b in ring], 300 + gap)):
        elements.slab(p.ifc, res, p.body, {"name": name, "container": "$g", "outline_mm": outline, "depth_mm": 300, "top_mm": top})
    floor, box = p.ifc.by_type("IfcSlab")
    tree = ifcopenshell.geom.tree(backend="opencascade.trianglebvh")
    tree.add_iterator(ifcopenshell.geom.iterator(common.solids_only(ifcopenshell.geom.settings(), p.ifc), p.ifc, 2))
    return any({h.a.id(), h.b.id()} == {floor.id(), box.id()} for h in common.touching(tree, [box], [floor], within))


@pytest.mark.parametrize("gap, touches", [(0, True), (0.0004, True), (3, True), (-0.0004, True), (-3, True), (8, False), (400, False)])
def test_a_box_over_a_floor(gap, touches):
    assert found(gap) is touches


@pytest.mark.parametrize("seed", range(12))
def test_random_boxes_over_a_floor(seed):
    rng = np.random.default_rng(seed + 700)
    gap = float(rng.choice([0, 0, 0, rng.uniform(0, 4), rng.uniform(7, 300)]))
    size = float(rng.uniform(20, 900))
    x, y = rng.uniform(1000, 7000, 2)
    assert found(gap, float(x), float(y), size, float(rng.uniform(0, 1.5))) is (gap <= 4)
