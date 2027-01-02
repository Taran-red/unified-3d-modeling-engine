"""A 3D file as a page to look at (viewer_model.html): IFC, STEP, GLB, 3MF, STL, and the pipe line of a PCF. The file is only read.

build() reads in the process that calls it; load() in one of its own, since a broken IFC or STEP file can take the CAD kernels down with it."""
import base64
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

KINDS = (".ifc", ".step", ".stp", ".glb", ".3mf", ".stl", ".pcf")
GREY = (0.72, 0.74, 0.76)
MOST = 3_000_000  # triangles
BIG = 1_500_000_000  # bytes a 3MF may unpack to
LIMIT = 600  # seconds
CREASE = math.cos(math.radians(25))  # an edge is drawn where the surface turns by more
HIDDEN = ("IfcOpeningElement", "IfcSpace", "IfcAnnotation", "IfcGrid", "IfcVirtualElement", "IfcSpatialZone")
OUTSIDE = {15: 21.3, 20: 26.9, 25: 33.7, 32: 42.4, 40: 48.3, 50: 60.3, 65: 76.1, 80: 88.9, 100: 114.3, 125: 139.7, 150: 168.3, 200: 219.1, 250: 273.0, 300: 323.9,
           350: 355.6, 400: 406.4, 450: 457.0, 500: 508.0, 600: 610.0}  # mm, of a pipe by its bore


def _thing(name, group, verts, looks):
    """looks: [((r, g, b, a) as seen, triangles)]."""
    return {"name": str(name), "group": str(group), "verts": np.asarray(verts, float).reshape(-1, 3), "looks": [(c, np.asarray(f, np.int64).reshape(-1, 3)) for c, f in looks]}


def _edges(verts, faces):
    """Pairs of corners: where the surface turns or ends."""
    grid = max(np.ptp(verts, axis=0).max() * 1e-6, 1e-4)
    _, first, back = np.unique(np.round(verts / grid).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    f = back.reshape(-1)[faces]
    n = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]])
    size = np.linalg.norm(n, axis=1)
    ok = (size > 0) & (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])
    f, n = f[ok], n[ok] / size[ok][:, None]
    if not len(f):
        return np.zeros((0, 2), np.int64)
    pairs, of = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1), np.tile(np.arange(len(f)), 3)
    order = np.lexsort((pairs[:, 1], pairs[:, 0]))
    pairs, of = pairs[order], of[order]
    starts = np.flatnonzero(np.r_[True, (pairs[1:] != pairs[:-1]).any(1)])
    count = np.diff(np.r_[starts, len(pairs)])
    flat = np.zeros(len(starts), bool)
    two = count == 2
    flat[two] = np.abs(np.einsum("ij,ij->i", n[of[starts[two]]], n[of[starts[two] + 1]])) > CREASE
    return first[pairs[starts[~flat]]]


# ---- the kinds of files

def _ifc(path):
    import ifcopenshell
    import ifcopenshell.geom
    f = ifcopenshell.open(str(path))
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    want = [e for e in f.by_type("IfcProduct") if e.Representation and not any(e.is_a(k) for k in HIDDEN)]
    got, things = set(), []
    if want:
        walk = ifcopenshell.geom.iterator(settings, f, max(2, min(8, (os.cpu_count() or 2) // 2)), include=want)
        more = walk.initialize()
        while more:
            s = walk.get()
            e, g = f.by_id(s.id), s.geometry
            got.add(s.id)
            faces, ids, looks = np.array(g.faces).reshape(-1, 3), np.array(g.material_ids), []
            for n in np.unique(ids):
                m = g.materials[n] if n >= 0 else None
                c = m.diffuse.components if m is not None and hasattr(m.diffuse, "components") else m.diffuse if m is not None else None
                known = c is not None and all(v == v and 0 <= v <= 1 for v in c)
                see = m.transparency if m is not None and m.transparency == m.transparency else 0
                looks.append(((*(tuple(c) if known else GREY), 1 - min(max(see, 0), 0.9)), faces[ids == n]))
            if len(faces):
                things.append(_thing(e.Name or e.is_a()[3:], e.is_a()[3:], np.array(g.verts).reshape(-1, 3) * 1000, looks))
            more = walk.next()
    return things, Counter(e.is_a() for e in want if e.id() not in got)


def _step(path):
    from build123d import import_step
    whole, things = import_step(str(path)), []

    def walk(shape, colour, group):
        colour = shape.color or colour
        if shape.children:
            for c in shape.children:
                walk(c, colour, shape.label or group)
            return
        solids = shape.solids()
        for n, body in enumerate(solids or [shape], 1):
            if not body.faces():
                continue
            size = body.bounding_box().diagonal
            points, faces = body.tessellate(min(max(size / 2000, 0.01), 5), 0.25)
            name = shape.label or path.stem
            things.append(_thing(name if len(solids) < 2 else f"{name} ({n})", group or "Parts", [(p.X, p.Y, p.Z) for p in points],
                                 [((*(tuple(colour) if colour else (*GREY, 1.0)),), faces)]))
    walk(whole, None, None)
    return things, Counter()


def _seen(c):
    return [float(v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055) for v in c]


def _glb(path):
    raw = path.read_bytes()
    mark, version, _ = struct.unpack("<4sII", raw[:12])
    if mark != b"glTF" or version != 2:
        raise ValueError("it is no GLB file of glTF 2.0")
    doc, blob, at = None, b"", 12
    while at + 8 <= len(raw):
        size, kind = struct.unpack("<I4s", raw[at:at + 8])
        part = raw[at + 8:at + 8 + size]
        if kind == b"JSON":
            doc = json.loads(part)
        elif kind == b"BIN\0":
            blob = part
        at += 8 + size
    if missing := [e for e in doc.get("extensionsRequired", []) if e != "KHR_mesh_quantization"]:
        raise ValueError(f"it is packed in a way the viewer doesn't know: {', '.join(missing)}")
    types = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
    lost, things = Counter(), []

    def values(n):
        a = doc["accessors"][n]
        wide, kind = {"SCALAR": 1, "VEC3": 3}[a["type"]], np.dtype(types[a["componentType"]])
        if "bufferView" not in a or "sparse" in a:
            raise ValueError("it holds sparse data, which the viewer doesn't know")
        v = doc["bufferViews"][a["bufferView"]]
        if doc["buffers"][v["buffer"]].get("uri"):
            raise ValueError("its shapes are in another file")
        step = v.get("byteStride") or wide * kind.itemsize
        start = v.get("byteOffset", 0) + a.get("byteOffset", 0)
        if a["count"] < 1 or start + step * (a["count"] - 1) + wide * kind.itemsize > len(blob):
            raise ValueError("its data ends too early")
        out = np.ndarray((a["count"], wide), kind, blob, start, (step, kind.itemsize))
        return out / float(np.iinfo(kind).max) if a.get("normalized") and kind.kind != "f" else out

    def place(node):
        if "matrix" in node:
            return np.array(node["matrix"], float).reshape(4, 4).T
        x, y, z, w = node.get("rotation", (0, 0, 0, 1))
        m = np.eye(4)
        m[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                              [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * node.get("scale", (1, 1, 1))
        m[:3, 3] = node.get("translation", (0, 0, 0))
        return m

    def walk(n, above, group, deep=0):
        if deep > 200:
            raise ValueError("its parts hold each other")
        node = doc["nodes"][n]
        m = above @ place(node)
        if "mesh" in node:
            verts, looks, count = [], [], 0
            for p in doc["meshes"][node["mesh"]]["primitives"]:
                if p.get("mode", 4) != 4 or "POSITION" not in p["attributes"]:
                    lost["lines, points or strips"] += 1
                    continue
                v = values(p["attributes"]["POSITION"]).astype(float)
                f = values(p["indices"]).astype(np.int64).reshape(-1, 3) if "indices" in p else np.arange(len(v)).reshape(-1, 3)
                look = doc["materials"][p["material"]].get("pbrMetallicRoughness", {}) if "material" in p else {}
                if "baseColorTexture" in look:
                    lost["pictures on surfaces"] += 1
                c = look.get("baseColorFactor", (1, 1, 1, 1)) if "material" in p else (0.48, 0.51, 0.54, 1)
                looks.append(((*_seen(c[:3]), c[3]), f + count))
                verts.append(v @ m[:3, :3].T + m[:3, 3])
                count += len(v)
            if verts:
                v = np.concatenate(verts) * 1000
                things.append(_thing(node.get("name") or doc["meshes"][node["mesh"]].get("name") or f"Part {len(things) + 1}", group or "Parts", np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1), looks))
        for c in node.get("children", []):
            walk(c, m, node.get("name") if "mesh" not in node and deep else group, deep + 1)
    for n in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        walk(n, np.eye(4), None)
    return things, lost


def _xml(z, name):
    if z.getinfo(name).file_size > BIG:
        raise ValueError("it unpacks to too much")
    data = z.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"<\0!\0" in data or b"\0<\0!" in data:
        raise ValueError("it defines XML entities, which a 3MF has no use for")
    return ElementTree.fromstring(data)


def _3mf(path):
    core = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    with zipfile.ZipFile(path) as z:
        models = [n for n in z.namelist() if n.lower().endswith(".model")]
        main = next((n for n in models if n.lower().lstrip("/") == "3d/3dmodel.model"), models[0])
        root = _xml(z, main)
    k = {"micron": 1e-3, "millimeter": 1, "centimeter": 10, "inch": 25.4, "foot": 304.8, "meter": 1000}[root.get("unit", "millimeter")]
    colours = {b.get("id"): [b"" if not c.get("displaycolor") else bytes.fromhex(c.get("displaycolor").lstrip("#")) for c in b] for b in root.iter(core + "basematerials")}
    objects, things, lost = {o.get("id"): o for o in root.iter(core + "object")}, [], Counter()

    def place(said):
        m = np.eye(4)
        if said:
            m[:, :3] = np.array([float(v) for v in said.split()]).reshape(4, 3)
        return m  # its points are rows

    def walk(n, m, deep=0):
        if deep > 50:
            raise ValueError("its parts hold each other")
        o = objects.get(n)
        if o is None:
            lost["parts in another file of it"] += 1
            return
        mesh = o.find(core + "mesh")
        if mesh is not None:
            v = np.array([[float(p.get(a)) for a in "xyz"] for p in mesh.iter(core + "vertex")]).reshape(-1, 3)
            f = [[int(t.get(a)) for a in ("v1", "v2", "v3")] for t in mesh.iter(core + "triangle")]
            c = colours.get(o.get("pid"), [])[int(o.get("pindex", 0)):][:1]
            look = (*(x / 255 for x in c[0][:3]), c[0][3] / 255 if len(c[0]) > 3 else 1.0) if c and c[0] else (*GREY, 1.0)
            things.append(_thing(o.get("name") or f"Body {len(things) + 1}", "Bodies", (v @ m[:3, :3] + m[3, :3]) * k, [(look, f)]))
        for c in o.iter(core + "component"):
            walk(c.get("objectid"), place(c.get("transform")) @ m, deep + 1)
    for i in root.iter(core + "item"):
        walk(i.get("objectid"), place(i.get("transform")))
    return things, lost


def _stl(path):
    raw = path.read_bytes()
    n = struct.unpack("<I", raw[80:84])[0] if len(raw) >= 84 else -1
    if len(raw) == 84 + 50 * n:
        v = np.ndarray((n, 3, 3), "<f4", raw, 96, (50, 12, 4)).astype(float).reshape(-1, 3) if n else np.zeros((0, 3))
    else:
        rows = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", raw)
        if not raw.lstrip().startswith(b"solid") or not rows or len(rows) % 3:
            raise ValueError("it is no STL file")
        v = np.array(rows).astype(float)
    verts, back = np.unique(v, axis=0, return_inverse=True) if len(v) else (v, np.zeros(0, int))
    return ([_thing(path.stem, "Bodies", verts, [((*GREY, 1.0), back.reshape(-1, 3))])] if len(v) else []), Counter()


def _tube(way, radii, sides=24):
    """A closed tube along points (n x 3) with a radius at each."""
    way, verts, faces = np.asarray(way, float), [], []
    along = np.gradient(way, axis=0) if len(way) > 2 else np.repeat((way[1:] - way[:1]), 2, 0)
    along /= np.linalg.norm(along, axis=1)[:, None]
    side = np.cross(along[0], np.eye(3)[np.argmin(np.abs(along[0]))])
    angle = np.arange(sides) * 2 * math.pi / sides
    for p, d, r in zip(way, along, radii):
        side = side - d * (side @ d)
        side /= np.linalg.norm(side)
        verts.append(p + r * (np.cos(angle)[:, None] * side + np.sin(angle)[:, None] * np.cross(d, side)))
    for n in range(len(way) - 1):
        for i in range(sides):
            a, b = n * sides + i, n * sides + (i + 1) % sides
            faces += [(a, b, b + sides), (a, b + sides, a + sides)]
    last = (len(way) - 1) * sides
    for i in range(1, sides - 1):
        faces += [(0, i + 1, i), (last, last + i, last + i + 1)]
    return np.concatenate(verts), np.array(faces)


LOOKS = {"PIPE": ("Pipes", (0.62, 0.70, 0.80)), "ELBOW": ("Fittings", (0.55, 0.74, 0.76)), "BEND": ("Fittings", (0.55, 0.74, 0.76)), "TEE": ("Fittings", (0.55, 0.74, 0.76)),
         "FLANGE": ("Flanges", (0.86, 0.71, 0.45)), "VALVE": ("Valves", (0.82, 0.58, 0.55)), "INSTRUMENT": ("Instruments", (0.72, 0.66, 0.82)), "SUPPORT": ("Supports", (0.60, 0.76, 0.62))}


def _pcf(path):
    head, parts, now = {}, [], None
    for row in path.read_text(encoding="utf-8", errors="replace").splitlines():
        key, _, value = row.strip().partition(" ")
        if key == "MATERIALS":
            break
        if row[:1] in (" ", "\t"):
            if now is not None:
                now.setdefault(key, []).append(value.strip())
        elif key and (value or key.startswith("UNITS")):
            head[key], now = value.strip(), None
        elif key:
            now = {"kind": key}
            parts.append(now)
    k, bore = (25.4 if head.get(u, "MM").upper().startswith("INCH") else 1.0 for u in ("UNITS-CO-ORDS", "UNITS-BORE"))

    def point(said):
        n = [float(v) for v in said.split()]
        dn = n[3] * bore if len(n) > 3 else 0
        near = min(OUTSIDE, key=lambda d: abs(d - dn))
        return np.array(n[:3]) * k, (OUTSIDE[near] if abs(near - dn) <= max(2.5, 0.04 * dn) else dn * 1.05 or 20) / 2
    things, count, lost = [], Counter(), Counter()
    for p in parts:
        kind, ends = p["kind"], [point(v) for v in p.get("END-POINT", [])]
        group, colour = LOOKS.get(kind, LOOKS.get(kind.split("-")[0], ("Other", GREY)))
        corner = point(p["CENTRE-POINT"][0])[0] if "CENTRE-POINT" in p else None
        shapes = []
        if kind.startswith("END-"):  # where the line ends or goes on: no thing
            continue
        if len(ends) == 2 and np.linalg.norm(ends[0][0] - ends[1][0]) > 1e-6:
            (a, ra), (b, rb) = ends
            way, radii = [a, b], [ra, rb]
            if corner is not None and kind in ("ELBOW", "BEND"):
                u, v = a - corner, b - corner
                turn = math.acos(np.clip(u @ v / np.linalg.norm(u) / np.linalg.norm(v), -1, 1))
                if 1e-3 < turn < math.pi - 1e-3:  # an arc that leaves both ends along its legs
                    mid = corner + (u + v) / 2 / math.cos(turn / 2) ** 2
                    x, y, sweep = a - mid, b - mid, math.pi - turn
                    way = [mid + (math.sin(sweep * (1 - t)) * x + math.sin(sweep * t) * y) / math.sin(sweep) for t in np.linspace(0, 1, 13)]
                    radii = np.linspace(ra, rb, 13)
            if kind in ("FLANGE", "VALVE", "INSTRUMENT"):
                radii = [r * (1.75 if kind == "FLANGE" else 1.4) for r in radii]
            shapes.append(_tube(way, radii))
            for key in ("BRANCH1-POINT", "BRANCH2-POINT"):
                for end, r in map(point, p.get(key, [])):
                    start = corner if corner is not None else (a + b) / 2
                    if np.linalg.norm(end - start) > 1e-6:
                        shapes.append(_tube([start, end], [r, r]))
        elif "CO-ORDS" in p:
            at, r = point(p["CO-ORDS"][0])
            shapes.append(_tube([at - [0, 0, r + 100], at - [0, 0, r]], [r * 0.6, r * 0.6]))
        if not shapes:
            lost[kind] += 1
            continue
        count[kind] += 1
        name = p.get("NAME", [f"{kind.capitalize().replace('-', ' ')} {count[kind]}"])[0]
        shift = np.cumsum([0] + [len(v) for v, _ in shapes])
        things.append(_thing(name, group, np.concatenate([v for v, _ in shapes]), [((*colour, 1.0), np.concatenate([f + s for (_, f), s in zip(shapes, shift)]))]))
    return things, lost


READ = {".ifc": _ifc, ".step": _step, ".stp": _step, ".glb": _glb, ".3mf": _3mf, ".stl": _stl, ".pcf": _pcf}


def build(path) -> dict:
    """What the page needs: {"name", "units": "mm", "origin", "size", "things": [{"name", "group", "verts": corners from the origin (float32), "looks": [[colour,
    triangles (uint32)]], "edges": pairs of corners (uint32)}], "not_shown": {what: how many}}; the numbers as base64, little end first."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"there is no file {path}")
    try:
        if path.suffix.lower() in (".ifc", ".step", ".stp"):
            with open(path, "rb") as fh:
                fh.seek(max(0, path.stat().st_size - 4096))
                if b"END-ISO-10303-21" not in fh.read():
                    raise ValueError("it ends too early")
        things, lost = READ[path.suffix.lower()](path)
    except Exception as e:  # noqa: BLE001  a broken file can fail in any way in the readers
        raise ValueError(f"{path.name} can't be read: {str(e)[:300] or type(e).__name__}") from e
    ok = []
    for t in things:
        v, looks = t["verts"], [(c, f) for c, f in t["looks"] if len(f)]
        if not looks or not np.isfinite(v).all() or min(f.min() for _, f in looks) < 0 or max(f.max() for _, f in looks) >= len(v):
            lost["broken shapes"] += 1
            continue
        ok.append({**t, "looks": looks})
    if not ok:
        raise ValueError(f"{path.name} holds nothing to show" + (f", only {', '.join(sorted(lost))}" if lost else ""))
    if (count := sum(len(f) for t in ok for _, f in t["looks"])) > MOST:
        raise ValueError(f"{path.name} is too large for the viewer: {count:,} triangles, and it takes {MOST:,}")
    low, high = np.min([t["verts"].min(0) for t in ok], 0), np.max([t["verts"].max(0) for t in ok], 0)
    pack = lambda a, kind: base64.b64encode(np.ascontiguousarray(a, kind).tobytes()).decode()  # noqa: E731
    return {"name": path.name, "units": "mm", "origin": low.tolist(), "size": (high - low).tolist(), "triangles": count, "not_shown": dict(lost),
            "things": [{"name": t["name"], "group": t["group"], "verts": pack(t["verts"] - low, "<f4"), "looks": [[[round(float(x), 3) for x in c], pack(f, "<u4")] for c, f in t["looks"]],
                        "edges": pack(_edges(t["verts"] - low, np.concatenate([f for _, f in t["looks"]])), "<u4")} for t in ok]}


def load(path) -> dict:
    """build() in a process of its own."""
    from . import system
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f"there is no file {path}")
    with tempfile.TemporaryDirectory(prefix="unified-3d-view-") as tmp:
        out = Path(tmp) / "model.json"
        try:
            run = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), str(path), str(out)], capture_output=True, timeout=LIMIT, stdin=subprocess.DEVNULL,
                                 cwd=tmp, creationflags=system.NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise ValueError(f"{path.name} took longer than {LIMIT // 60} minutes to read") from None
        if not out.is_file():
            raise ValueError(f"{path.name} can't be read: the reader stopped ({run.returncode})")
        got = json.loads(out.read_text(encoding="utf-8"))
    if "error" in got:
        raise ValueError(got["error"])
    return got


if __name__ == "__main__":
    try:
        made = build(sys.argv[1])
    except ValueError as e:
        made = {"error": str(e)}
    Path(sys.argv[2]).write_text(json.dumps(made, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
