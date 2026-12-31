"""Make a welded frame with the CAD kernel: every kind of piece once, cut at both ends, and every bar and plate as a copy of it at its place in one STEP file.

Usage: python -I make_frame.py <folder>   reads job.json (unified_3d_modeling_engine.framejob.prepare); writes the STEP file, the drawing if asked for, and native.json.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path

from build123d import Circle, Keep, Location, Plane, Polygon, Pos, Rectangle, RectangleRounded, Solid, extrude, fillet, split  # noqa: E402

import make_assembly  # noqa: E402

SPARE = 5.0  # mm longer than needed at each end before it is cut


def outline(s):
    """The section as a flat shape, its middle at 0, 0."""
    w, d, t = s["width"], s["depth"], s.get("wall", 0)

    def rounded(a, b, r):
        return Circle(a / 2) if r >= max(a, b) / 2 - 1e-6 else RectangleRounded(a, b, min(r, min(a, b) / 2 - 1e-6)) if r > 1e-6 else Rectangle(a, b)
    if s["shape"] == "box":
        return rounded(w, d, s["corner"]) - rounded(w - 2 * t, d - 2 * t, max(s["corner"] - t, 0))
    if s["shape"] == "pipe":
        return Circle(w / 2) - Circle(w / 2 - t)
    if s["shape"] == "circle":
        return Circle(w / 2)
    if s["shape"] == "angle":
        return Polygon((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, t - d / 2), (t - w / 2, t - d / 2), (t - w / 2, d / 2), (-w / 2, d / 2), align=None)
    if s["shape"] == "i":
        shape = Rectangle(w, d) - Pos((w + s["web"]) / 4, 0) * Rectangle((w - s["web"]) / 2, d - 2 * s["flange"]) - Pos(-(w + s["web"]) / 4, 0) * Rectangle((w - s["web"]) / 2, d - 2 * s["flange"])
        if s["radius"]:
            shape = fillet([v for v in shape.vertices() if abs(abs(v.X) - s["web"] / 2) < 1e-6 and abs(abs(v.Y) - d / 2 + s["flange"]) < 1e-6], s["radius"])
        return shape
    return Rectangle(w, d)


def one_solid(shape, what):
    solids = shape.solids()
    if len(solids) != 1:
        raise ValueError(f"{what}: {len(solids)} pieces come out of it instead of one")
    return Solid(solids[0].wrapped)


def cut_bar(m, s, axes, start):
    """The bar in its own axes: x across, y in its depth, z along it, z = 0 where the job starts it."""
    cuts = [(axes.T @ (np.array(c["at"]) - start), axes.T @ np.array(c["into"])) for c in m["cuts"]]
    half = math.hypot(s["width"], s["depth"]) / 2
    room = [half * math.hypot(n[0], n[1]) / abs(n[2]) + SPARE for _, n in cuts]
    low, high = cuts[0][0][2] - room[0], cuts[1][0][2] + room[1]
    body = Pos(0, 0, low) * extrude(outline(s), high - low)
    for at, n in cuts:
        body = split(body, Plane(origin=tuple(at), z_dir=tuple(n)), keep=Keep.TOP)
    return one_solid(body, m["name"])


def plate(p):
    """The plate in its own axes: z the way it faces, 0 at the side that touches the frame."""
    body = extrude(Polygon(*[tuple(q) for q in p["outline_mm"]], align=None), p["thickness_mm"])
    if body.bounding_box().min.Z < -1e-6:  # an outline given clockwise faces down
        body = Pos(0, 0, p["thickness_mm"]) * body
    for h in p.get("holes", []):
        body -= Pos(*h["at_mm"], -1) * extrude(Circle(h["diameter_mm"] / 2), p["thickness_mm"] + 2)
    return one_solid(body, p["name"])


def put(job, folder):
    job["parts"] = {p["part"]: job["parts"][p["part"]] for p in job["pieces"]}  # the stored job has them by name; the drawing counts them in this order
    members, plates = {m["name"]: m for m in job["members"]}, {p["name"]: p for p in job.get("plates", [])}
    where, parts = {i["name"]: i for i in job["items"]}, {}
    for piece in job["pieces"]:
        first = where[piece["first"]]
        if piece["kind"] == "bar":
            m = members[piece["first"]]
            shape = cut_bar(m, job["sections"][m["profile"]], np.array(first["turn"]), np.array(first["move"]))
        else:
            shape = plate(plates[piece["first"]])
        parts[piece["mark"]] = make_assembly.Part(piece["part"], shape)
    items = [make_assembly.Item(i["name"], parts[i["mark"]].name, parts[i["mark"]], np.array(i["turn"]), np.array(i["move"])) for i in job["items"]]
    make_assembly.write(job["assembly"]["name"], items, folder / job["outputs"]["model"])
    if job["outputs"].get("glb") or job["outputs"].get("3mf"):
        import threemf
        threemf.out(folder, job["outputs"], {i.name: (i.of, i.part.shape.moved(Location(i.place()))) for i in items})
    return make_assembly.draw(job, folder, items, {p.name: p for p in parts.values()}) if job["outputs"].get("drawing") else {}


def main(folder):
    try:
        out = {"status": "PASS", "stage": "complete", **put(json.loads((folder / "job.json").read_text(encoding="utf-8")), folder)}
    except ValueError as exc:
        out = {"status": "ERROR", "stage": "pieces", "error": str(exc)}
    (folder / "native.json").write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
