"""Presentation renders: how the background process is started and followed, and where the camera stands.
No Blender here: a render takes a processor for a while, so the real thing is tried by hand (docs/development.md)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import present  # noqa: E402
from unified_3d_modeling_engine import renders, state  # noqa: E402


class Process:
    pid = 4242


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "RUNS", tmp_path)
    for name in ("house", "office"):
        folder = tmp_path / name / "verified"
        folder.mkdir(parents=True)
        (folder / "job.json").write_text(json.dumps({"outputs": {"model": "m.ifc"}}))
        (folder / "m.ifc").write_text("ifc")
    started, alive = [], set()

    def popen(cmd, **kw):
        started.append((cmd, kw))
        alive.add(Process.pid)
        return Process()

    monkeypatch.setattr(renders.subprocess, "Popen", popen)
    monkeypatch.setattr(renders, "alive", lambda pid: pid in alive)
    return tmp_path, started, alive


def finish(runs, job, ok=True):
    folder = next((runs / job / "renders").glob("*/"))
    (folder / "picture.png").write_bytes(b"png")
    (folder / "result.json").write_text(json.dumps({"ok": ok, "detail": "grey", "seconds": 9}))


def test_a_render_returns_at_once_and_is_gentle_on_the_computer(jobs):
    _, started, _ = jobs
    assert renders.render("house")["status"] == "running"
    cmd, kw = started[0]
    assert kw["creationflags"] & renders.LOW_PRIORITY
    settings = json.loads(Path(cmd[-1], "settings.json").read_text())
    assert settings["threads"] <= max(1, (renders.os.cpu_count() or 1) // 4)
    assert settings["time_limit_s"] <= 300


def test_asking_again_follows_the_same_render_and_then_gives_the_picture(jobs):
    runs, started, _ = jobs
    renders.render("house")
    assert renders.render("house")["status"] == "running"
    finish(runs, "house")
    done = renders.render("house")
    assert done["status"] == "finished" and Path(done["picture"]).is_file()
    assert len(started) == 1


def test_only_one_render_at_a_time(jobs):
    runs, started, alive = jobs
    renders.render("house")
    busy = renders.render("office")
    assert busy["status"] == "busy" and "house" in busy["detail"]
    finish(runs, "house")
    alive.clear()
    assert renders.render("office")["status"] == "running" and len(started) == 2


def test_a_render_that_died_says_so_and_can_be_tried_again(jobs):
    _, started, alive = jobs
    renders.render("house")
    alive.clear()
    assert renders.render("house")["status"] == "failed"
    assert renders.render("house")["status"] == "running" and len(started) == 2


def test_a_blank_picture_is_a_failure(jobs):
    runs, _, _ = jobs
    renders.render("house")
    finish(runs, "house", ok=False)
    out = renders.render("house")
    assert out["status"] == "failed" and "grey" in out["detail"]


def test_refusals(jobs):
    with pytest.raises(ValueError, match="no verified"):
        renders.render("nothing")
    with pytest.raises(ValueError, match="view"):
        renders.render("house", view="below")
    with pytest.raises(ValueError, match="quality"):
        renders.render("house", quality="cinema")


@pytest.mark.parametrize("view", sorted(present.VIEWS))
@pytest.mark.parametrize("size", [(10, 8, 6), (60, 5, 3), (2, 2, 30)])
def test_the_whole_building_is_in_the_picture_and_fills_it(view, size):
    pts = np.array([(x, y, z) for x in (100, 100 + size[0]) for y in (-40, -40 + size[1]) for z in (0, size[2])], float)
    eye, turn = present.camera(pts, present.VIEWS[view], 16 / 9, present.FIELD)
    seen = (pts - eye) @ turn  # along the picture's right, up, and towards the viewer
    assert (seen[:, 2] < 0).all()
    half = np.tan(present.FIELD / 2)
    x, y = abs(seen[:, 0] / seen[:, 2]) / half, abs(seen[:, 1] / seen[:, 2]) / (half * 9 / 16)
    assert max(x.max(), y.max()) == pytest.approx(1 / present.MARGIN, abs=1e-6)
    assert eye[2] > 0


# ---- how things look

@pytest.mark.parametrize("kind, material, like", [
    ("IfcMember ", "S355", "steel"), ("IfcTank ", "P265GH", "steel"), ("IfcSlab FLOOR", "C30/37", "concrete"), ("IfcWall ", "Concrete, in situ", "concrete"), ("IfcWall ", "Brick 215", "brick"),
    ("IfcBeam ", "Glulam GL24h", "timber"), ("IfcColumn ", "C24", "timber"), ("IfcWall ", "Sandwich panel", "sheet"), ("IfcPipeSegment ", "Stainless 316L", "stainless"), ("IfcPlate ", "Aluminium", "aluminium"),
    ("IfcPipeSegment ", "PVC-U", "plastic"), ("IfcWall ", "", "IfcWall"), ("IfcWall ", "Mystery 7", "IfcWall"), ("IfcWindow ", "Timber", "IfcWindow"), ("IfcTank ", "", "other")])
def test_a_part_looks_like_its_material_and_else_like_its_kind(kind, material, like):
    assert present.paint(kind, [material] if material else [])[0] == like


def test_a_metal_is_a_metal_and_the_rest_is_not():
    """No real surface is half metal; colours are those measured on real materials, so nothing is nearly black or pure white."""
    for name, colour, rough, metal in [p for _, p in present.LOOKS] + [present.OTHER] + [m for m in present.MATERIALS]:
        assert metal in (0, 1), name
        assert all(0.01 <= c <= 0.93 for c in colour) and 0.05 <= rough <= 1, name


def cube(size=1.0):
    co = np.array([[x, y, z] for x in (0, size) for y in (0, size) for z in (0, size)], float)
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return co, faces


def test_two_things_in_one_plane_no_longer_share_it():
    """Two walls that overlap at a corner have faces in the same place: the light can't tell which is in front, and the corner turns black."""
    co, faces = cube()
    one, two = present.drawn_in(co, faces, 0.001), present.drawn_in(co, faces, 0.0015)
    assert np.allclose(one.min(0), 0.001) and np.allclose(one.max(0), 0.999)
    assert np.allclose(two.min(0) - one.min(0), 0.0005)


@pytest.mark.parametrize("seed", range(6))
def test_drawing_in_never_moves_anything_visibly(seed):
    from scipy.spatial import ConvexHull
    pts = np.random.default_rng(seed).normal(size=(40, 3)) * 3
    hull = ConvexHull(pts)
    middle = pts.mean(0)
    faces = [f if np.cross(pts[f[1]] - pts[f[0]], pts[f[2]] - pts[f[0]]) @ (pts[f[0]] - middle) > 0 else f[::-1] for f in hull.simplices.tolist()]
    moved = np.linalg.norm(present.drawn_in(pts, faces, 0.001) - pts, axis=1)
    used = np.unique(hull.simplices)
    assert moved.max() <= 0.0031 and moved[used].min() > 0


def test_every_thing_is_drawn_in_by_an_amount_of_its_own():
    steps = [present.step(i) for i in range(40)]
    assert all(a != b for a, b in zip(steps, steps[1:])) and max(steps) <= 0.003 and min(steps) > 0


def test_a_surface_style_keeps_its_colour_and_glass_is_seen_as_glass():
    name, colour, rough, metal = present.styled((1.0, 0.5, 0.0, 1.0))
    assert colour == pytest.approx((0.93, 0.2140, 0.01), abs=1e-3) and metal == 0
    assert present.styled((0.6, 0.8, 0.9, 0.3))[0] == "IfcWindow"
