"""Measure a finished welded frame against its job: every bar and plate at its place, by looking for metal just inside and just outside its faces, cuts and holes; that nothing
goes through anything else; that all of it hangs together; and the cut list, from the solids.

Usage: python -I check_frame.py <folder>   reads job.json and the STEP file; writes evidence.json, cutlist.csv and preview.png. Shares no geometry with the maker.
"""
import csv
import json
import math
import sys
from pathlib import Path
from xml.dom import minidom

import numpy as np
import shapely

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sidecar"), str(ROOT / "blender")]  # -I leaves the script folder off sys.path

from build123d import Compound, import_step  # noqa: E402
from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # noqa: E402
from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # noqa: E402
from OCP.gp import gp_Pnt  # noqa: E402
from OCP.TopAbs import TopAbs_IN, TopAbs_SOLID  # noqa: E402
from OCP.TopExp import TopExp_Explorer  # noqa: E402

import check_assembly as ca  # noqa: E402
import check_part  # noqa: E402
import framecheck  # noqa: E402
import partpicture  # noqa: E402

BY = 0.02  # mm on either side of a face where metal has to be, and not to be
CLASH = 0.5  # mm3
TOUCH = 0.02
MOST = 20
TABLED = 0.015  # the section tables give an area to three figures


def rounded(w, d, r):
    return shapely.box(r - w / 2, r - d / 2, w / 2 - r, d / 2 - r).buffer(r, 128) if r else shapely.box(-w / 2, -d / 2, w / 2, d / 2)


class Section:
    """A profile as an area; for an I section, whose web and round corners the tables leave out, the flanges and the middle of the web."""

    def __init__(self, said):
        self.corner, self.close = 0.0, 3e-4
        p = said if isinstance(said, str) else {k[:-3] if k.endswith("_mm") else k: v for k, v in said.items()}
        shape = "i" if isinstance(p, str) else p["shape"]
        if shape == "angle":
            w, d, t = p["width"], p["depth"], p["wall"]
            self.area = shapely.box(-w / 2, -d / 2, w / 2, t - d / 2).union(shapely.box(-w / 2, -d / 2, t - w / 2, d / 2))
        elif shape in ("pipe", "circle"):
            whole = shapely.Point(0, 0).buffer(p["diameter"] / 2, 128)
            self.area, w, d = whole.difference(shapely.Point(0, 0).buffer(p["diameter"] / 2 - p["wall"], 128)) if shape == "pipe" else whole, p["diameter"], p["diameter"]
        elif shape == "box":
            w, d, t = p["width"], p["depth"], p["wall"]
            r = p["corner"] if "corner" in p else min(t * (3 if t > 10 else 2.5 if t > 6 else 2), w / 2, d / 2)
            self.corner, self.area = r, rounded(w, d, r).difference(rounded(w - 2 * t, d - 2 * t, max(r - t, 0)))
        elif shape == "i":
            w, d, size, f, _ = framecheck.expected(p)
            self.area = shapely.union_all([shapely.box(-w / 2, d / 2 - f, w / 2, d / 2), shapely.box(-w / 2, -d / 2, w / 2, f - d / 2), shapely.box(-0.5, -d / 2, 0.5, d / 2)])
            self.close = TABLED if isinstance(p, str) else 3e-4
        else:
            w, d = p["width"], p["depth"]
            self.area = shapely.box(-w / 2, -d / 2, w / 2, d / 2)
        self.wide, self.deep = w, d
        self.size = size if shape == "i" else self.area.area
        self.middle = np.array(self.area.centroid.coords[0])
        self.within, self.without = sides(self.area)
        if shape == "i":  # near the web there are round corners
            self.within, self.without = [q[(np.abs(q[:, 1]) > d / 2 - f - 2 * BY) & ((np.abs(q[:, 1]) > d / 2 - f / 2) | (np.abs(q[:, 0]) > 0.4 * w))] for q in (self.within, self.without)]
            self.within = np.vstack([self.within, [[0, 0], [0, d / 4], [0, -d / 4]]])


def sides(area, most=40):
    """Points just inside and just outside every edge of an area."""
    within, without = [], []
    for ring in [area.exterior, *area.interiors]:
        at = np.array(ring.coords)
        long = np.linalg.norm(np.diff(at, axis=0), axis=1)
        spots = [s for i, one in enumerate(long) if one > ring.length / 60 for s in long[:i].sum() + one * np.array([0.04, 0.5, 0.96])]
        spots += list(np.linspace(0, ring.length, most // 2, endpoint=False) + ring.length / 97)
        for s in spots:
            a, b = (np.array(ring.interpolate((s + e) % ring.length).coords[0]) for e in (-1e-3, 1e-3))
            n = np.array([b[1] - a[1], a[0] - b[0]]) / max(np.linalg.norm(b - a), 1e-12) * BY
            for q in ((a + b) / 2 + n, (a + b) / 2 - n):
                (within if area.contains(shapely.Point(q)) else without).append(q)
    return np.array(within), np.array(without)


class Bar:
    """Where the job puts a bar: its own axes, and how far along it each cut is at a point of its section."""

    def __init__(self, m, section):
        self.name, self.section, self.ends = m["name"], section, [np.array(m[k], float) for k in ("from_mm", "to_mm")]
        self.said = [m.get("start", "square"), m.get("end", "square")]
        self.d = (self.ends[1] - self.ends[0]) / np.linalg.norm(self.ends[1] - self.ends[0])
        u = np.cross([0, 1, 0] if abs(self.d[2]) > 0.999 else [0, 0, 1], self.d)
        u /= np.linalg.norm(u)
        t = math.radians(m.get("turn_deg", 0))
        self.u = u * math.cos(t) + np.cross(self.d, u) * math.sin(t)
        self.v = np.cross(self.d, self.u)
        self.cuts = []

    def at(self, p, s):
        return self.ends[0] + np.outer(p[:, 0], self.u) + np.outer(p[:, 1], self.v) + np.outer(np.broadcast_to(s, len(p)), self.d)

    def cut(self, bars):
        for end, said in enumerate(self.said):
            here, into = self.ends[end], self.d * (1 - 2 * end)
            if said == "square":
                self.cuts.append((here, into))
                continue
            (kind, name), = said.items()
            other = bars[name]
            if kind == "mitre":  # the plane holds the corner, the line that halves it, and the line square to both bars
                there = min((0, 1), key=lambda i: np.linalg.norm(other.ends[i] - here))
                away = other.d * (1 - 2 * there)
                n = np.cross(np.cross(into, away), into + away)
                n /= np.linalg.norm(n)
                self.cuts.append((here, n if n @ into > 0 else -n))
            else:  # follow the middle line until it leaves the other bar
                flat = np.array([[(here - other.ends[0]) @ w, into @ w] for w in (other.u, other.v)])
                box, far = np.array([other.section.wide, other.section.deep]) / 2, 4 * (other.section.wide + other.section.deep) / np.linalg.norm(flat[:, 1])
                inside = shapely.LineString([flat[:, 0] - 1e-4 * flat[:, 1], flat[:, 0] + far * flat[:, 1]]).intersection(shapely.box(*-box, *box))
                out = max(np.array(inside.coords), key=lambda q: q @ flat[:, 1])
                side = int(np.argmin(np.abs(np.abs(out) - box)))
                n = (other.u, other.v)[side] * np.sign(out[side])
                self.cuts.append((here + into * (np.linalg.norm(out - flat[:, 0]) / np.linalg.norm(flat[:, 1])), n))

    def far(self, end, p):
        q, n = self.cuts[end]
        return ((q - self.ends[0]) @ n - p @ np.array([self.u @ n, self.v @ n])) / (self.d @ n)


class Solid:
    def __init__(self, shape):
        self.asked = BRepClass3d_SolidClassifier(shape)

    def holds(self, points):
        out = []
        for p in points:
            self.asked.Perform(gp_Pnt(*map(float, p)), 1e-6)
            out.append(self.asked.State() == TopAbs_IN)
        return np.array(out, bool)


def spot(p):
    return f"({', '.join(f'{round(float(v), 1) + 0.0:g}' for v in p)})"


def looked(name, solid, there, gone):
    """What is wrong at the points where metal must be, and must not be: [(what, points)]."""
    out = []
    for what, points, want in [(w, p, True) for w, p in there] + [(w, p, False) for w, p in gone]:
        wrong = np.where(solid.holds(points) != want)[0]
        if len(wrong):
            out.append(f"{name}: {'no metal' if want else 'metal'} {what} at {spot(points[wrong[0]])}, {len(wrong)} of {len(points)} places")
    return out


def bar_problems(bar, item, solid):
    s = bar.section
    a, b = s.within, s.without
    step = [BY / max(abs(bar.d @ n), 0.2) for _, n in bar.cuts]
    lo, hi, lo_, hi_ = bar.far(0, a), bar.far(1, a), bar.far(0, b), bar.far(1, b)
    out = looked(bar.name, solid,
                 [("just inside its start", bar.at(a, lo + step[0])), ("half way along", bar.at(a, (lo + hi) / 2)), ("just inside its end", bar.at(a, hi - step[1]))],
                 [("before its start", bar.at(a, lo - step[0])), ("past its end", bar.at(a, hi + step[1])), ("beside it at its start", bar.at(b, lo_ + step[0])),
                  ("beside it half way along", bar.at(b, (lo_ + hi_) / 2)), ("beside it at its end", bar.at(b, hi_ - step[1]))])
    middle = s.middle[None]
    want, have = s.size * float((bar.far(1, middle) - bar.far(0, middle))[0]), ca.volume_of(item.shape).Mass()
    return out + ([f"{bar.name}: {have:.0f} mm3 of metal, not {want:.0f}"] if abs(have / want - 1) > s.close else [])


def _way(said):
    if isinstance(said, str):
        return np.eye(3)["xyz".index(said[0])] * (1 if said[1] == "+" else -1)
    return np.array(said, float) / np.linalg.norm(said)


def plate_problems(p, item, solid):
    n, x, at, thick = _way(p["faces"]), _way(p["along"]), np.array(p["at_mm"], float), p["thickness_mm"]
    area, y = shapely.Polygon(p["outline_mm"]), np.cross(n, x)
    for h in p.get("holes", []):
        area = area.difference(shapely.Point(h["at_mm"]).buffer(h["diameter_mm"] / 2, 128))
    a, b = sides(area)

    def put(q, high):
        return at + np.outer(q[:, 0], x) + np.outer(q[:, 1], y) + n * high
    out = looked(p["name"], solid, [("just inside its under side", put(a, BY)), ("just inside its outer side", put(a, thick - BY))],
                 [("below it", put(a, -BY)), ("above it", put(a, thick + BY)), ("beside it or in a hole", put(b, thick / 2))])
    want, have = area.area * thick, ca.volume_of(item.shape).Mass()
    return out + ([f"{p['name']}: {have:.0f} mm3 of metal, not {want:.0f}"] if abs(have / want - 1) > 3e-4 else [])


def meetings(items):
    """(what goes through what, [(a, b)] that touch)."""
    boxes, clashes, touch = np.array([i.box for i in items]), [], []
    for a, one in enumerate(items):
        near = np.where((boxes[a + 1:, 0] < one.box[1] + TOUCH).all(1) & (boxes[a + 1:, 1] > one.box[0] - TOUCH).all(1))[0] + a + 1
        for b in near:
            two = items[b]
            if BRepExtrema_DistShapeShape(one.shape, two.shape).Value() > TOUCH:
                continue
            touch.append((one.name, two.name))
            shared = ca.common(one, two)
            v = ca.volume_of(shared).Mass() if TopExp_Explorer(shared, TopAbs_SOLID).More() else 0.0
            if v > CLASH:
                clashes.append(f"{one.name} and {two.name} go through each other: {v:.1f} mm3")
    return clashes, touch


def loose(names, touch):
    """What doesn't hang together with the largest part of the frame."""
    group = {n: {n} for n in names}
    for a, b in touch:
        if group[a] is not group[b]:
            group[a] |= group[b]
            for n in group[b]:
                group[n] = group[a]
    most = max(group.values(), key=len)
    return [n for n in names if n not in most]


def seated(bar, solids, bars, items):
    """(problems, warnings): how much of each cut end has something behind it to be welded to."""
    problems, warnings = [], []
    for end, said in enumerate(bar.said):
        if said == "square":
            continue
        (_, name), = said.items()
        a, r, n = bar.section.within, bars[name].section.corner, bar.cuts[end][1]
        face = bar.at(a, bar.far(end, a))
        behind = [face - n * deep for deep in ((BY, r / 2, r + BY) if r else (BY,))]  # a round corner lies a little lower
        held = np.any([solids[name].holds(q) for q in behind], axis=0)
        on = held.mean()
        if 0 < on < 0.9:  # under a corner the bars beside it carry the rest
            near = [i.name for i in items if i.name not in (bar.name, name) and (i.box[0] < face.max(0) + r + 1).all() and (i.box[1] > face.min(0) - r - 1).all()]
            on = np.any([held, *(solids[o].holds(q) for o in near for q in behind)], axis=0).mean()
        if on == 0:
            problems.append(f"{bar.name}: its {('start', 'end')[end]} is cut to {name} and meets nothing of it")
        elif on < 0.9:
            warnings.append(f"{bar.name}: only {on:.0%} of its {('start', 'end')[end]} lies on {name} or a bar beside it")
    return problems, warnings


def cut_list(job, items, sections):
    """The rows of the cut list, measured on the pieces."""
    rows, dense = [], job["frame"].get("material", {}).get("density_kg_m3")
    for piece in job["pieces"]:
        mine = [i for i in items if i.of == piece["part"]]
        held, z = mine[0].held, np.array([0, 0, 1.0])
        box = ca.box_of(held)
        row = {"mark": piece["mark"], "qty": len(mine), "size": piece["profile"] if piece["kind"] == "bar" else piece["size"], "items": [i.name for i in mine],
               "each_kg": None if dense is None else ca.volume_of(held).Mass() * dense * 1e-9}
        if piece["kind"] == "bar":
            faces = [(n, p) for n, p in ca.faces_of(held)[0] if abs(n @ z) > 0.2]
            row["length"] = float(box[1, 2] - box[0, 2])
            row["cuts"] = [math.degrees(math.acos(min(1.0, abs(float(n @ z))))) for n in (min(faces, key=lambda f: f[1][2])[0], max(faces, key=lambda f: f[1][2])[0])]
        rows.append(row)
    return rows


def listed_problems(job, rows):
    out = []
    for piece, row in zip(job["pieces"], rows):
        if row["qty"] != piece["qty"]:
            out.append(f"mark {piece['mark']}: {row['qty']} of it, not {piece['qty']}")
        if piece["kind"] == "bar" and (abs(row["length"] - piece["length_mm"]) > 0.02 or max(abs(a - b) for a, b in zip(row["cuts"], piece["cuts_deg"])) > 0.01):
            out.append(f"mark {piece['mark']}: {row['length']:.2f} long, cut at {row['cuts'][0]:.2f} and {row['cuts'][1]:.2f}, not {piece['length_mm']:.2f}, {piece['cuts_deg'][0]:.2f} and {piece['cuts_deg'][1]:.2f}")
    return out


def numbered(job, svg):
    """Whether the numbers on the drawing are the marks of the cut list."""
    said, want = {}, {p["mark"]: p["part"] for p in job["pieces"]}
    for g in minidom.parseString(svg.encode("utf-8")).getElementsByTagName("g"):
        if g.getAttribute("class") == "u3d-parts-row":
            cells = {t.getAttribute("data-col"): "".join(n.data for n in t.childNodes) for t in g.getElementsByTagName("text")}
            said[cells.get("pos")] = cells.get("part")
    return [f"mark {k} is {want.get(k, 'nothing')} in the cut list and {said.get(k, 'nothing')} on the drawing" for k in sorted({*said, *want}, key=str) if said.get(k) != want.get(k)]


def write_list(rows, file):
    def kg(v):
        return "" if v is None else f"{v:.3f}"
    with open(file, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Mark", "Qty", "Size", "Length mm", "Start cut deg", "End cut deg", "Each kg", "All kg", "Items"])
        for r in rows:
            w.writerow([r["mark"], r["qty"], r["size"], *([f"{round(r['length'], 1):.1f}", *(f"{round(c, 1) + 0.0:.1f}" for c in r["cuts"])] if "length" in r else ["", "", ""]),
                        kg(r["each_kg"]), kg(None if r["each_kg"] is None else r["each_kg"] * r["qty"]), ", ".join(r["items"])])


def asked(want, measured, rows):
    out = []
    if "pieces" in want and sum(r["qty"] for r in rows) != want["pieces"]:
        out.append(f"{sum(r['qty'] for r in rows)} pieces, asked for {want['pieces']}")
    if "size_mm" in want:
        out += [f"size along {c}: {m:.2f} mm, asked for {w:g}" for c, m, w in zip("xyz", measured["size_mm"], want["size_mm"]) if abs(m - w) > 0.05]
    if "mass_kg" in want:
        if "mass_kg" not in measured:
            out.append("mass: not known, the material has no density")
        elif abs(measured["mass_kg"] - want["mass_kg"]) > 0.01 * want["mass_kg"]:
            out.append(f"mass: {measured['mass_kg']:.2f} kg, asked for {want['mass_kg']:g}")
    return out


def check(job, folder):
    checks, measured, rows = {}, {}, []

    def told(name, problems, **more):
        checks[name] = {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **{k: v for k, v in more.items() if v}}

    def done():
        failed = [k for k, c in checks.items() if not c["ok"]]
        return {"status": "FAIL" if failed else "PASS", "failed": failed, "checks": checks, "measured": measured}, rows
    try:
        whole, there = ca.read(folder / job["outputs"]["model"])
    except ValueError as exc:
        told("items", [str(exc)])
        return done()
    members, plates = job["members"], job.get("plates", [])
    items, want = {i.name: i for i in there}, [m["name"] for m in members + plates]
    problems = [f"the file is called {whole!r}, not {job['frame']['name']!r}"] if whole != job["frame"]["name"] else []
    problems += [f"{n} is missing" for n in want if n not in items] + [f"{n} isn't in the job" for n in items if n not in want]
    problems += [f"{n} is there more than once" for n in items if sum(i.name == n for i in there) > 1]
    problems += [f"{i.of} is no piece of the cut list" for i in there if i.of not in job["parts"]]
    problems += [f"{n}: it is stretched or mirrored" for n, i in items.items() if np.abs(i.turn @ i.turn.T - np.eye(3)).max() > 1e-6 or np.linalg.det(i.turn) < 0]
    told("items", problems)
    if problems:
        return done()
    sections = {k: Section(p) for k, p in job["profiles"].items()}
    bars = {m["name"]: Bar(m, sections[m["profile"]]) for m in members}
    for b in bars.values():
        b.cut(bars)
    solids = {n: Solid(i.shape) for n, i in items.items()}
    told("bars", [w for n, b in bars.items() for w in bar_problems(b, items[n], solids[n])], measured=len(bars))
    if plates:
        told("plates", [w for p in plates for w in plate_problems(p, items[p["name"]], solids[p["name"]])], measured=len(plates))
    clashes, touch = meetings(there)
    told("clashes", clashes)
    seats = [seated(b, solids, bars, there) for b in bars.values()]
    told("joined", [f"{n} isn't joined to the rest of the frame" for n in loose(want, touch)] + [w for p, _ in seats for w in p], joints=len(touch), warnings=[w for _, s in seats for w in s][:MOST])
    rows += cut_list(job, there, sections)
    told("cut_list", listed_problems(job, rows), pieces=len(rows))
    boxes, stock = np.array([i.box for i in there]), {}
    for r in rows:
        if "length" in r:
            stock[r["size"]] = round(stock.get(r["size"], 0) + r["length"] * r["qty"] / 1000, 3)
    measured.update(items=len(there), size_mm=[round(float(v), 3) for v in boxes[:, 1].max(0) - boxes[:, 0].min(0)], metres=stock)
    if all(r["each_kg"] is not None for r in rows):
        measured["mass_kg"] = round(sum(r["each_kg"] * r["qty"] for r in rows), 3)
    if job.get("validation"):
        told("asked", asked(job["validation"], measured, rows))
    for name, (problems, more) in check_part.meshes(folder, job["outputs"], {i.name: Compound(i.shape) for i in there}).items():
        told(name, problems, **more)
    return done()


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    out, rows = check(job, folder)
    if rows:
        if job["outputs"].get("drawing"):
            job["parts"] = {p["part"]: job["parts"][p["part"]] for p in job["pieces"]}
            svg = folder / "drawing-assembly.svg"
            found = {**ca.drawing(job, folder), "marks": (numbered(job, svg.read_text(encoding="utf-8")) if svg.is_file() else ["there is no drawing-assembly.svg"], {})}
            for name, (problems, more) in found.items():
                out["checks"][name] = {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **more}
            out["failed"] = [k for k, c in out["checks"].items() if not c["ok"]]
            out["status"] = "FAIL" if out["failed"] else "PASS"
        write_list(rows, folder / "cutlist.csv")
        whole = import_step(str(folder / job["outputs"]["model"]))
        (folder / "preview.png").write_bytes(partpicture.sheet(whole if isinstance(whole, Compound) else Compound([whole])))
    (folder / "evidence.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
