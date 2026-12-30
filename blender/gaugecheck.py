"""Measures a gauge or transmitter on a pipe in the finished model: does it touch its pipe in the right place, is there metal where its coupling, root valve,
stem and case belong, and none where there should be none. Shares nothing with gauges.py. All in mm."""
import numpy as np

WITH_VALVE = {"pressure_gauge": True, "pressure_transmitter": True, "thermometer": False, "temperature_transmitter": False}
ASLANT = np.array([0.4817, 0.5933, 0.6449])


def inside(verts, faces, points):
    """Which points are in metal: signed crossings of a slanting line, so that solids that overlap count as one."""
    way = ASLANT / np.linalg.norm(ASLANT)
    a, b, c = (verts[faces[:, k]] for k in range(3))
    e, g = b - a, c - a
    p = np.cross(way, g)
    det = np.einsum("ij,ij->i", e, p)
    ok = np.abs(det) > 1e-9
    a, e, g, p, det = a[ok], e[ok], g[ok], p[ok], det[ok]
    out = []
    for q in np.atleast_2d(points):
        t = q - a
        u = np.einsum("ij,ij->i", t, p) / det
        r = np.cross(t, e)
        v, far = r @ way / det, np.einsum("ij,ij->i", g, r) / det
        hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (far > 0)
        out.append(int(-np.sign(det[hit]).sum()) > 0)
    return np.array(out)


def measure(verts, faces, kind, od, at, way, facing, case=None, reach=None, front=None):
    """{"problems", "reach_mm", "case_mm"}. at: on the middle of the pipe; way: along the pipe; facing: out of it."""
    verts, at, way, up = np.asarray(verts, float), np.asarray(at, float), np.asarray(way, float), np.asarray(facing, float)
    valve, case = WITH_VALVE[kind], 100.0 if case is None else float(case)
    reach = od / 2 + (130.0 if valve else 80.0) + case / 2 if reach is None else float(reach)
    if front is None:
        front = np.cross(way, up) if abs(up[2]) > 0.9 else np.cross(up, [0, 0, 1.0])
    front = np.asarray(front, float) / np.linalg.norm(front)
    third, rel, out = np.cross(up, front), verts - at, []
    high = rel @ up
    spot = lambda u, a=0.0, b=0.0: at + up * u + front * a + third * b  # noqa: E731
    ring = lambda u, r: [spot(u, r * np.cos(t), r * np.sin(t)) for t in np.arange(8) * np.pi / 4 + 0.2]  # noqa: E731
    metal = lambda pts: inside(verts, faces, np.array(pts))  # noqa: E731
    if abs(high.min() - od / 2) > 1:
        out.append(f"doesn't touch the outside of its pipe: it starts {high.min():.0f} mm from the pipe's middle, not {od / 2:.0f}")
    foot = rel[high < high.min() + 1]
    off = foot.mean(axis=0) - up * (foot.mean(axis=0) @ up)
    if np.linalg.norm(off) > 1:
        out.append(f"its coupling isn't on the pipe's middle at the place asked: {np.linalg.norm(off):.0f} mm off")
    if not metal(ring(od / 2 + 15, 14)).all() or metal(ring(od / 2 + 15, 24)).any():
        out.append("has no coupling of about 36 mm on the pipe")
    neck = np.linspace(od / 2 + 31, reach - case / 2 - 2, 12)
    if not metal([spot(u) for u in neck]).all():
        out.append("its stem doesn't run from the coupling to the case")
    body = [u for u in np.arange(od / 2 + 32, reach - case / 2 - 2, 4.0) if metal(ring(u, 18)).all() and not metal(ring(u, 30)).any()]  # 30: the case is wider than any root valve
    if valve and (len(body) < 10 or max(body) - min(body) > 60):
        out.append("has no root valve between coupling and case")
    elif not valve and body:
        out.append("has a root valve, and a temperature is measured without one")
    disc = lambda r: [spot(reach + r * np.cos(t), 0.0, r * np.sin(t)) for t in np.arange(12) * np.pi / 6 + 0.1]  # noqa: E731
    if not metal(disc(case / 2 - 3)).all() or metal([p for p, t in zip(disc(case / 2 + 3), np.arange(12)) if t not in (5, 6)]).any():
        out.append(f"has no case of {case:g} mm with its middle {reach:g} mm from the pipe's")
    if high.max() > reach + case / 2 + 1:
        out.append(f"reaches {high.max():.0f} mm from the pipe's middle, not {reach + case / 2:.0f}")
    return {"problems": out, "reach_mm": round(reach), "case_mm": round(case)}
