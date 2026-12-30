"""Loading Bonsai must not cost other running Blenders their packages.

Blender keeps the packages of its extensions in one folder for all its processes. When an add-on fails to load and
`refresh_handled` is false, it removes them there: one Blender that ran out of memory then broke every job on the machine."""
import sys
import types
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "blender"))
common = pytest.importorskip("common")


def loading(monkeypatch, there, works=True):
    calls = []
    fake = types.ModuleType("addon_utils")
    fake.enable = lambda name, **how: calls.append(how) or (types.ModuleType(name) if works else None)
    monkeypatch.setitem(sys.modules, "addon_utils", fake)
    monkeypatch.setattr(common.importlib.util, "find_spec", lambda name: object() if there else None)
    return calls


@pytest.mark.parametrize("there", [True, False])
def test_blender_may_only_touch_the_packages_when_they_are_missing(there, monkeypatch):
    calls = loading(monkeypatch, there)
    assert common.enable_bonsai()
    assert calls == [{"default_set": True, "persistent": False, "refresh_handled": there}]


def test_a_failure_says_what_to_do(monkeypatch):
    loading(monkeypatch, True, works=False)
    with pytest.raises(RuntimeError, match="Bonsai.*memory"):
        common.enable_bonsai()


@pytest.mark.parametrize("there", [True, False])
def test_a_blender_started_in_advance_leaves_the_packages_alone_too(there, tmp_path):
    import subprocess
    (tmp_path / "addon_utils.py").write_text("def enable(name, **how):\n    print('ENABLE', how['refresh_handled'])\n")
    names = ("ifcopenshell", "lxml", "shapely") if there else ("ifcopenshell", "lxml")
    for name in names:
        (tmp_path / f"{name}.py").write_text("")
    script = Path(__file__).parent.parent / "blender" / "standby.py"
    run = subprocess.run([sys.executable, "-I", "-S", "-c", f"import sys, runpy; sys.path.insert(0, {str(tmp_path)!r}); runpy.run_path({str(script)!r}, run_name='__main__')"],
                         capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert f"ENABLE {there}" in run.stdout and "UNIFIED_3D_STANDBY_FAILED bonsai" in run.stdout, run.stderr
    assert run.returncode == 4


def _box(x, y, z, at=0.0):
    v = [[a, b, c] for a in (at, at + x) for b in (0, y) for c in (0, z)]
    return np.array(v, float), np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])


def test_a_thing_that_loaded_only_in_part_is_noticed():
    """A column's shell went missing from every picture because Blender had loaded an object of its name, with a tenth of its surface."""
    shell, skirt = _box(1000, 1000, 9000), _box(1000, 1000, 2000, 1000)
    whole = np.concatenate([shell[0], skirt[0]]), np.concatenate([shell[1], skirt[1] + 8])
    assert common.partly(whole, whole) is None
    assert "%" in common.partly(skirt, whole)
    inner = np.concatenate([whole[0], _box(900, 900, 8000)[0]]), np.concatenate([whole[1], _box(1, 1, 1)[1] + 16])
    assert "of its surface" in common.partly(whole, inner)  # the same size over all, but the inside is missing


def test_a_rounder_or_coarser_mesh_is_the_same_thing():
    def pipe(n):
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        v = np.concatenate([np.c_[50 * np.cos(a), 50 * np.sin(a), np.full(n, z)] for z in (0, 3000)])
        i = np.arange(n)
        j = (i + 1) % n
        return v, np.concatenate([np.c_[i, j, j + n], np.c_[i, j + n, i + n]])
    assert common.partly(pipe(12), pipe(64)) is None and common.partly(pipe(64), pipe(12)) is None
