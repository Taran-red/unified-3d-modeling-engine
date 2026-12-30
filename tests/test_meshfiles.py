"""Models as GLB (for a web browser) and 3MF (for 3D printing): written by blender/glb.py and sidecar/threemf.py, read back by meshcheck.py."""
import json
import math
import random
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "blender"), str(ROOT / "sidecar")]
import glb  # noqa: E402
import meshcheck  # noqa: E402
import threemf  # noqa: E402

FACES = np.array([(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])


def box(at, size, turn=0.0):
    x, y, z = size
    v = np.array([(0, 0, 0), (x, 0, 0), (x, y, 0), (0, y, 0), (0, 0, z), (x, 0, z), (x, y, z), (0, y, z)], float)
    c, s = math.cos(turn), math.sin(turn)
    return v @ np.array([(c, s, 0), (-s, c, 0), (0, 0, 1)]) + np.array(at, float), FACES.copy()


def scene(seed, far=0.0):
    r = random.Random(seed)
    out = {}
    for i in range(r.randint(1, 12)):
        v, f = box([r.uniform(-5e4, 5e4) + far for _ in range(3)], [r.uniform(5, 9000) for _ in range(3)], r.uniform(0, 6))
        out[f"id{i}"] = {"name": f"Thing {i} \u00e9 <&>", "verts": v, "faces": f, "colour": [r.random() for _ in range(3)]}
    return out


def want(things):
    return {k: (t["name"], t["verts"], t["faces"]) for k, t in things.items()}


@pytest.mark.parametrize("seed", range(20))
def test_a_glb_reads_back_as_the_same_things_in_the_same_place(tmp_path, seed):
    things = scene(seed, far=0 if seed % 2 else 4e6)  # far from the origin too, where 32-bit numbers get coarse
    glb.write(tmp_path / "m.glb", things)
    problems, said = meshcheck.glb(tmp_path / "m.glb", want(things))
    assert not problems and said["things"] == len(things)


def test_a_glb_stands_upright_in_metres(tmp_path):
    v, f = box((0, 0, 0), (1000, 2000, 3000))
    glb.write(tmp_path / "m.glb", {"a": {"name": "a", "verts": v, "faces": f}})
    raw = (tmp_path / "m.glb").read_bytes()
    doc = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
    top = doc["nodes"][doc["scenes"][0]["nodes"][0]]
    x, y, z, w = top["rotation"]
    turned = np.array([2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)])
    assert np.allclose(turned, (0, 1, 0), atol=1e-6)  # the model's up is the viewer's up
    assert np.allclose(np.array(doc["accessors"][0]["max"]) - doc["accessors"][0]["min"], (1, 2, 3), atol=1e-6)


@pytest.mark.parametrize("fault", ("moved", "lost", "extra", "renamed", "scaled", "hole", "inside_out", "cut_short"))
def test_faults_in_a_glb_are_found(tmp_path, fault):
    for seed in range(100, 112):
        good = scene(seed)
        bad = {k: dict(t) for k, t in good.items()}
        k = sorted(bad)[seed % len(bad)]
        if fault == "moved":
            bad[k]["verts"] = bad[k]["verts"] + (0, 3, 0)
        elif fault == "lost":
            bad["id_new"] = bad.pop(k)
        elif fault == "extra":
            bad["more"] = dict(bad[k])
        elif fault == "renamed":
            bad[k]["name"] = "other"
        elif fault == "scaled":
            bad[k]["verts"] = bad[k]["verts"] * 1.01
        elif fault == "hole":
            bad[k]["faces"] = bad[k]["faces"][1:]
        elif fault == "inside_out":
            bad[k]["faces"] = bad[k]["faces"][:, ::-1]
        glb.write(tmp_path / "m.glb", bad)
        if fault == "cut_short":
            (tmp_path / "m.glb").write_bytes((tmp_path / "m.glb").read_bytes()[:-8])
        assert meshcheck.glb(tmp_path / "m.glb", want(good))[0], (fault, seed)


def test_a_model_with_nothing_in_it_is_refused(tmp_path):
    with pytest.raises(ValueError, match="nothing"):
        glb.write(tmp_path / "m.glb", {})


@pytest.mark.parametrize("seed", range(12))
def test_a_3mf_reads_back_as_the_same_closed_bodies(tmp_path, seed):
    things = scene(200 + seed)
    threemf.write(tmp_path / "m.3mf", things)
    problems, said = meshcheck.threemf(tmp_path / "m.3mf", want(things))
    assert not problems and said["bodies"] == len(things)


def test_a_body_with_a_hole_in_its_skin_is_not_written_for_printing(tmp_path):
    v, f = box((0, 0, 0), (10, 10, 10))
    with pytest.raises(ValueError, match="closed"):
        threemf.write(tmp_path / "m.3mf", {"a": {"name": "a", "verts": v, "faces": f[1:]}})


@pytest.mark.parametrize("fault", ("moved", "renamed", "scaled", "extra"))
def test_faults_in_a_3mf_are_found(tmp_path, fault):
    for seed in range(300, 306):
        good = scene(seed)
        bad = {k: dict(t) for k, t in good.items()}
        k = sorted(bad)[0]
        if fault == "moved":
            bad[k]["verts"] = bad[k]["verts"] + (0, 0, 2)
        elif fault == "renamed":
            bad[k]["name"] = "other"
        elif fault == "scaled":
            bad[k]["verts"] = bad[k]["verts"] / 25.4
        else:
            bad["more"] = {**bad[k], "name": "more"}
        threemf.write(tmp_path / "m.3mf", bad)
        assert meshcheck.threemf(tmp_path / "m.3mf", want(good))[0], (fault, seed)


@pytest.mark.parametrize("seed", range(6))
def test_solids_of_the_cad_kernel_become_closed_bodies(tmp_path, seed):
    from build123d import Align, Box, Cylinder, Pos, fillet
    r = random.Random(400 + seed)
    a, b, c = (r.uniform(20, 120) for _ in range(3))
    solid = fillet(Box(a, b, c).edges(), r.uniform(1, 5)) - Pos(0, 0, 0) * Cylinder(r.uniform(3, 8), c * 2)
    solid += Pos(a / 2, 0, 0) * Cylinder(5, c / 3, align=(Align.CENTER,) * 3)
    v, f = threemf.mesh(solid)
    threemf.write(tmp_path / "m.3mf", {"p": {"name": "part", "verts": v, "faces": f}})
    problems, _ = meshcheck.threemf(tmp_path / "m.3mf", {"p": ("part", v, f)})
    assert not problems
    assert abs(meshcheck.volume(v, f) / solid.volume - 1) < 0.01
