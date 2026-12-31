"""Stress and movement of a finished part under its loads, with the project's own engine (engine/, Rust): solved once over the whole part, then closer and closer around the highest places until the peak settles.

Reads the STEP file; writes strength.json, strength.csv and preview_strength.png. Linear: small movements, stress below yield."""
import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
from build123d import GeomType, import_step  # noqa: E402

from unified_3d_modeling_engine import system  # noqa: E402

G = 9.80665
FIRST, CLEAR = 12, 9   # cells along the side of a cube of the part's volume; and the share of that side next to held faces that isn't judged
SETTLED = 0.08       # the peak may change this much from one look to the next
ALIKE = 1e-5
SHARP = 20           # degrees between two faces from which an inner edge counts as sharp
LIMIT = 200          # seconds for one grid


def wanted(job, want):
    """Faces in words: for messages."""
    if "hole" in want:
        return f"hole {want['hole']}"
    if "circle_mm" in want:
        return f"round face of {want['circle_mm']:g} mm"
    (axis, at), = want.items()
    return f"flat face at {axis} = {at:g}"


def picked(job, solid, want):
    """The numbers of the faces a job means."""
    faces, out = solid.faces(), []
    if "circle_mm" in want or "hole" in want:
        hole = next((f for f in job["features"] if f["name"] == want.get("hole")), None)
        wide = hole["diameter_mm"] if hole else want["circle_mm"]
        for i, f in enumerate(faces):
            if f.geom_type != GeomType.CYLINDER or abs(2 * f.radius - wide) > 1e-4:
                continue
            if hole:
                import make_part
                a = f.axis_of_rotation
                k = "xyz".index({"xy": "z", "xz": "y", "yz": "x"}[hole["on"]])
                u, v = ("xyz".index(c) for c in hole["on"])
                at, way = tuple(a.position), tuple(a.direction)
                if abs(abs(way[k]) - 1) > 1e-6 or not any(math.hypot(at[u] - p, at[v] - q) < 1e-4 for p, q in make_part.spots(hole)):
                    continue
            out.append(i)
    else:
        (axis, at), = want.items()
        k = "xyz".index(axis)
        out = [i for i, f in enumerate(faces) if f.geom_type == GeomType.PLANE and abs(tuple(f.normal_at())[k]) > 1 - 1e-9 and abs(tuple(f.center())[k] - at) < ALIKE]
    if not out:
        raise ValueError(f"strength: the part has no {wanted(job, want)}")
    return out


def surface(solid):
    """[(face, triangle 3 x 3)], close to the true surface."""
    size = max(solid.bounding_box().size)
    out = []
    for i, f in enumerate(solid.faces()):
        at, tri = f.tessellate(min(0.02, size / 4000), 0.12)
        at = np.array([tuple(p) for p in at], float)
        out += [(i, at[list(t)]) for t in tri]
    return out


def question(job, tris, faces, areas, cell, probes=()):
    """The lines the engine reads. faces: {"held": [[...]], "loads": [[...]]}, the numbers of the faces of each."""
    s, m = job["strength"], job["strength"]["material"]
    lines = [f"material {m['e_mpa']:.9g} {m['poisson']:.9g}", f"cell {cell:.9g}"]
    if s.get("own_weight"):
        lines.append(f"body 0 0 {-job['part']['material']['density_kg_m3'] * 1e-9 * G:.12g}")
    for i, t in tris:
        lines.append(f"tri {i} " + " ".join(f"{x:.12g}" for x in t.ravel()))
    for h, which in zip(s["held"], faces["held"]):
        lines += [f"{h.get('how', 'fixed')} {i}" for i in which]
    for q, which in zip(s["loads"], faces["loads"]):
        if "force_n" in q:
            whole = sum(areas[i] for i in which)
            lines += [f"force {i} " + " ".join(f"{x * areas[i] / whole:.12g}" for x in q["force_n"]) for i in which]
        else:
            lines += [f"pressure {i} {q['pressure_mpa']:.12g}" for i in which]
    return lines + ["probe " + " ".join(f"{x:.12g}" for x in p) for p in probes]


def run(lines, folder, name):
    ask, answer = folder / f"{name}.txt", folder / f"{name}.out"
    ask.write_text("\n".join(lines), encoding="ascii")
    try:
        done = subprocess.run([system.engine(), "strength", str(ask), str(answer)], capture_output=True, text=True, timeout=LIMIT, creationflags=system.NO_WINDOW)
        if done.returncode:
            raise ValueError(f"strength: {done.stderr.strip() or 'the engine stopped without a word'}")
        out = {"skin": [], "probes": [], "held": [], "closer": []}
        for line in answer.read_text(encoding="ascii").splitlines():
            key, *w = line.split()
            if key == "grid":
                out.update(step=[float(x) for x in w[:3]], cells=int(w[4]))
            elif key == "loads":
                out["loads"] = [float(x) for x in w]
            elif key == "hold":
                out["held"].append((int(w[0]), [float(x) for x in w[1:4]], [float(x) for x in w[4:7]]))
            elif key == "closer":  # which place, face, size of the cells, where, von Mises, stress; a line for each look at it
                v = [float(x) for x in w]
                if v[0] == len(out["closer"]):
                    out["closer"].append([])
                out["closer"][-1].append({"face": int(v[1]), "cell": v[2], "at": v[3:6], "vm": v[6], "s": v[7:13]})
            elif w[-1] == "none":
                out["probes"].append(None)
            else:
                face = int(w.pop(0)) if key == "skin" else None
                v = [float(x) for x in w]
                out["skin" if key == "skin" else "probes"].append({"face": face, "at": v[:3], "u": v[3:6], "vm": v[6], "s": v[7:13]})
        return out
    finally:
        for f in (ask, answer):
            f.unlink(missing_ok=True)


def far(at, tris, reach):
    """Which points lie further than `reach` from every one of the triangles."""
    out = np.ones(len(at), bool)
    for t in tris:
        a, b, c = t
        lo, hi = t.min(0) - reach, t.max(0) + reach
        near = np.flatnonzero(out & ((at >= lo) & (at <= hi)).all(1))
        if not len(near):
            continue
        n = np.cross(b - a, c - a)
        n /= max(np.linalg.norm(n), 1e-300)
        p = at[near]
        off = (p - a) @ n
        q = p - off[:, None] * n
        inside = np.ones(len(p), bool)
        gap = np.full(len(p), np.inf)
        for s, e in ((a, b), (b, c), (c, a)):
            inside &= np.cross(e - s, q - s) @ n >= 0
            along = np.clip((p - s) @ (e - s) / max((e - s) @ (e - s), 1e-300), 0, 1)
            gap = np.minimum(gap, np.linalg.norm(p - s - along[:, None] * (e - s), axis=1))
        gap[inside] = np.abs(off[inside])
        out[near[gap <= reach]] = False
    return out


def sharp(tris):
    """The inner edges that aren't rounded, m x 2 x 3, from the triangles on both sides: stress there has no limit, whatever a grid makes of it."""
    tri = np.array([t for _, t in tris])
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    long = np.linalg.norm(n, axis=1)
    tri, n = tri[long > 1e-12], (n / np.maximum(long, 1e-300)[:, None])[long > 1e-12]
    edges, out = {}, []
    for i, t in enumerate(tri):
        q = [tuple(p) for p in np.round(t, 5)]
        for k in range(3):
            edges.setdefault(frozenset((q[k], q[(k + 1) % 3])), []).append((i, k))
    for pair in edges.values():
        if len(pair) == 2:
            (i, k), (j, m) = pair
            a, b = tri[i][k], tri[i][(k + 1) % 3]
            if n[i] @ n[j] < math.cos(math.radians(SHARP)) and (tri[j][(m + 2) % 3] - a) @ n[i] > 0:
                out.append((a, b))
    return np.array(out).reshape(-1, 2, 3)


def beside(at, edges, reach):
    """Is a point within reach of one of the edges?"""
    if not len(edges):
        return False
    a, way = edges[:, 0], edges[:, 1] - edges[:, 0]
    t = np.clip(((at - a) * way).sum(1) / np.maximum((way * way).sum(1), 1e-300), 0, 1)
    return bool(np.linalg.norm(at - a - t[:, None] * way, axis=1).min() <= reach)


def solve(job, solid, folder):
    s = job["strength"]
    tris, areas = surface(solid), [f.area for f in solid.faces()]
    faces = {k: [picked(job, solid, q["faces"]) for q in s[k]] for k in ("held", "loads")}
    held = {i for w in faces["held"] for i in w}
    both = held & {i for w in faces["loads"] for i in w}
    if both:
        raise ValueError("strength: the same face is held and loaded")
    cell = solid.volume ** (1 / 3) / FIRST
    clear = solid.volume ** (1 / 3) / CLEAR
    tight = [t for i, t in tris if i in held]
    got = run([*question(job, tris, faces, areas, cell), f"closer {clear:.9g}"], folder, "strength-grid")
    at, vm = np.array([r["at"] for r in got["skin"]]), np.array([r["vm"] for r in got["skin"]])
    judged = far(at, tight, clear)
    if not judged.any() or not got["closer"]:
        raise ValueError("strength: the whole part lies next to its held faces")
    edges = sharp(tris)
    # a sharp edge among the places comes first: there is no figure for it, however high the others are
    looks = sorted(got["closer"], key=lambda q: (beside(np.array(q[-1]["at"]), edges, q[-1]["cell"]), q[-1]["vm"]))
    grids = looks[-1]
    settled = len(grids) > 1 and abs(grids[-1]["vm"] / grids[-2]["vm"] - 1) <= SETTLED
    top = int(np.linalg.norm(at - np.array(grids[0]["at"]), axis=1).argmin())
    u = np.array([r["u"] for r in got["skin"]])
    long = np.linalg.norm(u, axis=1)
    peak = grids[-1]["vm"]
    force = {}
    for i, f, m in got["held"]:
        force[i] = f
    out = {"peak_mpa": peak, "at_mm": [round(x, 3) for x in grids[-1]["at"]], "yield_mpa": s["material"]["yield_mpa"], "safety": s["material"]["yield_mpa"] / peak,
           "move_mm": float(long.max()), "moves_at_mm": [round(x, 3) for x in got["skin"][int(long.argmax())]["at"]], "settled": bool(settled), "at_sharp_edge": beside(np.array(grids[-1]["at"]), edges, grids[-1]["cell"]),
           "peaks_mpa": [g["vm"] for g in grids], "cells_mm": [g["cell"] for g in grids], "stress_mpa": grids[-1]["s"], "cells": got["cells"], "cell_mm": cell, "clear_mm": clear, "next_to_held_mpa": float(vm[~judged].max()) if (~judged).any() else None,
           "held": [{"faces": wanted(job, h["faces"]), "how": h.get("how", "fixed"), "force_n": [sum(force[i][k] for i in w) for k in range(3)]} for h, w in zip(s["held"], faces["held"])],
           "loads": [{"name": q["name"], "faces": wanted(job, q["faces"]), "area_mm2": sum(areas[i] for i in w)} for q, w in zip(s["loads"], faces["loads"])]}
    return out, tris, got


def picture(solid, got, out):
    """The four views in colours: blue is no stress, red the peak or more."""
    import partpicture
    from scipy.spatial import cKDTree
    shape = partpicture.mesh(solid)
    tree = cKDTree(np.array([r["at"] for r in got["skin"]]))
    vm = np.array([r["vm"] for r in got["skin"]])
    tri = shape[0]
    small = []
    reach = max(solid.bounding_box().size) / 60
    normal = []
    for t, n in zip(tri, shape[1]):  # small enough to show how the stress changes over a face
        todo = [t]
        while todo:
            a, b, c = todo.pop()
            sides = [np.linalg.norm(b - a), np.linalg.norm(c - b), np.linalg.norm(a - c)]
            if max(sides) <= reach:
                small.append((a, b, c))
                normal.append(n)
                continue
            k = int(np.argmax(sides))
            p, q, r = ((a, b, c), (b, c, a), (c, a, b))[k]
            m = (p + q) / 2
            todo += [np.array([p, m, r]), np.array([m, q, r])]
    small = np.array(small)
    d, i = tree.query(small.mean(1), k=3)
    w = 1 / np.maximum(d, 1e-9)
    part = np.clip((vm[i] * w).sum(1) / w.sum(1) / out["peak_mpa"], 0, 1)
    stops = np.array([[49, 80, 200], [60, 170, 220], [90, 190, 90], [240, 210, 70], [215, 50, 40]], float)
    colour = np.stack([np.interp(part, np.linspace(0, 1, 5), stops[:, k]) for k in range(3)], 1)
    return partpicture.sheet(solid, (small, np.array(normal), shape[2], shape[3]), colour)


def make(job, folder):
    solid = import_step(str(folder / job["outputs"]["model"])).solids()[0]
    out, _, got = solve(job, solid, folder)
    (folder / "strength.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    with open(folder / "strength.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["What", "Value", "Unit", "x mm", "y mm", "z mm"])
        w.writerow(["Highest stress (von Mises)" + (", at a sharp inner edge: not a result" if out["at_sharp_edge"] else "" if out["settled"] else ", not steady: not a result"), f"{out['peak_mpa']:.1f}", "MPa", *out["at_mm"]])
        w.writerow(["Yield strength", f"{out['yield_mpa']:g}", "MPa", "", "", ""])
        w.writerow(["Safety against yield", f"{out['safety']:.2f}", "", "", "", ""])
        w.writerow(["Largest movement", f"{out['move_mm']:.4f}", "mm", *out["moves_at_mm"]])
        for h in out["held"]:
            for k, c in enumerate("xyz"):
                w.writerow([f"Support {h['faces']}, force along {c}", f"{h['force_n'][k]:.1f}", "N", "", "", ""])
    (folder / "preview_strength.png").write_bytes(picture(solid, got, out))
    return out
