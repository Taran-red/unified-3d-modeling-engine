"""Make one bent sheet metal part with the CAD kernel and its flat pattern for the cutting machine, from a job in plain numbers (unified_3d_modeling_engine.sheetjob.prepare).

Usage: python -I make_sheet.py <folder>   reads <folder>/job.json; writes the STEP file, <model>-flat.dxf, bends.csv and native.json.
"""
import csv
import json
import math
import sys
from pathlib import Path

import ezdxf
import ezdxf.path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path

from build123d import Axis, Edge, Face, Solid, Vector, Wire, export_step  # noqa: E402
from make_part import single, spots, steps  # noqa: E402

APART = 0.05  # mm that panels which don't share a bend must stay clear of each other
LAYERS = {"CUT": 7, "BEND UP": 3, "BEND DOWN": 1}


class Frame:
    """Where a panel is: its corner, its u and v, and the upper side of the sheet; the metal goes from 0 to the thickness along `top`."""

    def __init__(self, at, along, away, top):
        self.at, self.along, self.away, self.top = (np.asarray(x, float) for x in (at, along, away, top))

    def point(self, u, v, n=0.0):
        return self.at + self.along * u + self.away * v + self.top * n

    def bent(self, wall, t):
        """The frame of a wall on this panel. The outside corner is on the lower side for a bend up, on the upper for one down."""
        e, a, up = wall["edge_mm"], math.radians(wall["angle_deg"]), wall["turn"] == "up"
        way = lambda d: self.along * d[0] + self.away * d[1]  # noqa: E731
        m, turn = way(e["away"]), 1 if up else -1
        away, top = m * math.cos(a) + self.top * (turn * math.sin(a)), self.top * math.cos(a) - m * (turn * math.sin(a))
        corner = self.point(*e["origin"], 0 if up else t)
        return Frame(corner - top * (0 if up else t), way(e["along"]), away, top)


def frames(job):
    out = {}
    for p in job["panels"]:
        out[p["name"]] = out[p["on"]].bent(p, job["sheet"]["thickness_mm"]) if "on" in p else Frame((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))
    return out


def outline(shape, at, put):
    """A cut's outline as edges, its points put where put(u, v) says."""
    a = math.radians(shape.get("turn_deg", 0))
    place = lambda p: put(at[0] + p[0] * math.cos(a) - p[1] * math.sin(a), at[1] + p[0] * math.sin(a) + p[1] * math.cos(a))  # noqa: E731
    out, first, here = [], None, None
    for p in steps(shape):
        bent = isinstance(p[0], tuple)
        to = p[1] if bent else p
        if here is None:
            first = here = to
            continue
        if bent:
            out.append((place(here), place(p[0]), place(to)))
        elif math.dist(here, to) > 1e-9:
            out.append((place(here), place(to)))
        here = to
    if math.dist(here, first) > 1e-9:
        out.append((place(here), place(first)))
    return out


def _wire(line):
    return Wire([Edge.make_line(*(Vector(*q) for q in s)) if len(s) == 2 else Edge.make_three_point_arc(*(Vector(*q) for q in s)) for s in line])


def flat_piece(p, frame, t):
    ring = [frame.point(*c) for c in p["core_mm"]]
    holes = [_wire(outline(s, at, frame.point)) for s in p.get("cuts", []) for at in spots(s)]
    return Solid.extrude(Face(_wire(list(zip(ring, ring[1:] + ring[:1]))), holes), Vector(*(frame.top * t)))


def bend_piece(p, parent, t):
    """The metal of a bend: its section where it begins, turned about the axis."""
    e, up, r = p["edge_mm"], p["turn"] == "up", p["bend_mm"]
    foot = lambda s, n: parent.point(*(o + a * s - m * p["setback_mm"] for o, a, m in zip(e["origin"], e["along"], e["away"])), n)  # noqa: E731
    ring = [foot(p["from_mm"], 0), foot(p["to_mm"], 0), foot(p["to_mm"], t), foot(p["from_mm"], t)]
    along, away = (parent.along * d[0] + parent.away * d[1] for d in (e["along"], e["away"]))
    axis = np.cross(away, parent.top * (1 if up else -1))
    return Solid.revolve(Face(_wire(list(zip(ring, ring[1:] + ring[:1])))), p["angle_deg"], Axis(Vector(*foot(p["from_mm"], t + r if up else -r)), Vector(*axis)))


def solid(job):
    t, at = job["sheet"]["thickness_mm"], frames(job)
    flats = {p["name"]: flat_piece(p, at[p["name"]], t) for p in job["panels"]}
    bends = {p["name"]: bend_piece(p, at[p["on"]], t) for p in job["panels"] if "on" in p}
    names = list(flats)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if flats[a].distance_to(flats[b]) < APART:
                raise ValueError(f"{a} and {b} touch or run into each other when the part is bent: make one shorter, or bend it less")
    for a, bend in bends.items():
        own = (a, next(p["on"] for p in job["panels"] if p["name"] == a))
        for b in names:
            if b not in own and bend.distance_to(flats[b]) < APART:
                raise ValueError(f"the bend of {a} runs into {b}: move them apart")
    pieces = [*flats.values(), *bends.values()]
    body = pieces[0].fuse(*pieces[1:]) if len(pieces) > 1 else pieces[0]
    whole = single(body)
    if len(whole.solids()) != 1 or not whole.is_valid or abs(whole.volume - sum(p.volume for p in pieces)) > 1e-6 * whole.volume:
        raise ValueError("two bends run into each other, or the kernel made a solid that isn't sound: move the bends apart, or give their walls from_mm and to_mm")
    return whole


def _ring(m, line, layer):
    """One closed line of straight pieces and arcs; a full circle as a circle."""
    if len(line) == 2 and all(len(s) == 3 for s in line):
        a, b = np.array(line[0][0]), np.array(line[0][2])
        m.add_circle((a + b) / 2, float(np.linalg.norm(a - b) / 2), dxfattribs={"layer": layer})
        return
    points = []
    for s in line:
        bulge = 0.0
        if len(s) == 3:
            a, b, c = (np.array(q) for q in s)
            half = (c - a) / 2
            up = (a + half - b) @ np.array([-half[1], half[0]])
            rise = abs((b - a - half) @ np.array([-half[1], half[0]])) / np.linalg.norm(half)
            bulge = math.copysign(rise / np.linalg.norm(half), up)
        points.append((*s[0], bulge))
    m.add_lwpolyline(points, format="xyb", close=True, dxfattribs={"layer": layer})


def flat_pattern(job, path):
    import shapely
    doc = ezdxf.new("R2010", units=4)
    for name, colour in LAYERS.items():
        doc.layers.add(name, color=colour, linetype="Continuous")
    m, areas, bends = doc.modelspace(), [], []
    for p in job["panels"]:
        f = p["flat"]
        put = lambda u, v, f=f: tuple(f["at"][i] + f["along"][i] * u + f["away"][i] * v for i in (0, 1))  # noqa: E731
        areas.append([put(*c) for c in p["core_mm"]])
        if "on" in p:
            a, b, end, start = p["from_mm"], p["to_mm"], p["setback_mm"], p["setback_mm"] - p["allowance_mm"]
            areas.append([put(a, start), put(b, start), put(b, end), put(a, end)])
            bends.append((put(a, (start + end) / 2), put(b, (start + end) / 2), p))
        for s in p.get("cuts", []):
            for at in spots(s):
                _ring(m, outline(s, at, put), "CUT")
    whole = shapely.unary_union([shapely.set_precision(shapely.Polygon(a), 1e-6) for a in areas], grid_size=1e-6)
    if whole.geom_type != "Polygon" or whole.interiors:
        raise ValueError("the flat pattern isn't one piece with one outline: two walls meet on the flat sheet; make one shorter")
    ring = list(shapely.Polygon(whole.exterior).simplify(1e-5).exterior.coords)[:-1]
    ring = [c for a, c, b in zip([ring[-1], *ring], ring, [*ring[1:], ring[0]]) if abs((c[0] - a[0]) * (b[1] - c[1]) - (c[1] - a[1]) * (b[0] - c[0])) > 1e-5 * math.dist(a, b)]
    m.add_lwpolyline(ring, close=True, dxfattribs={"layer": "CUT"})
    for a, b, p in bends:
        m.add_line(a, b, dxfattribs={"layer": f"BEND {p['turn'].upper()}"})
    doc.saveas(path)
    return [np.array([tuple(q)[:2] for q in ezdxf.path.make_path(e).flattening(0.01)]) for e in m if e.dxf.layer == "CUT"], bends


def bend_list(job, path):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["Bend", "Panel", "On", "Turn", "Angle deg", "Inside radius mm", "Length mm", "Bend allowance mm", "Bend deduction mm"])
        for n, p in enumerate((p for p in job["panels"] if "on" in p), 1):
            w.writerow([n, p["name"], p["on"], p["turn"], *(f"{round(x, 3):g}" for x in (p["angle_deg"], p["bend_mm"], p["to_mm"] - p["from_mm"], p["allowance_mm"], 2 * p["setback_mm"] - p["allowance_mm"]))])


def main(folder):
    try:
        job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        body, model = solid(job), folder / job["outputs"]["model"]
        body.label = job["part"]["name"]
        export_step(body, str(model))
        file = folder / f"{model.stem}-flat.dxf"
        loops, bends = flat_pattern(job, file)
        bend_list(job, folder / "bends.csv")
        out = {"status": "PASS", "stage": "complete"}
        if job["outputs"].get("drawing"):
            import bentsheet  # here: only jobs with a drawing need it
            density = (job["part"].get("material") or {}).get("density_kg_m3")
            svg, out["drawings"] = bentsheet.sheet(body, job, loops, bends, file.name, body.volume * density * 1e-9 if density else None)
            (folder / "drawing-part.svg").write_text(svg, encoding="utf-8")
    except ValueError as exc:
        out = {"status": "ERROR", "stage": "sheet", "error": str(exc)}
    (folder / "native.json").write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
