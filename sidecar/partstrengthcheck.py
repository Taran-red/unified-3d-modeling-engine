"""Is the strength of a part worked out right? With means the maker doesn't have: the faces are found again from the file's own surfaces, the stress on planes cut
through the part is added up and must carry every load beyond the cut, and the way the part is pulled out of shape must fit the stress by Hooke's law."""
import json
import math

import numpy as np
import shapely
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from partstrength import G, SETTLED, far, question, run, surface

CUTS, ACROSS = 3, 60      # planes tried along each axis; points across a cut
CARRY = 0.05              # of the force and moment a cut has to carry
HOOKE = 0.03              # of the stress, as a mean over the points
AGREE = 0.02              # movement and forces, reported and found again
PEAK = 0.08               # the peak, found again with cells of another size
FREE = 0.12               # of the peak: what may pull on a surface that nothing touches
OTHER = 13.7              # this check's own cells, not the maker's
BALANCE = 0.005


def _faces(job, solid, want):
    """The maker asks the CAD kernel's face for its kind; here the surface under it is read, with its own axis and radius."""
    out = []
    hole = next((f for f in job["features"] if f["name"] == want.get("hole")), None)
    for i, f in enumerate(solid.faces()):
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() == GeomAbs_Plane and not ("hole" in want or "circle_mm" in want):
            (axis, at), = want.items()
            p, n = s.Plane().Location(), s.Plane().Axis().Direction()
            k = "xyz".index(axis)
            if abs([n.X(), n.Y(), n.Z()][k]) > 1 - 1e-9 and abs([p.X(), p.Y(), p.Z()][k] - at) < 1e-5:
                out.append(i)
        elif s.GetType() == GeomAbs_Cylinder and ("hole" in want or "circle_mm" in want):
            c = s.Cylinder()
            if abs(2 * c.Radius() - (hole["diameter_mm"] if hole else want["circle_mm"])) > 1e-4:
                continue
            if hole:
                p, n = c.Axis().Location(), c.Axis().Direction()
                p, n = np.array([p.X(), p.Y(), p.Z()]), np.array([n.X(), n.Y(), n.Z()])
                flat = ["xyz".index(q) for q in hole["on"]]
                if np.abs(n[flat]).max() > 1e-6 or np.hypot(*(_places(hole) - p[flat]).T).min() > 1e-4:
                    continue
            out.append(i)
    return out


def _places(f):
    if "ring" in f:
        r = f["ring"]
        a = np.radians(r.get("start_deg", 0)) + math.tau * np.arange(int(r["count"])) / int(r["count"])
        return np.array(r.get("at_mm", (0, 0))) + r["diameter_mm"] / 2 * np.stack([np.cos(a), np.sin(a)], 1)
    if "grid" in f:
        g = f["grid"]
        n = [np.arange(int(c)) - (int(c) - 1) / 2 for c in g["count"]]
        return (np.stack(np.meshgrid(*n), -1).reshape(-1, 2) * g["step_mm"]) + np.array(g.get("at_mm", (0, 0)))
    return np.array(f["at_mm"], float)


def section(tris, k, at):
    """The part's outline where the plane axis k = at cuts it, as an area in the other two axes."""
    u, v = (k + 1) % 3, (k + 2) % 3
    d = tris[:, :, k] - at
    d[np.abs(d) < 1e-9] = 1e-9
    lines = []
    for t, q in zip(tris[(d.min(1) < 0) & (d.max(1) > 0)], d[(d.min(1) < 0) & (d.max(1) > 0)]):
        ends = [t[i] + (t[j] - t[i]) * q[i] / (q[i] - q[j]) for i, j in ((0, 1), (1, 2), (2, 0)) if q[i] * q[j] < 0]
        if len(ends) == 2:
            lines.append([tuple(np.round(e[[u, v]], 7)) for e in ends])
    rings = sorted(shapely.polygonize([shapely.LineString(q) for q in lines]).geoms, key=lambda p: -p.area) if lines else []
    whole = shapely.Polygon()
    for p in rings:  # a ring within another is a hole in it
        whole = whole.symmetric_difference(shapely.Polygon(p.exterior))
    return whole


def _at_sharp_edge(solid, at, reach):
    """Asks the solid itself: across an inner edge there is material on both sides."""
    from build123d import Vertex
    spot = Vertex(*at)
    for e in solid.edges():
        if e.distance_to(spot) > reach:
            continue
        sides = [f for f in solid.faces() if any(e.is_same(q) for q in f.edges())]
        if len(sides) != 2:
            continue
        mid = e.position_at(0.5)
        a, b = (np.array(tuple(f.normal_at(mid))) for f in sides)
        if a @ b < math.cos(math.radians(20)):
            way = (a - b) / np.linalg.norm(a - b)
            if all(solid.is_inside(tuple(np.array(tuple(mid)) + w * 1e-3 * way), 1e-6) for w in (1, -1)):
                return True
    return False


def _loads(job, tris, face, loads):
    """[(place, force)] of every loaded triangle, from the job."""
    where, what = [], []
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]) / 2
    area = np.linalg.norm(n, axis=1)
    for q, which in zip(job["strength"]["loads"], loads):
        on = np.isin(face, which)
        where.append(tris[on].mean(1))
        what.append(np.outer(area[on] / area[on].sum(), q["force_n"]) if "force_n" in q else -q["pressure_mpa"] * n[on])
    return (np.concatenate(where), np.concatenate(what)) if where else (np.zeros((0, 3)), np.zeros((0, 3)))


def check(job, solid, folder):
    """{"strength": ..., "strength_answer": ...}: (problems, more) of each."""
    s, said = job["strength"], json.loads((folder / "strength.json").read_text(encoding="utf-8"))
    wrong, m = [], s["material"]
    faces = {k: [_faces(job, solid, q["faces"]) for q in s[k]] for k in ("held", "loads")}
    if not all(w for k in faces.values() for w in k):
        return {"strength_answer": (["a held or loaded face isn't in the file"], {}), "strength": ([], {})}
    mesh = surface(solid)
    face, tris = np.array([i for i, _ in mesh]), np.array([t for _, t in mesh])
    areas = [f.area for f in solid.faces()]
    held = [i for w in faces["held"] for i in w]
    at, force = _loads(job, tris, face, faces["loads"])
    density = job["part"].get("material", {}).get("density_kg_m3", 0) * 1e-9 * G if s.get("own_weight") else 0.0
    lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)

    # planes that no held face crosses, so that it is clear on which side its force acts
    cuts, points = [], []
    for k in range(3):
        for part in np.linspace(0.08, 0.92, 43)[np.argsort(np.abs(np.linspace(0.08, 0.92, 43)[:, None] - np.array([0.5, 0.3, 0.7])[None]).min(1))]:
            if sum(c["k"] == k for c in cuts) == CUTS:
                break
            x = lo[k] + part * (hi[k] - lo[k])
            spans = [(tris[face == i][:, :, k].min(), tris[face == i][:, :, k].max()) for i in {*held, *(i for w in faces["loads"] for i in w)}]
            if any(a - 0.02 * (hi[k] - lo[k]) < x < b + 0.02 * (hi[k] - lo[k]) for a, b in spans) or any(c["k"] == k and abs(c["x"] - x) < 0.1 * (hi[k] - lo[k]) for c in cuts):
                continue
            shape = section(tris, k, x)
            if shape.is_empty:
                continue
            a, b, c, d = shape.bounds
            step = max(c - a, d - b) / ACROSS
            gu, gv = np.meshgrid(np.arange(a + step / 2, c, step), np.arange(b + step / 2, d, step))
            # each square counts with the part of it that is material, at the middle of that part
            shapely.prepare(shape)
            q = np.stack([gu.ravel(), gv.ravel()], 1)
            boxes = shapely.box(q[:, 0] - step / 2, q[:, 1] - step / 2, q[:, 0] + step / 2, q[:, 1] + step / 2)
            some = shapely.intersects(shape, boxes)
            bits = boxes[some]
            cut = ~shapely.contains(shape, bits)
            bits[cut] = shapely.intersection(bits[cut], shape)
            weigh, mid = shapely.area(bits), shapely.centroid(bits)
            keep = weigh > 1e-9 * step * step
            p = np.empty((keep.sum(), 3))
            p[:, k], p[:, (k + 1) % 3], p[:, (k + 2) % 3] = x, shapely.get_x(mid[keep]), shapely.get_y(mid[keep])
            cuts.append({"k": k, "x": x, "from": len(points), "to": len(points) + len(p), "area": weigh[keep]})
            points += list(p)
    # pairs of points a hair apart, for the shape the part is pulled into
    rng = np.random.default_rng(3)
    inner = np.array(points)[rng.permutation(len(points))[:150]] if points else np.zeros((0, 3))
    cell = solid.volume ** (1 / 3) / OTHER
    hair = cell * 0.05  # within a cell the movement is quadratic, so this difference is exact
    around = [p + w * hair * np.eye(3)[k] for p in inner for k in range(3) for w in (1, -1)]
    got = run([*question(job, mesh, faces, areas, cell, [*points, *inner, *around]), f"closer {said['clear_mm']:.9g}", "look " + " ".join(map(str, said["at_mm"]))], folder, "strength-check")

    total, turn = force.sum(0) if len(force) else np.zeros(3), np.cross(at, force).sum(0) if len(force) else np.zeros(3)
    volume, middle = solid.volume, np.array(tuple(solid.center()))
    weight = np.array([0, 0, -density * volume])
    total, turn = total + weight, turn + np.cross(middle, weight)
    scale = max(np.abs(force).sum() + np.linalg.norm(weight), 1e-9)
    given = np.array([f for _, f, _ in got["held"]]).sum(0)
    if np.linalg.norm(given + total) > BALANCE * scale:
        wrong.append(f"the supports give {np.round(given, 1).tolist()} N, the loads of the job are {np.round(total, 1).tolist()} N")
    own = {i: f for i, f, _ in got["held"]}
    for h, w, r in zip(s["held"], faces["held"], said["held"]):
        if np.linalg.norm(np.sum([own[i] for i in w], 0) - r["force_n"]) > AGREE * scale:
            wrong.append(f"{r['faces']}: the report says it gives {np.round(r['force_n'], 1).tolist()} N, found {np.round(np.sum([own[i] for i in w], 0), 1).tolist()} N")

    worst = 0.0
    for c in cuts:
        k, x = c["k"], c["x"]
        rows = [got["probes"][i] for i in range(c["from"], c["to"])]
        p, area = np.array(points[c["from"]:c["to"]]), c["area"]
        there = np.array([r is not None for r in rows])
        t = np.array([[r["s"][{(0, 0): 0, (1, 1): 1, (2, 2): 2, (0, 1): 3, (1, 0): 3, (1, 2): 4, (2, 1): 4, (0, 2): 5, (2, 0): 5}[(i, k)]] for i in range(3)] if r else [0, 0, 0] for r in rows])
        pull = t * area[:, None]
        o = (p * area[:, None]).sum(0) / area.sum()
        beyond = at[:, k] > x
        f, mo = force[beyond].sum(0), np.cross(at[beyond] - o, force[beyond]).sum(0)
        for i, r, tq in got["held"]:
            if tris[face == i][:, :, k].min() > x:
                f, mo = f + r, mo + np.array(tq) - np.cross(o, r)
        if density:  # the weight beyond the cut, slice by slice
            z = np.linspace(x, hi[k], 81)
            z = (z[1:] + z[:-1]) / 2
            for q in z:
                shape = section(tris, k, q)
                if not shape.is_empty:
                    w = np.array([0, 0, -density * shape.area * (hi[k] - x) / 80])
                    c0 = np.empty(3)
                    c0[k], c0[(k + 1) % 3], c0[(k + 2) % 3] = q, shape.centroid.x, shape.centroid.y
                    f, mo = f + w, mo + np.cross(c0 - o, w)
        # stress on the cut pulls the far side back: together with the loads there it must come to nothing
        size = math.sqrt(area.sum())
        df, dm = np.linalg.norm(pull.sum(0) - f), np.linalg.norm(np.cross(p - o, pull).sum(0) - mo)
        carried = max(np.linalg.norm(f), np.linalg.norm(mo) / size, 0.02 * scale)
        off = max(df / carried, dm / size / carried)
        worst = max(worst, off)
        if off > CARRY or not there.any():
            wrong.append(f"the stress over the cut at {'xyz'[k]} = {x:.1f} carries {np.round(pull.sum(0), 1).tolist()} N, the loads beyond it are {np.round(f, 1).tolist()} N "
                         f"(moment {np.linalg.norm(dm):.0f} N mm apart)")

    base = len(points)
    lam, mu = m["e_mpa"] * m["poisson"] / (1 + m["poisson"]) / (1 - 2 * m["poisson"]), m["e_mpa"] / 2 / (1 + m["poisson"])
    apart, size = [], []
    for n in range(len(inner)):
        here, near = got["probes"][base + n], got["probes"][base + len(inner) + 6 * n:base + len(inner) + 6 * n + 6]
        if here is None or any(r is None for r in near):
            continue
        slope = np.array([(np.array(near[2 * k]["u"]) - near[2 * k + 1]["u"]) / (2 * hair) for k in range(3)])
        strain = (slope + slope.T) / 2
        t = lam * np.trace(strain) * np.eye(3) + 2 * mu * strain
        apart.append(np.abs(np.array([t[0, 0], t[1, 1], t[2, 2], t[0, 1], t[1, 2], t[2, 0]]) - here["s"]).max())
        size.append(here["vm"])
    if apart and np.median(apart) > HOOKE * max(np.median(size), 1e-9):
        wrong.append(f"the movement and the stress don't fit the material: {np.median(apart):.3g} MPa apart where the stress is {np.median(size):.3g} MPa")

    skin = np.array([r["at"] for r in got["skin"]])
    judged = far(skin, tris[np.isin(face, held)], said["clear_mm"])
    looks = [q[-1] for q in got["closer"] if far(np.array([q[-1]["at"]]), tris[np.isin(face, held)], said["clear_mm"])[0]]
    if not judged.any() or not looks:
        return {"strength_answer": (["every place lies next to a held face"], {}), "strength": ([], {})}
    corner = _at_sharp_edge(solid, said["at_mm"], said["cells_mm"][-1])
    top = max(looks, key=lambda q: q["vm"])
    peak, move = top["vm"], float(np.linalg.norm([r["u"] for r in got["skin"]], axis=1).max())
    if not corner and abs(peak / said["peak_mpa"] - 1) > PEAK:
        wrong.append(f"the highest stress is {peak:.1f} MPa, the report says {said['peak_mpa']:.1f}")
    # nothing pulls on a surface that carries no load and isn't held
    if top["face"] not in {*held, *(i for w in faces["loads"] for i in w)} and not corner:
        n = np.array(tuple(solid.faces()[top["face"]].normal_at(tuple(top["at"]))))
        xx, yy, zz, xy, yz, zx = top["s"]
        pull = np.linalg.norm(np.array([[xx, xy, zx], [xy, yy, yz], [zx, yz, zz]]) @ n)
        if pull > FREE * peak:
            wrong.append(f"at the highest stress {pull:.1f} MPa pull on a surface that nothing touches")
    if abs(move / said["move_mm"] - 1) > AGREE:
        wrong.append(f"the largest movement is {move:.4g} mm, the report says {said['move_mm']:.4g}")
    if said["clear_mm"] > 1.001 * volume ** (1 / 3) / 9:
        wrong.append("the report leaves out more next to the held faces than it may")
    steady = len(said["peaks_mpa"]) > 1 and abs(said["peaks_mpa"][-1] / said["peaks_mpa"][-2] - 1) <= SETTLED and abs(said["peaks_mpa"][-1] / said["peak_mpa"] - 1) < 1e-6
    if said["settled"] != steady:
        wrong.append("the report says the peak settled; its own figures don't" if said["settled"] else "the report's figures settled, it says they didn't")

    if corner != said["at_sharp_edge"]:
        wrong.append("the highest stress is at a sharp inner edge, the report doesn't say so" if corner else "the report speaks of a sharp inner edge where there is none")

    weak, need = [], s.get("safety", 1.5)
    where = ", ".join(f"{x:.1f}" for x in said["at_mm"])
    if corner:
        weak.append(f"the highest stress is at a sharp inner edge, at [{where}], where it has no limit: {peak:.0f} MPa is only what this grid makes of it. Round the edge with a fillet, as it will be made")
    elif not steady:
        weak.append(f"the highest stress doesn't settle as the grid gets finer ({', '.join(f'{x:.0f}' for x in said['peaks_mpa'])} MPa) at [{where}]: a small radius needs a larger one, or a program "
                    "with a finer mesh")
    elif m["yield_mpa"] / peak < need:
        weak.append(f"safety {m['yield_mpa'] / peak:.2f} against yield, {need:g} is needed: {peak:.1f} MPa at [{where}]")
    if "most_move_mm" in s and move > s["most_move_mm"]:
        weak.append(f"it moves {move:.3g} mm, {s['most_move_mm']:g} mm is allowed")
    facts = {k: said[k] for k in ("peak_mpa", "at_mm", "safety", "move_mm", "peaks_mpa", "next_to_held_mpa", "clear_mm", "at_sharp_edge", "held")}
    more = {"cuts": len(cuts), "worst_cut": round(worst, 4), "points": len(apart)}
    if not cuts:
        more["not_checked"] = "no plane passes clear of the held and loaded faces, so the stress wasn't added up over a cut"
    return {"strength_answer": (wrong, more), "strength": (weak, facts)}
