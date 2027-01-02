"""Dashed outlines of thin tubes (racking posts, 2 mm sheet) as the plans' check sees them: blender/pipeplan.py draws, blender/pipeplancheck.py judges. Plain numpy."""
import random
import sys
from pathlib import Path

import numpy as np
import pytest
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))

import pipeplan  # noqa: E402
import pipeplancheck as pk  # noqa: E402


def tube(x, y, wide, deep, wall, low, high, turn=0.0):
    """An upright rectangular tube, closed: (verts, faces), mm."""
    ring = lambda w, d: [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]  # noqa: E731
    flat = np.array(ring(wide, deep) + ring(wide - 2 * wall, deep - 2 * wall)) @ np.array([[np.cos(turn), np.sin(turn)], [-np.sin(turn), np.cos(turn)]]) + (x, y)
    verts = np.array([(*p, z) for z in (low, high) for p in flat])
    faces = []
    for k in range(4):
        n = (k + 1) % 4
        faces += [(k, n, 8 + n), (k, 8 + n, 8 + k), (4 + n, 4 + k, 12 + k), (4 + n, 12 + k, 12 + n), (k, 4 + n, n), (k, 4 + k, 4 + n), (8 + k, 8 + n, 12 + n), (8 + k, 12 + n, 12 + k)]
    return verts, np.array(faces)


def said(mesh, scale, shift=(0, 0), digits=6, drawn=None):
    """What the check says of the outline drawn for a mesh, at 1:scale, moved by shift mm of paper."""
    shape = pipeplan.overhead(*(drawn or mesh), 1200, np.inf)
    rings = [np.round(np.array(r.coords)[:, :2] / scale + shift, digits) for p in shapely.get_parts(shape) for r in (p.exterior, *p.interiors)]
    return " ".join(pk.outline_problems(rings, [mesh], 1200, np.inf, lambda p: np.asarray(p, float)[:2] / scale, cap=None))


@pytest.mark.parametrize("scale", [20, 50, 100, 200])
def test_a_post_of_thin_sheet_is_drawn_where_it_is(scale):
    assert said(tube(5000, 3000, 100, 70, 2, 5, 5600), scale) == ""


@pytest.mark.parametrize("seed", range(30))
def test_random_thin_tubes(seed):
    r = random.Random(5500 + seed)
    mesh = tube(r.uniform(0, 30000), r.uniform(0, 30000), r.uniform(60, 300), r.uniform(60, 300), r.uniform(1.5, 8), 0, r.uniform(1500, 9000), r.uniform(0, 3))
    scale = r.choice([50, 100, 200])
    assert said(mesh, scale, digits=3) == ""
    way = r.uniform(0, 2 * np.pi)
    assert said(mesh, scale, shift=(0.4 * np.cos(way), 0.4 * np.sin(way)))


@pytest.mark.parametrize("wrong", [(5000, 3000, 160, 70), (5000, 3000, 100, 130), (5040, 3000, 100, 70)])
def test_an_outline_of_another_size_or_place_is_found(wrong):
    assert said(tube(5000, 3000, 100, 70, 2, 5, 5600), 100, drawn=tube(*wrong, 2, 5, 5600))
