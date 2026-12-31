"""Check a bent sheet metal part against its job: the STEP solid, the flat pattern in the DXF and the bend list. It folds the sheet by its own reckoning (each wall lies flat
where its bend begins and is turned about the bend's axis) and shares no code with the maker.

Usage: python -I check_sheet.py <folder>   reads job.json, native.json and the made files; writes evidence.json and preview.png.
"""
import csv
import json
import math
import sys
from pathlib import Path

import ezdxf
import ezdxf.path
import numpy as np
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path

import partpicture  # noqa: E402
import partpoints as pp  # noqa: E402
from build123d import CenterOf, import_step  # noqa: E402
from check_part import Solid, meshes  # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.GeomAbs import GeomAbs_Cylinder  # noqa: E402

DEEP = 0.02  # mm: how far a surface may be from where it belongs
SAME = 0.01  # mm, for a size the user asked for
SEED, PAIRS, MOST = 20261231, 60, 12
EPS = 1e-6
SIDES = {"bottom": 0, "right": 1, "top": 2, "left": 3}


def turned(way, angle):
    """The matrix that turns about `way`."""
    x, y, z = way
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]], float)
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * k @ k


class Panel:
    """One flat piece: `turn` and `at` take (u, v, height in the sheet) to the bent part, `lay` and `flat` take (u, v) to the flat sheet."""

    def __init__(self, asked, parent, sheet):
        self.name, self.asked, self.parent, self.t = asked["name"], asked, parent, sheet["thickness_mm"]
        self.ring, self.cuts = np.array(asked["outline_mm"], float), asked.get("cuts", [])
        if parent is None:
            self.turn, self.at, self.lay, self.flat = np.eye(3), np.zeros(3), np.eye(2), np.zeros(2)
            return
        t, self.r, self.angle, self.up = self.t, asked["bend_mm"], math.radians(asked["angle_deg"]), asked["turn"] == "up"
        self.back = (self.r + t) * math.tan(self.angle / 2)
        k = sheet["k_factor"] if "k_factor" in sheet else min(1.0, 0.65 + 0.5 * math.log10(self.r / t)) / 2
        self.takes = self.angle * (self.r + k * t)
        self.lo, self.hi = asked["from_mm"], asked["to_mm"]
        # the edge it stands on: `along` it and `away` from the parent, both in the parent's u and v
        n = SIDES[asked["edge"]] if isinstance(asked["edge"], str) else int(asked["edge"]) - 1
        a, b = parent.ring[n], parent.ring[(n + 1) % len(parent.ring)]
        if isinstance(asked["edge"], str):
            i = n % 2  # the parent's own coordinate runs along it
            self.along, self.start = np.eye(2)[i], np.where(np.arange(2) == i, 0, a)
        else:
            self.along, self.start = (b - a) / np.linalg.norm(b - a), a
        self.away = np.array([self.along[1], -self.along[0]])
        if (parent.ring.mean(0) - a) @ self.away > 0 and isinstance(asked["edge"], str) or not isinstance(asked["edge"], str) and not shapely.Polygon(parent.ring).exterior.is_ccw:
            self.away = -self.away
        # the edge's own axes in space, (along, away, up through the sheet), from where the bend begins
        self.basis = parent.turn @ np.column_stack([[*self.along, 0], [*self.away, 0], [0, 0, 1]])
        self.foot = parent.turn @ np.array([*(self.start - self.away * self.back), 0]) + parent.at
        self.high = t + self.r if self.up else -self.r  # the axis lies this high
        spin = turned((1, 0, 0), self.angle if self.up else -self.angle)
        self.turn = self.basis @ spin
        self.at = self.foot + self.basis @ (np.array([0, 0, self.high]) - spin @ np.array([0, self.back, self.high]))
        self.lay = parent.lay @ np.column_stack([self.along, self.away])
        self.flat = parent.lay @ (self.start + self.away * (self.takes - 2 * self.back)) + parent.flat

    def edge_band(self, a, b, deep):
        return shapely.Polygon([self.start + self.along * s - self.away * w for s, w in ((a, deep), (b, deep), (b, -EPS), (a, -EPS))])

    def close(self, walls):
        """Work out the flat metal: the outline without the bends and the notches beside them."""
        self.metal = shapely.Polygon(self.ring)
        if self.parent is not None:
            self.metal = self.metal.difference(shapely.box(self.lo - 1, -1, self.hi + 1, self.back))
        for w in walls:
            for a, b, deep in [(w.lo, w.hi, w.back), *w.asked.get("notches_mm", [])]:
                self.metal = self.metal.difference(w.edge_band(a, b, deep))
        self.metal = max(getattr(self.metal, "geoms", [self.metal]), key=lambda g: g.area)
        self.wide = self.metal.buffer(EPS)

    def has(self, q):
        """Which points (u, v) are metal?"""
        there = shapely.contains_xy(self.wide, q[:, 0], q[:, 1])
        for c in self.cuts:
            there &= ~pp.in_shape(c, q)
        return there

    def world(self, q, height):
        return np.column_stack([q, np.broadcast_to(height, len(q))]) @ self.turn.T + self.at

    def bend_points(self, s, turn, rho):
        """Points in the bend: along it, how far round (0 to 1), and how far from its axis."""
        a, way = np.asarray(turn) * self.angle, 1 if self.up else -1
        local = np.column_stack([s, rho * np.sin(a), self.high - way * rho * np.cos(a)])
        return local @ self.basis.T + self.foot


def inside(panels, p):
    out = np.zeros(len(p), bool)
    for f in panels:
        q = (p - f.at) @ f.turn
        level = (q[:, 2] > -EPS) & (q[:, 2] < f.t + EPS)
        out[level] |= f.has(q[level, :2])
        if f.parent is not None:
            s, w, n = ((p - f.foot) @ f.basis).T
            n = (f.high - n) * (1 if f.up else -1)
            rho, a = np.hypot(w, n), np.arctan2(w, n)
            out |= (s > f.lo - EPS) & (s < f.hi + EPS) & (rho > f.r - EPS) & (rho < f.r + f.t + EPS) & (a > -EPS) & (a < f.angle + EPS)
    return out


def on_flat(panels, p):
    out = np.zeros(len(p), bool)
    for f in panels:
        q = (p - f.flat) @ f.lay
        out |= f.has(q)
        if f.parent is not None:
            out |= (q[:, 0] > f.lo - EPS) & (q[:, 0] < f.hi + EPS) & (q[:, 1] < f.back + EPS) & (q[:, 1] > f.back - f.takes - EPS)
    return out


def where(panels, p):
    """The panel or bend a point is nearest to, in words."""
    best = min(((abs(q[2] - f.t / 2) + f.metal.distance(shapely.Point(q[:2])), f.name) for f in panels for q in [(p - f.at) @ f.turn]), key=lambda x: x[0])
    return best[1]


def tried(panels, rng):
    """Points either side of everything the job makes."""
    out = []
    for f in panels:
        lo, hi = f.ring.min(0), f.ring.max(0)
        groups = [lo + (hi - lo) * rng.uniform(-0.05, 1.05, (12 * PAIRS, 2))] + [pp._near_shape(c, at, 6 * PAIRS, rng) for c in f.cuts for at in pp.placed(c)]
        for g in groups:
            there = f.has(g)
            a, b = g[there], g[~there]
            if len(a) and len(b):
                a, b = pp.squeeze(f.has, a[rng.integers(0, len(a), PAIRS)], b[rng.integers(0, len(b), PAIRS)])
                apart = (b - a) / np.maximum(np.linalg.norm(b - a, axis=1), 1e-12)[:, None] * DEEP
                height = f.t * rng.uniform(0.05, 0.95, PAIRS)
                out += [f.world(a - apart, height), f.world(b + apart, height)]
        flat = groups[0][f.has(groups[0])][:PAIRS]
        out += [f.world(flat, h) for h in (-DEEP, DEEP, f.t - DEEP, f.t + DEEP)]
        if f.parent is not None:
            s, a, rho = f.lo + (f.hi - f.lo) * rng.uniform(0.002, 0.998, PAIRS), rng.uniform(0.02, 0.98, PAIRS), f.r + f.t * rng.uniform(0.05, 0.95, PAIRS)
            out += [f.bend_points(s, a, x) for x in (f.r - DEEP, f.r + DEEP, f.r + f.t - DEEP, f.r + f.t + DEEP)]
            out += [f.bend_points(np.full(PAIRS, x), a, rho) for x in (f.lo - DEEP, f.lo + DEEP, f.hi - DEEP, f.hi + DEEP)]
    return np.concatenate(out)


def compare(panels, solid, points):
    want, have = inside(panels, points), solid.has(points)
    out = {}
    for i in np.flatnonzero(want != have):
        out.setdefault((where(panels, points[i]), bool(want[i])), points[i])
    return [f"{n}: {'metal is missing' if w else 'there is metal that does not belong'} at x {p[0]:.2f}, y {p[1]:.2f}, z {p[2]:.2f}" for (n, w), p in out.items()]


def rounds(panels, solid):
    """Each bend's inner and outer round face: its radius, where its axis is, and that it goes all the way round."""
    have = []
    for face in solid.solid.faces():
        s = BRepAdaptor_Surface(face.wrapped)
        if s.GetType() == GeomAbs_Cylinder:
            c = s.Cylinder().Axis()
            have.append((s.Cylinder().Radius(), np.array([c.Location().X(), c.Location().Y(), c.Location().Z()]), np.array([c.Direction().X(), c.Direction().Y(), c.Direction().Z()]), face.area))

    def same(r, at, way, q):
        off = q[1] - at
        return abs(q[0] - r) < DEEP / 4 and np.linalg.norm(np.cross(way, q[2])) < 1e-5 and np.linalg.norm(off - way * (off @ way)) < DEEP / 4
    out, bends = [], [(f, r, f.foot + f.basis @ [0, 0, f.high], f.basis[:, 0]) for f in panels if f.parent is not None for r in (f.r, f.r + f.t)]
    for f, r, at, way in bends:
        area = sum(q[3] for q in have if same(r, at, way, q))
        want = sum(g.angle * g_r * (g.hi - g.lo) for g, g_r, g_at, g_way in bends if same(r, at, way, (g_r, g_at, g_way)))
        if abs(area - want) > 1e-3 * want:
            out.append(f"{f.name}: its bend has {area:.2f} mm2 of round face with a radius of {r:g} mm about its axis, it should have {want:.2f}")
    return out


def layout(panels):
    out = []
    for f in panels:
        core = shapely.Polygon(f.asked["core_mm"])
        if f.metal.symmetric_difference(core).area > 1e-3:
            out.append(f"{f.name}: its flat metal isn't its outline without the bends and notches")
        for w in (w for w in panels if w.parent is f):
            for s in (w.lo, w.hi):
                beside = shapely.Polygon([w.start + w.along * x - w.away * y for x, y in ((s - 0.9 * w.relief, 0), (s + 0.9 * w.relief, 0), (s + 0.9 * w.relief, 0.98 * w.back), (s - 0.9 * w.relief, 0.98 * w.back))])
                if f.metal.intersection(beside).area > 1e-3:
                    out.append(f"{w.name}: there is no notch beside its bend, so the metal of {f.name} would tear")
    return out


def flat(panels, file, rng):
    """(problems, {"flat_mm"}) of the flat pattern."""
    if not file.is_file():
        return [f"there is no {file.name}"], {}
    doc = ezdxf.readfile(file)
    problems, loops, lines = [] if doc.header.get("$INSUNITS") == 4 else ["the DXF doesn't say that it is in mm"], [], []
    for e in doc.modelspace():
        kind, layer = e.dxftype(), e.dxf.layer
        if layer == "CUT" and (kind == "CIRCLE" or kind == "LWPOLYLINE" and e.closed):
            loops.append(np.array([tuple(p)[:2] for p in ezdxf.path.make_path(e).flattening(0.001)]))
        elif kind == "LINE" and layer in ("BEND UP", "BEND DOWN"):
            lines.append((layer, np.array([e.dxf.start.x, e.dxf.start.y]), np.array([e.dxf.end.x, e.dxf.end.y])))
        else:
            problems.append(f"the DXF holds a {kind} on layer {layer!r}: only closed cuts and bend lines belong there")
    wanted = 1 + sum(len(pp.placed(c)) for f in panels for c in f.cuts)
    if len(loops) != wanted:
        problems.append(f"the flat pattern has {len(loops)} closed cuts, the part needs {wanted}")
    if not loops:
        return problems, {}
    outer = max(loops, key=lambda q: np.prod(np.ptp(q, axis=0)))
    made = shapely.Polygon(outer, [q for q in loops if q is not outer])
    if not made.is_valid:
        return [*problems, "the cuts of the flat pattern cross each other"], {}
    for q in loops:
        a, b = q[:-1], q[1:]
        long = np.linalg.norm(b - a, axis=1)
        a, b, long = a[long > 1e-9], b[long > 1e-9], long[long > 1e-9]
        many = np.clip((long / long.sum() * 400).astype(int), 1, 80) + (2 if len(a) < 40 else 0)
        i = np.repeat(np.arange(len(a)), many)
        at = a[i] + (b - a)[i] * rng.uniform(0.02, 0.98, (len(i), 1))
        side = np.column_stack([-(b - a)[i, 1], (b - a)[i, 0]]) / long[i, None] * DEEP
        for p in (at + side, at - side):
            off = shapely.contains_xy(made, p[:, 0], p[:, 1]) != on_flat(panels, p)
            if off.any():
                x, y = p[np.flatnonzero(off)[0]]
                problems.append(f"the flat pattern differs from the unfolded part near x {x:.2f}, y {y:.2f}")
                break
    for f in panels:
        if f.parent is None:
            continue
        ends = [f.lay @ [s, f.back - f.takes / 2] + f.flat for s in (f.lo, f.hi)]
        near = [q for q in lines if min(max(np.linalg.norm(q[1] - ends[i]), np.linalg.norm(q[2] - ends[1 - i])) for i in (0, 1)) < DEEP / 2]
        if len(near) != 1 or near[0][0] != f"BEND {'UP' if f.up else 'DOWN'}":
            problems.append(f"{f.name}: its bend line {'is missing or out of place' if not near else 'is on the wrong layer' if len(near) == 1 else 'is there more than once'}")
    if len(lines) != sum(f.parent is not None for f in panels):
        problems.append(f"the flat pattern has {len(lines)} bend lines, the part has {sum(f.parent is not None for f in panels)} bends")
    return problems, {"flat_mm": [round(float(x), 4) for x in np.ptp(outer, axis=0)], "cut_length_mm": round(float(sum(np.linalg.norm(np.diff(q, axis=0), axis=1).sum() for q in loops)), 2)}


def bend_list(panels, file):
    if not file.is_file():
        return ["there is no bends.csv"]
    with open(file, encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))[1:]
    bends = [f for f in panels if f.parent is not None]
    out = [] if len(rows) == len(bends) else [f"the list has {len(rows)} bends, the part has {len(bends)}"]
    for n, (row, f) in enumerate(zip(rows, bends), 1):
        want = [math.degrees(f.angle), f.r, f.hi - f.lo, f.takes, 2 * f.back - f.takes]
        if row[:4] != [str(n), f.name, f.parent.name, "up" if f.up else "down"] or any(abs(float(a) - b) > 6e-4 + 5e-6 * abs(b) for a, b in zip(row[4:], want)):
            out.append(f"bend {n} of the list isn't that of {f.name}")
    return out


def warnings(panels, rng):
    """Shop rules of thumb: nothing is wrong with the model, but the metal may not come out as drawn."""
    out = []
    for f in panels:
        if f.parent is not None and f.asked["length_mm"] < 4 * f.t:
            out.append(f"{f.name} is {f.asked['length_mm']:g} mm long, less than 4 times the thickness: the press brake may have nothing to hold it by")
        bends = [(w, w.start, w.along, w.away) for w in panels if w.parent is f] + ([(f, np.zeros(2), np.array([1.0, 0]), np.array([0, -1.0]))] if f.parent is not None else [])
        for n, c in enumerate(f.cuts, 1):
            q = np.concatenate([pp._near_shape(c, at, 400, rng) for at in pp.placed(c)])
            q = q[pp.in_shape(c, q)]
            for w, start, along, away in bends:
                over = ((q - start) @ along > w.lo) & ((q - start) @ along < w.hi)
                if over.any() and (gap := -((q[over] - start) @ away).max() - f.t) < 2.5 * f.t + w.r:
                    out.append(f"{f.name}: cut {n} is about {gap:.1f} mm from the bend of {w.name}; nearer than {2.5 * f.t + w.r:g} mm it may be pulled out of shape")
    return out


def unfold(job):
    """The job's panels, each knowing where it is on the bent part and on the flat sheet."""
    panels = []
    for p in job["panels"]:
        panels.append(Panel(p, next((q for q in panels if q.name == p.get("on")), None), job["sheet"]))
        panels[-1].relief = job["sheet"]["relief_mm"]
    for f in panels:
        f.close([w for w in panels if w.parent is f])
    return panels


def check(job, folder):
    """{"status", "failed", "checks", "measured"} of the made files against the job in plain numbers."""
    rng, checks, model = np.random.default_rng(SEED), {}, folder / job["outputs"]["model"]

    def told(name, problems, **more):
        checks[name] = {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **more}
    panels, solid = unfold(job), Solid(model)
    sound = len(solid.solids) == 1 and solid.solid.is_valid and solid.solid.volume > 0
    told("solid", [] if sound else [f"the file holds {len(solid.solids)} solids, one is needed" if len(solid.solids) != 1 else "the file's solid isn't sound"])
    if not sound:
        return {"status": "FAIL", "failed": ["solid"], "checks": checks, "measured": {}}
    s = solid.solid
    measured = {"size_mm": [round(x, 4) for x in s.bounding_box().size], "volume_mm3": s.volume, "centre_mm": [round(x, 4) for x in s.center(CenterOf.MASS)], "bends": len(panels) - 1}
    if "density_kg_m3" in job["part"].get("material", {}):
        measured["mass_kg"] = s.volume * job["part"]["material"]["density_kg_m3"] * 1e-9
    told("layout", layout(panels))
    at, out = solid.skin(rng)
    both = np.concatenate([at + out * DEEP, at - out * DEEP])
    told("faces", compare(panels, solid, both) + rounds(panels, solid), points=len(both))
    points = tried(panels, rng)
    told("features", compare(panels, solid, points), points=len(points))
    problems, more = flat(panels, folder / f"{model.stem}-flat.dxf", rng)
    measured.update(more)
    told("flat", problems)
    told("bends", bend_list(panels, folder / "bends.csv"))
    told("making", [], warnings=warnings(panels, rng))
    if job["outputs"].get("drawing"):
        for name, (problems, more) in drawing(job, s, panels, folder).items():
            told(name, problems, **more)
    for name, (problems, more) in meshes(folder, job["outputs"], {job["part"]["name"]: s}).items():
        told(name, problems, **more)
    asked, problems = job.get("validation", {}), []
    for key, names in (("size_mm", ("size along x", "size along y", "size along z")), ("flat_mm", ("flat pattern's width", "flat pattern's height"))):
        problems += [f"{n}: {m:.3f} mm, asked for {w:g}" for n, m, w in zip(names, measured.get(key, ()), asked.get(key, ())) if abs(m - w) > SAME]
    if "mass_kg" in asked:
        if "mass_kg" not in measured:
            problems.append("mass: the material has no density_kg_m3")
        elif abs(measured["mass_kg"] - asked["mass_kg"]) > 0.005 * asked["mass_kg"]:
            problems.append(f"mass: {measured['mass_kg']:.3f} kg, asked for {asked['mass_kg']:g}")
    if asked:
        told("asked", problems)
    failed = [k for k, c in checks.items() if not c["ok"]]
    return {"status": "FAIL" if failed else "PASS", "failed": failed, "checks": checks, "measured": measured}


def drawing(job, solid, panels, folder):
    """{check: (problems, more)} of the sheet: its SVG against the job and the solid, its DXF against the SVG, and what the rendered picture shows."""
    from xml.dom import minidom

    import bentcheck
    import drawingcheck
    import sheetcheck
    import drawcheck  # sheetcheck puts its folder on the path
    file = folder / "drawing-part.svg"
    if not file.is_file():
        return {"drawing": (["there is no drawing-part.svg"], {})}
    text = file.read_text(encoding="utf-8")
    asked = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    root = minidom.parseString(text.encode("utf-8")).documentElement
    found = bentcheck.check(text, solid, job, panels)
    out = {"drawing": (found["problems"] + drawcheck.sheet_problems(root, asked.get("paper")), {"views": found["views"]})}
    return {**out, **sheetcheck.files(file, root, *drawingcheck.on_paper(root), drawingcheck.scale(root), "part's")}


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    out = check(job, folder)
    if out["checks"]["solid"]["ok"]:
        (folder / "preview.png").write_bytes(partpicture.sheet(import_step(str(folder / job["outputs"]["model"])).solids()[0]))
    (folder / "evidence.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
