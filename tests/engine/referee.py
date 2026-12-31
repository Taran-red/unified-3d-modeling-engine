"""Random parts solved twice: by the engine in this project, and by Gmsh and CalculiX, which share nothing with it. For development: it needs both programs
(python -m unified_3d_modeling_engine tools install calculix gmsh).

Usage: python referee.py <engine program> <work folder> <first seed> <parts>"""
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from build123d import Align, Axis, Box, Cylinder, Pos, Rot, export_step, fillet

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[2] / "sidecar")]
import partstrength  # noqa: E402
from unified_3d_modeling_engine import system, tools  # noqa: E402

E, NU = 210000.0, 0.3
LOW = (Align.CENTER, Align.CENTER, Align.MIN)


def bracket(r):
    """An angle: screwed-down foot, upright with a hole, a rounded inner corner. Held under the foot, pushed on the upright."""
    w, foot, up, t = r.uniform(30, 60), r.uniform(40, 80), r.uniform(40, 80), r.uniform(6, 12)
    p = Box(foot, w, t, align=(Align.MIN, Align.CENTER, Align.MIN)) + Box(t, w, up, align=(Align.MIN, Align.CENTER, Align.MIN))
    inner = [e for e in p.edges().filter_by(Axis.Y) if abs(e.center().X - t) < 1e-6 and abs(e.center().Z - t) < 1e-6]
    p = fillet(inner, r.uniform(3, 8))
    d = r.uniform(8, w * 0.4)
    p -= Pos(0, 0, t + 8 + (up - t - 8) / 2) * Rot(0, 90, 0) * Cylinder(d / 2, 4 * t)
    return p, (2, 0.0), (0, 0.0), [r.uniform(200, 900), r.uniform(-300, 300), r.uniform(-300, 300)]


def plate(r):
    """A plate with holes, held at one end and pulled and bent at the other."""
    l, w, t = r.uniform(80, 140), r.uniform(30, 60), r.uniform(5, 14)
    p = Box(l, w, t, align=(Align.MIN, Align.CENTER, Align.MIN))
    for i in range(r.randint(1, 3)):
        d = r.uniform(0.2, 0.45) * w
        p -= Pos(l * (0.3 + 0.2 * i), r.uniform(-0.12, 0.12) * w, 0) * Cylinder(d / 2, 4 * t)
    return p, (0, 0.0), (0, l), [r.uniform(500, 5000), r.uniform(-400, 400), r.uniform(-200, 200)]


def shaft(r):
    """A stepped shaft with a rounded shoulder and sometimes a bore."""
    a, b = r.uniform(10, 18), r.uniform(5, 9)
    la, lb = r.uniform(20, 50), r.uniform(20, 50)
    p = Cylinder(a, la, align=LOW) + Pos(0, 0, la) * Cylinder(b, lb, align=LOW)
    p = fillet([e for e in p.edges() if abs(e.center().Z - la) < 1e-6 and abs(e.length - math.tau * b) < 1e-3], r.uniform(1, min(3, a - b - 0.5)))
    if r.random() < 0.5:
        p -= Cylinder(b * r.uniform(0.3, 0.6), 400)
    return p, (2, 0.0), (2, la + lb), [r.uniform(-400, 400), r.uniform(-400, 400), r.uniform(-3000, 3000)]


def on(points, plane):
    return np.abs(points[..., plane[0]] - plane[1]) < 1e-5


def ours(engine, shape, held, pushed, force, cell, folder, probes):
    lines = [f"material {E} {NU}", f"cell {cell}"]
    fixed = loaded = None
    for i, f in enumerate(shape.faces()):
        v, t = f.tessellate(0.02, 0.15)
        v = np.array([[p.X, p.Y, p.Z] for p in v])
        if on(v, held).all():
            fixed = i
        if on(v, pushed).all():
            loaded = i
        for q in t:
            lines.append(f"tri {i} " + " ".join(f"{x:.12g}" for x in v[list(q)].ravel()))
    lines += [f"fixed {fixed}", f"force {loaded} " + " ".join(map(str, force))]
    lines += ["probe " + " ".join(f"{x:.9g}" for x in p) for p in probes]
    (folder / "q.txt").write_text("\n".join(lines))
    t = time.time()
    run = subprocess.run([engine, "strength", str(folder / "q.txt"), str(folder / "a.txt")], capture_output=True, text=True, timeout=100)
    if run.returncode:
        raise SystemExit(f"engine: {run.stderr}")
    out = [x.split() for x in (folder / "a.txt").read_text().splitlines()]
    pr = np.array([[float(x) for x in q[4:8]] if q[4] != "none" else [np.nan] * 4 for q in out if q[0] == "probe"])
    skin = np.array([[float(x) for x in q[1:9]] for q in out if q[0] == "skin"])
    return pr, skin, time.time() - t


def reported(shape, held, pushed, force, folder):
    """(the highest stress, where) as a part job reports it, after looking closer."""
    job = {"features": [], "part": {}, "strength": {"material": {"e_mpa": E, "poisson": NU, "yield_mpa": 235}, "held": [{"faces": {"xyz"[held[0]]: held[1]}}],
                                                    "loads": [{"name": "F", "faces": {"xyz"[pushed[0]]: pushed[1]}, "force_n": force}]}}
    said, _, _ = partstrength.solve(job, shape.solids()[0], folder)
    return said["peaks_mpa"][-1], np.array(said["at_mm"])


def theirs(shape, held, pushed, force, size, folder, around=None):
    """around: a place where the elements are only `size` / 15 big, so that a peak there settles."""
    export_step(shape, str(folder / "p.step"))
    ball = "" if around is None else (f"Field[1]=Ball;Field[1].Radius={size * .45};Field[1].Thickness={size * 1.9};Field[1].VIn={size / 15};Field[1].VOut={size};"
                                      f"Field[1].XCenter={around[0]};Field[1].YCenter={around[1]};Field[1].ZCenter={around[2]};Background Field=1;\n")
    (folder / "p.geo").write_text(f'Merge "p.step";\nMesh.MeshSizeMax={size};\nMesh.MeshSizeFromCurvature=20;\nMesh.ElementOrder=2;\nMesh.HighOrderOptimize=1;\nMesh.MshFileVersion=2.2;\nMesh.Algorithm3D=10;\n{ball}')
    def run(args):
        r = subprocess.run(args, cwd=folder, capture_output=True, text=True, timeout=100, env={**os.environ, "OMP_NUM_THREADS": "4"}, creationflags=system.NO_WINDOW)
        if r.returncode:
            raise SystemExit(f"{args[0]}: {(r.stdout + r.stderr)[-500:]}")
    run([tools.program("gmsh", "gmsh"), "-3", "p.geo", "-o", "p.msh", "-v", "1"])
    text = (folder / "p.msh").read_text().split("\n")
    a = text.index("$Nodes")
    n = int(text[a + 1])
    xyz = np.array([[float(x) for x in q.split()[1:]] for q in text[a + 2:a + 2 + n]])
    a = text.index("$Elements")
    tets = [[int(x) for x in q.split()] for q in text[a + 2:a + 2 + int(text[a + 1])]]
    tets = np.array([q[3 + q[2]:] for q in tets if q[1] == 11]) - 1
    tets[:, [8, 9]] = tets[:, [9, 8]]  # the two programs count the last two middles the other way round
    load = np.zeros((n, 3))
    area = 0.0
    for f in ((0, 1, 2, 4, 5, 6), (0, 1, 3, 4, 8, 7), (1, 2, 3, 5, 9, 8), (0, 2, 3, 6, 9, 7)):
        q = tets[:, f]
        q = q[on(xyz[q], pushed).all(1)]
        s = np.linalg.norm(np.cross(xyz[q[:, 1]] - xyz[q[:, 0]], xyz[q[:, 2]] - xyz[q[:, 0]]), axis=1) / 2
        area += s.sum()
        for k in (3, 4, 5):
            np.add.at(load, q[:, k], s[:, None] / 3 * np.array(force))
    load /= area
    used = set(tets.ravel().tolist())
    out = ["*NODE,NSET=ALL", *(f"{i + 1},{p[0]:.10g},{p[1]:.10g},{p[2]:.10g}" for i, p in enumerate(xyz) if i in used),
           "*ELEMENT,TYPE=C3D10,ELSET=E", *(f"{i + 1}," + ",".join(map(str, t + 1)) for i, t in enumerate(tets)),
           "*NSET,NSET=HELD", *(str(i + 1) for i in np.unique(tets) if on(xyz[i], held)), f"*MATERIAL,NAME=M\n*ELASTIC\n{E},{NU}\n*SOLID SECTION,ELSET=E,MATERIAL=M",
           "*BOUNDARY\nHELD,1,3\n*STEP\n*STATIC\n*CLOAD", *(f"{i + 1},{k + 1},{load[i, k]:.10g}" for i in np.nonzero(load.any(1))[0] for k in range(3)),
           "*NODE FILE\nU\n*EL FILE\nS\n*END STEP\n"]
    (folder / "p.inp").write_text("\n".join(out))
    run([tools.program("calculix", "ccx"), "p"])
    u, s, now = np.full((n, 3), np.nan), np.full((n, 6), np.nan), None
    for q in (folder / "p.frd").read_text().split("\n"):
        if q.startswith(" -4"):
            now = {"DISP": u, "STRESS": s}.get(q.split()[1])
        elif q.startswith(" -3"):
            now = None
        elif q.startswith(" -1") and now is not None:
            now[int(q[3:13]) - 1] = [float(q[13 + 12 * k:25 + 12 * k]) for k in range(now.shape[1])]
    vm = np.sqrt(((s[:, 0] - s[:, 1]) ** 2 + (s[:, 1] - s[:, 2]) ** 2 + (s[:, 2] - s[:, 0]) ** 2) / 2 + 3 * (s[:, 3:] ** 2).sum(1))
    return xyz, u, vm


def main(engine, folder, first, count):
    folder = Path(folder)
    worst = 0
    for seed in range(int(first), int(first) + int(count)):
        r = random.Random(seed)
        kind = r.choice([bracket, plate, shaft])
        shape, held, pushed, force = kind(r)
        size = (shape.volume ** (1 / 3)) / 9
        home = folder / f"r{seed}"
        home.mkdir(parents=True, exist_ok=True)
        t = time.time()
        xyz, u, vm = theirs(shape, held, pushed, force, size, home)
        t = time.time() - t
        far = ~np.isnan(vm) & (np.abs(xyz[:, held[0]] - held[1]) > 1.2 * size) & (np.abs(xyz[:, pushed[0]] - pushed[1]) > 1.2 * size)
        some = np.random.default_rng(seed).choice(np.nonzero(far)[0], min(300, far.sum()), replace=False)
        got, skin, mine = ours(engine, shape, held, pushed, force, size, home, xyz[some])
        ok = ~np.isnan(got[:, 3])
        top, theirs_top = np.linalg.norm(skin[:, 4:7], axis=1).max(), np.nanmax(np.linalg.norm(u, axis=1))
        peak, at = reported(shape, held, pushed, force, home)
        near_xyz, _, near_vm = theirs(shape, held, pushed, force, size, home, at)
        theirs_peak = near_vm[~np.isnan(near_vm) & (np.linalg.norm(near_xyz - at, axis=1) < 1.3 * size)].max()
        off = np.sqrt(np.mean((got[ok, 3] - vm[some][ok]) ** 2)) / vm[far].max()
        bad = abs(top / theirs_top - 1) > 0.03 or abs(peak / theirs_peak - 1) > 0.12 or off > 0.04
        worst += bad
        print(f"{'BAD' if bad else 'ok '} {seed} {kind.__name__:8} moves {top:.4g} / {theirs_top:.4g} ({top / theirs_top - 1:+.1%})  peak {peak:.1f} / {theirs_peak:.1f} "
              f"({peak / theirs_peak - 1:+.1%})  spread {off:.1%}  {mine:.1f} s / {t:.1f} s", flush=True)
    return worst


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
