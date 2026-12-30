"""The checker's own measuring of a gauge on a pipe (blender/gaugecheck.py), on meshes made from the builder's numbers and then spoiled."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import gaugecheck  # noqa: E402
import gauges  # noqa: E402

X, Y, Z = np.eye(3)
AT = np.array([500.0, 200, 1500])


def rod(start, end, dia, n=32):
    way = (end - start) / np.linalg.norm(end - start)
    a = np.cross(way, Z if abs(way[2]) < 0.9 else X)
    a /= np.linalg.norm(a)
    b = np.cross(way, a)
    t = np.arange(n) * 2 * np.pi / n
    ring = dia / 2 * (np.cos(t)[:, None] * a + np.sin(t)[:, None] * b)
    v = np.vstack([start + ring, end + ring, [start], [end]])
    k, m = np.arange(n), (np.arange(n) + 1) % n
    f = np.vstack([np.c_[k, m, n + m], np.c_[k, n + m, n + k], np.c_[m, k, np.full(n, 2 * n)], np.c_[n + k, n + m, np.full(n, 2 * n + 1)]])
    return v, f


def mesh(kind="pressure_gauge", od=88.9, way=X, facing=Z, at=AT, drop=(), **how):
    vs, fs, n = [], [], 0
    for s in gauges.layout(kind, od, way, facing, **how)["solids"]:
        if s["name"] not in drop:
            v, f = rod(s["start"] + at, s["end"] + at, s["dia"])
            vs.append(v)
            fs.append(f + n)
            n += len(v)
    return np.vstack(vs), np.vstack(fs)


def problems(m, kind="pressure_gauge", od=88.9, way=X, facing=Z, at=AT, **how):
    return gaugecheck.measure(*m, kind, od, at, way, facing, **how)["problems"]


@pytest.mark.parametrize("kind", gauges.KINDS)
@pytest.mark.parametrize("way, facing", [(X, Z), (Y, X), (Z, -Y)])
def test_one_as_asked_has_no_problems(kind, way, facing):
    assert problems(mesh(kind, way=way, facing=facing), kind, way=way, facing=facing) == []


def test_own_sizes_are_measured():
    how = {"case": 160, "reach": 420}
    assert problems(mesh(**how), **how) == []


@pytest.mark.parametrize("made, says", [
    ({"at": AT + [0, 0, 5]}, "touch"), ({"at": AT + [40, 0, 0]}, "middle"), ({"facing": Y}, "touch"), ({"case": 160}, "case"), ({"reach": 400}, "case"), ({"drop": ("root valve",)}, "root valve"),
    ({"drop": ("case",)}, "case"), ({"drop": ("stem",)}, "stem"), ({"kind": "thermometer"}, "root valve")])
def test_what_is_not_as_asked_is_seen(made, says):
    assert any(says in p for p in problems(mesh(**made))), problems(mesh(**made))


def test_a_root_valve_nobody_asked_for_is_seen():
    assert any("root valve" in p for p in problems(mesh("pressure_gauge", reach=224.45), "thermometer", reach=224.45))
