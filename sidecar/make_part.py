"""Make one machine part with the CAD kernel (OpenCASCADE through build123d) from a part job in plain numbers (unified_3d_modeling_engine.partjob.prepare).

Usage: python -I make_part.py <folder>   reads <folder>/job.json; writes the STEP file, an STL when asked, and native.json (which edges were rounded or cut off, or what went wrong).
"""
import json
import math
import sys
from pathlib import Path

from build123d import Axis, Compound, Edge, Face, GeomType, Solid, Vector, Wire, export_step, import_step

AXES = {"xy": (0, 1, 2), "xz": (0, 2, 1), "yz": (1, 2, 0)}  # the sketch's u and v, and the third axis
STL_MM, STL_RAD = 0.009, 0.2  # how far a triangle may lie off the solid, so that a round hole loses less than 0.02 mm of its diameter
ALIKE = 1e-4


class Plane:
    """A sketch's plane at a height on its third axis."""

    def __init__(self, on, height=0.0):
        self.u, self.v, self.n = AXES[on]
        self.height = height

    def point(self, u, v):
        out = [0.0] * 3
        out[self.u], out[self.v], out[self.n] = u, v, self.height
        return Vector(*out)

    def up(self, length):
        out = [0.0] * 3
        out[self.n] = length
        return Vector(*out)


def spots(s):
    """Where a shape or hole goes: a list of (u, v)."""
    if "ring" in s:
        r = s["ring"]
        cu, cv = r.get("at_mm", (0, 0))
        turn = [math.radians(r.get("start_deg", 0) + 360 * i / int(r["count"])) for i in range(int(r["count"]))]
        return [(cu + r["diameter_mm"] / 2 * math.cos(a), cv + r["diameter_mm"] / 2 * math.sin(a)) for a in turn]
    if "grid" in s:
        (nu, nv), (su, sv), (cu, cv) = s["grid"]["count"], s["grid"]["step_mm"], s["grid"].get("at_mm", (0, 0))
        return [(cu + (i - (nu - 1) / 2) * su, cv + (j - (nv - 1) / 2) * sv) for j in range(int(nv)) for i in range(int(nu))]
    at = s.get("at_mm", (0, 0))
    return at if at and isinstance(at[0], (list, tuple)) else [at]


def steps(s):
    """A shape's outline round its own middle: [(u, v) or ((through), (to))], the first a point."""
    if "circle_mm" in s:
        r = s["circle_mm"] / 2
        return [(r, 0), ((0, r), (-r, 0)), ((0, -r), (r, 0))]
    if "rect_mm" in s:
        (w, h), c = (x / 2 for x in s["rect_mm"]), s.get("corner_mm", 0)
        if not c:
            return [(-w, -h), (w, -h), (w, h), (-w, h)]
        k = c * (1 - math.sqrt(0.5))
        return [(-w + c, -h), (w - c, -h), ((w - k, -h + k), (w, -h + c)), (w, h - c), ((w - k, h - k), (w - c, h)), (-w + c, h), ((-w + k, h - k), (-w, h - c)), (-w, -h + c),
                ((-w + k, -h + k), (-w + c, -h))]
    if "slot_mm" in s:
        long, wide = s["slot_mm"]
        r, m = wide / 2, (long - wide) / 2
        return [(-m, -r), (m, -r), ((m + r, 0), (m, r)), (-m, r), ((-m - r, 0), (-m, -r))]
    if "hexagon_mm" in s:
        r = s["hexagon_mm"] / math.sqrt(3)
        return [(r * math.cos(math.radians(60 * i)), r * math.sin(math.radians(60 * i))) for i in range(6)]
    return [tuple(p) if not isinstance(p, dict) else (tuple(p["through"]), tuple(p["to"])) for p in s.get("polygon_mm") or s["path_mm"]]


def wire(s, plane, at):
    a = math.radians(s.get("turn_deg", 0))
    put = lambda p: plane.point(at[0] + p[0] * math.cos(a) - p[1] * math.sin(a), at[1] + p[0] * math.sin(a) + p[1] * math.cos(a))  # noqa: E731
    line, first = [], None
    here = None
    for p in steps(s):
        bent = isinstance(p[0], tuple)
        to = p[1] if bent else p
        if here is None:
            first = here = to
            continue
        if math.dist(here, to) > 1e-9 or bent:
            line.append(Edge.make_three_point_arc(put(here), put(p[0]), put(to)) if bent else Edge.make_line(put(here), put(to)))
        here = to
    if math.dist(here, first) > 1e-9:
        line.append(Edge.make_line(put(here), put(first)))
    return Wire(line)


def joined(solids):
    out = solids[0]
    for s in solids[1:]:
        out = out + s
    return out


def drawn(shapes, plane, solid):
    """A sketch as one solid: its shapes, less the ones that are cuts. solid(face) makes the solid of one shape."""
    make = lambda some: [solid(Face(wire(s, plane, at))) for s in some for at in spots(s)]  # noqa: E731
    body, away = make([s for s in shapes if not s.get("cut")]), make([s for s in shapes if s.get("cut")])
    whole = joined(body)
    return whole - joined(away) if away else whole


def extrude(f):
    return drawn(f["shapes"], Plane(f["on"], f["from_mm"]), lambda face: Solid.extrude(face, Plane(f["on"]).up(f["to_mm"] - f["from_mm"])))


def revolve(f):
    plane, axis = Plane(f["on"]), "xyz".index(f["axis"])
    foot = plane.point(*((0, f["axis_at_mm"]) if axis == plane.u else (f["axis_at_mm"], 0)))
    way = Vector(*(1.0 if i == axis else 0.0 for i in range(3)))
    round_ = Axis(foot, way)
    whole = drawn(f["shapes"], plane, lambda face: Solid.revolve(face, f["angle_deg"], round_))
    return whole if f["angle_deg"] == 360 else whole.rotate(round_, -f["angle_deg"] / 2)


def loft(f):
    ends = [wire(f[k], Plane(f["on"], f[h]), f[k].get("at_mm", (0, 0))) for k, h in (("start", "from_mm"), ("end", "to_mm"))]
    return Solid.make_loft(ends, ruled=True)


def sweep(f):
    path, bend = [Vector(*p) for p in f["path_mm"]], f.get("bend_mm", 0)
    line, here = [], path[0]
    for a, b, c in zip(path, path[1:], path[2:]):
        d1, d2 = (b - a).normalized(), (c - b).normalized()
        turn = math.acos(max(-1.0, min(1.0, d1.dot(d2))))
        if turn < 1e-6:
            continue
        back = bend * math.tan(turn / 2)
        inward = (d2 - d1).normalized()
        middle = b + inward * (bend / math.cos(turn / 2))
        start, end = b - d1 * back, b + d2 * back
        if (start - here).length > 1e-9:
            line.append(Edge.make_line(here, start))
        line.append(Edge.make_three_point_arc(start, middle - inward * bend, end))
        here = end
    if (path[-1] - here).length > 1e-9:
        line.append(Edge.make_line(here, path[-1]))
    way = (path[1] - path[0]).normalized()
    along = lambda d: Solid.sweep(Face(Wire(Edge.make_circle(d / 2, _across(path[0], way)))), Wire(line))  # noqa: E731
    return along(f["diameter_mm"]) - along(f["bore_mm"]) if "bore_mm" in f else along(f["diameter_mm"])


def _across(at, way):
    from build123d import Plane as Flat
    return Flat(origin=at, z_dir=way)


def profile(f, through):
    """A hole's half section: [(radius, depth)], closed along its axis."""
    r, out, top = f["diameter_mm"] / 2, [(0, 0)], 0
    if "counterbore" in f:
        out += [(f["counterbore"]["diameter_mm"] / 2, 0), (f["counterbore"]["diameter_mm"] / 2, f["counterbore"]["depth_mm"]), (r, f["counterbore"]["depth_mm"])]
    elif "countersink" in f:
        wide = f["countersink"]["diameter_mm"] / 2
        top = (wide - r) / math.tan(math.radians(f["countersink"]["angle_deg"] / 2))
        out += [(wide, 0), (r, top)]
    else:
        out.append((r, 0))
    if "through" in f:
        return out + [(r, through), (0, through)]
    out.append((r, f["depth_mm"]))
    return out + [(0, f["depth_mm"] + (r / math.tan(math.radians(f["point_deg"] / 2)) if f["point_deg"] < 180 else 0))]


def hole(f, body):
    plane, way = Plane(f["on"], f["from_mm"]), 1 if f["into"] == "+" else -1
    box = body.bounding_box()
    far = [tuple(box.min)[plane.n], tuple(box.max)[plane.n]][way > 0]
    half = profile(f, max(way * (far - f["from_mm"]), 0) + 10)
    out = []
    for u, v in spots(f):
        foot, side = plane.point(u, v), Vector(*(1.0 if i == plane.u else 0.0 for i in range(3)))
        section = Face(Wire.make_polygon([foot + side * r + plane.up(way * d) for r, d in half], close=True))
        out.append(Solid.revolve(section, 360, Axis(foot, plane.up(1))))
    return joined(out)


# ---- edges

def corners(body):
    """The body's real edges, where two faces meet at an angle (not the seams of round faces, nor where faces run on smoothly)."""
    of = {}
    for face in body.faces():
        for e in face.edges():
            faces = of.setdefault(e, [])
            if not any(q.is_same(face) for q in faces):
                faces.append(face)
    out = []
    for e, faces in of.items():
        if len(faces) != 2 or e.length < 1e-9:
            continue
        a, b = (f.normal_at(e.position_at(0.5)) for f in faces)
        if a.dot(b) < math.cos(math.radians(0.5)):
            out.append(e)
    return out


def meets(e, want):
    box = e.bounding_box()
    lo, hi = tuple(box.min), tuple(box.max)
    if "along" in want:
        i = "xyz".index(want["along"])
        if e.geom_type != GeomType.LINE or any(hi[k] - lo[k] > ALIKE for k in range(3) if k != i):
            return False
    if any(abs(lo["xyz".index(k)] - v) > ALIKE or abs(hi["xyz".index(k)] - v) > ALIKE for k, v in want.get("at", {}).items()):
        return False
    if "circle_mm" in want and (e.geom_type != GeomType.CIRCLE or abs(2 * e.radius - want["circle_mm"]) > ALIKE):
        return False
    if "within_mm" in want:
        a, b = want["within_mm"]
        return all(min(p, q) - ALIKE <= x and y <= max(p, q) + ALIKE for p, q, x, y in zip(a, b, lo, hi))
    return True


def blend(f, body):
    """Round or cut off the edges asked for: (the new body, the lines of these edges as points)."""
    chosen = [e for e in corners(body) if meets(e, f["edges"])]
    if len(chosen) != f["count"]:
        raise ValueError(f"{f['name']}: {len(chosen)} edges are like that, count says {f['count']:g}")
    lines = [[list(e.position_at(k / 64)) for k in range(65)] for e in chosen]
    try:
        out = body.fillet(f["radius_mm"], chosen) if f["op"] == "fillet" else body.chamfer(f["size_mm"], None, chosen)
    except Exception as exc:
        raise ValueError(f"{f['name']}: these edges can't be {'rounded with ' + format(f['radius_mm'], 'g') if f['op'] == 'fillet' else 'cut off by ' + format(f['size_mm'], 'g')} mm: "
                         "there isn't room for it, or a neighbouring edge is in the way") from exc
    return out, lines


def shell(f, body):
    faces = []
    for want in f["open"]:
        (axis, at), = want.items()
        i = "xyz".index(axis)
        found = [q for q in body.faces() if q.geom_type == GeomType.PLANE and abs(tuple(q.normal_at())[i]) > 1 - 1e-9 and abs(tuple(q.center())[i] - at) < ALIKE]
        if not found:
            raise ValueError(f"{f['name']}: there is no flat face at {axis} = {at:g}")
        faces += found
    try:  # nothing open: the hollow is a solid of its own, taken out
        return body.hollow(faces, -f["wall_mm"]) if faces else body - body.offset_3d(None, -f["wall_mm"])
    except Exception as exc:
        raise ValueError(f"{f['name']}: it can't be hollowed out with a wall of {f['wall_mm']:g} mm") from exc


def mirror(f, body):
    from build123d import Plane as Flat
    i = "xyz".index(f["across"])
    way = Vector(*(1.0 if k == i else 0.0 for k in range(3)))
    return body + body.mirror(Flat(origin=way * f.get("at_mm", 0), z_dir=way))


# ---- the part

TOOLS = {"extrude": extrude, "revolve": revolve, "loft": loft, "sweep": sweep}


def single(shape):
    """The shape's one solid, or everything as a compound while its pieces don't touch yet."""
    solids = shape.solids()
    return solids[0] if len(solids) == 1 else Compound(solids)


def mesh(body, file):
    """The STL for a printer. The limit is in mm (not relative to each edge's length), measured on a copy without triangles from elsewhere."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.StlAPI import StlAPI_Writer
    shape = BRepBuilderAPI_Copy(body.wrapped, True, False).Shape()
    BRepMesh_IncrementalMesh(shape, STL_MM, False, STL_RAD, True)
    writer = StlAPI_Writer()
    writer.ASCIIMode = False
    if not writer.Write(shape, str(file)):
        raise RuntimeError(f"{file.name} could not be written")


def make(job, folder):
    """Make the job's part in the folder. Returns {"edges": {feature: lines of the edges it changed}}. Raises ValueError with what the job must change."""
    body, edges, apart = None, {}, []
    for f in job["features"]:
        if f["op"] in ("fillet", "chamfer", "shell") and len(body.solids()) > 1:
            raise ValueError(f"{f['name']}: the part is still in pieces here ({', '.join(apart)} doesn't touch the rest)")
        before = body.volume if body is not None else 0.0
        if f["op"] in ("fillet", "chamfer"):
            new, edges[f["name"]] = blend(f, body)
        elif f["op"] == "shell":
            new = shell(f, body)
        elif f["op"] == "mirror":
            new = mirror(f, body)
        else:
            tool = hole(f, body) if f["op"] == "hole" else TOOLS[f["op"]](f)
            mode = "cut" if f["op"] == "hole" else f.get("mode", "add")
            new = tool if body is None else body + tool if mode == "add" else body - tool if mode == "cut" else body & tool
        if new is None or not new.solids():
            raise ValueError(f"{f['name']}: nothing of the part is left after it")
        new = single(new.clean())
        if abs(new.volume - before) < 1e-6:
            raise ValueError(f"{f['name']}: it changes nothing: it doesn't reach the part, or is there already")
        if f["op"] not in ("fillet", "chamfer") and len(new.solids()) > (len(body.solids()) if body is not None else 1):
            apart.append(f["name"])
        body = new
    if len(body.solids()) > 1:
        raise ValueError(f"the part is in {len(body.solids())} pieces that don't touch: see {', '.join(apart) or job['features'][0]['name']}")
    if not body.is_valid:
        raise ValueError("the kernel made a solid that isn't sound: look for faces that only just touch")
    body.label = job["part"]["name"]
    export_step(body, str(folder / job["outputs"]["model"]))
    if job["outputs"].get("stl"):
        mesh(body, folder / Path(job["outputs"]["model"]).with_suffix(".stl").name)
    if job["outputs"].get("glb") or job["outputs"].get("3mf"):
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path
        import threemf
        threemf.out(folder, job["outputs"], {job["part"]["name"]: (job["part"]["name"], body.solids()[0])})
    return {"edges": edges}


def draw(job, folder, edges):
    """The part's drawing, from the finished file. Returns what native.json says about it."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path
    import partsheet  # here: only jobs with a drawing need it
    solid = import_step(str(folder / job["outputs"]["model"])).solids()[0]
    density = job["part"].get("material", {}).get("density_kg_m3")
    svg, left, said = partsheet.sheet(solid, job, edges, solid.volume * density * 1e-9 if density else None)
    (folder / "drawing-part.svg").write_text(svg, encoding="utf-8")
    return {"views": [{"name": job["part"]["name"], "file": "drawing-part.svg", "kind": "part"}], "scale": said["scale"], "paper": said["paper"], "shows": said["views"], "sizes_left_out": left}


def main(folder):
    stage = "features"
    try:
        job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        out = {"status": "PASS", "stage": "complete", **make(job, folder)}
        if job.get("strength"):
            stage = "strength"
            sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script folder off sys.path
            import partstrength
            out["strength"] = partstrength.make(job, folder)
        if job["outputs"].get("drawing"):
            stage = "drawing"
            out["drawings"] = draw(job, folder, out["edges"])
    except ValueError as exc:
        out = {"status": "ERROR", "stage": stage, "error": str(exc)}
    (folder / "native.json").write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
