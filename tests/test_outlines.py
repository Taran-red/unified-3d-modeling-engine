"""What a solid covers on paper, from its triangles: the outline that names keep clear of (equipnames.outline)."""
import sys
from pathlib import Path

import numpy as np
import pytest
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import equipnames  # noqa: E402


def torus(n, m, turn, wide=18.0, thick=8.0):
    a, b = np.meshgrid(np.arange(n) * 2 * np.pi / n, np.arange(m) * 2 * np.pi / m, indexing="ij")
    v = np.stack([(wide + thick * np.cos(b)) * np.cos(a), (wide + thick * np.cos(b)) * np.sin(a), thick * np.sin(b)], -1).reshape(-1, 3)
    i = np.arange(n * m).reshape(n, m)
    j, k = np.roll(i, -1, 0), np.roll(i, -1, 1)
    f = np.concatenate([np.stack([i, j, np.roll(j, -1, 1)], -1).reshape(-1, 3), np.stack([i, np.roll(j, -1, 1), k], -1).reshape(-1, 3)])
    c, s = np.cos(turn), np.sin(turn)
    return (v @ np.array([[1, 0, 0], [0, c, s], [0, -s, c]]))[f][:, :, :2]


@pytest.mark.parametrize("turn", [0, 0.3, 0.7, 1.2, np.pi / 2])
def test_the_outline_is_that_of_all_triangles_joined(turn):
    tri = torus(40, 20, turn)
    a, b = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    whole = shapely.union_all(shapely.polygons(tri[np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) > 1e-6]), grid_size=0.001)
    got = equipnames.outline(tri)
    assert got.is_valid and got.symmetric_difference(whole).area < 1e-4 * whole.area
    assert len(got.interiors) == sum(not shapely.Polygon(r).buffer(-0.002).is_empty for r in whole.interiors)


def test_triangles_that_do_not_belong_together_are_all_covered():
    rng = np.random.default_rng(3)
    tri = rng.random((60, 3, 2)) * 5 + rng.random((60, 1, 2)) * 40
    whole = shapely.union_all(shapely.polygons(tri))
    assert equipnames.outline(tri).symmetric_difference(whole).area < 0.001 * whole.length  # corners are rounded to 0.001 mm


def test_seen_on_edge_there_is_nothing():
    assert equipnames.outline(np.array([[[0, 0], [1, 1], [2, 2]]], float)).is_empty and equipnames.outline(np.empty((0, 3, 2))).is_empty


def test_a_tiny_nozzle_seen_almost_on_edge_gives_an_outline():
    """From the lying vessel of the tank farm: slivers of a few thousandths of a mm, whose lines cross at almost no angle."""
    tri = np.array([
        [694, 320, 685, 327, 694, 320], [1085, 231, 1074, 229, 1085, 231], [724, 259, 711, 266, 719, 262], [775, 234, 762, 240, 768, 237],
        [775, 234, 768, 237, 781, 232], [815, 219, 806, 222, 819, 217], [1192, 221, 1179, 217, 1186, 219], [1085, 231, 1095, 233, 1092, 196],
        [703, 314, 712, 308, 695, 276], [883, 200, 891, 235, 878, 238], [1052, 227, 1041, 226, 1050, 226], [1085, 231, 1077, 230, 1090, 232],
        [997, 224, 1010, 224, 997, 224], [970, 225, 983, 224, 983, 224], [891, 235, 904, 233, 904, 233], [878, 238, 891, 235, 878, 238],
        [1138, 205, 1142, 243, 1151, 209], [1124, 202, 1129, 240, 1138, 205], [762, 240, 765, 279, 777, 273], [1050, 226, 1063, 228, 1063, 228],
        [997, 224, 1010, 224, 997, 224], [943, 227, 957, 226, 957, 226], [741, 291, 753, 285, 753, 285], [696, 319, 707, 312, 696, 319]]).reshape(-1, 3, 2) / 1000 + [2094, 2031]
    a, b = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    whole = shapely.union_all(shapely.polygons(tri[np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) > 1e-9]), grid_size=0.001)
    assert equipnames.outline(tri).symmetric_difference(whole).area < 0.001
