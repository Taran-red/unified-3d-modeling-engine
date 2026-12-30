"""The checks' own reading of GLB and 3MF files: is everything in them, with its name, its size and its place, and nothing else? The files are read
from their bytes; no code is shared with glb.py or threemf.py."""
import json
import struct

import numpy as np

TOL_MM, TOL_SHARE = 0.1, 2e-3
KINDS = {5121: "<u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDE = {"SCALAR": 1, "VEC3": 3}


def volume(verts, faces):
    """With its sign: a body whose faces look inward has less than nothing."""
    p = np.asarray(verts, float)
    p = p - p.mean(0)
    a, b, c = (p[np.asarray(faces)[:, i]] for i in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def area(verts, faces):
    a, b, c = (np.asarray(verts, float)[np.asarray(faces)[:, i]] for i in range(3))
    return float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2)


def differs(got, wanted):
    """Why two meshes aren't the same thing in the same place, or None."""
    (gv, gf), (wv, wf) = got, wanted
    off = max(np.abs(gv[np.unique(gf)].min(0) - wv[np.unique(wf)].min(0)).max(), np.abs(gv[np.unique(gf)].max(0) - wv[np.unique(wf)].max(0)).max())
    if off > TOL_MM:
        return f"it is up to {off:.1f} mm from its size or place in the model"
    a, b = area(gv, gf), area(wv, wf)
    if abs(a - b) > TOL_SHARE * b:
        return f"it has {a / 1e6:.4f} m2 of surface, the model {b / 1e6:.4f}"
    a, b = volume(gv, gf), volume(wv, wf)
    if abs(a - b) > max(TOL_SHARE * abs(b), TOL_MM * area(wv, wf) * 1e-3):
        return f"it holds {a / 1e9:.5f} m3, the model {b / 1e9:.5f}"
    return None


def _compare(found, wanted):
    problems = []
    for key, (name, verts, faces) in wanted.items():
        if key not in found:
            problems.append(f"{name or key} is missing")
            continue
        said, *mesh = found[key]
        if said != (name or key):
            problems.append(f"{name or key} is called {said!r}")
        why = differs(mesh, (np.asarray(verts, float), np.asarray(faces)))
        if why:
            problems.append(f"{name or key}: {why}")
    return problems + [f"{found[k][0]} isn't in the model" for k in found if k not in wanted]


def _turned(q):
    x, y, z, w = q
    return np.array([(1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)), (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
                     (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y))])


def _glb_things(raw):
    if len(raw) < 28 or raw[:4] != b"glTF" or struct.unpack_from("<II", raw, 4) != (2, len(raw)):
        raise ValueError("it isn't a whole GLB file")
    size, kind = struct.unpack_from("<I4s", raw, 12)
    doc = json.loads(raw[20:20 + size].decode("utf-8"))
    at = 20 + size
    held, kind2 = struct.unpack_from("<I4s", raw, at)
    data = raw[at + 8:at + 8 + held]
    if kind != b"JSON" or kind2 != b"BIN\0" or len(data) != held or doc["buffers"][0]["byteLength"] > held:
        raise ValueError("its parts don't have the lengths they say")

    def numbers(i):
        a = doc["accessors"][i]
        v = doc["bufferViews"][a["bufferView"]]
        n = a["count"] * WIDE[a["type"]]
        out = np.frombuffer(data, KINDS[a["componentType"]], n, v["byteOffset"] + a.get("byteOffset", 0)).reshape(-1, WIDE[a["type"]])
        if out.nbytes > v["byteLength"] or ("min" in a and not (np.allclose(out.min(0), a["min"]) and np.allclose(out.max(0), a["max"]))):
            raise ValueError("a list of numbers in it isn't what it says")
        return out
    found = {}

    def walk(i, turn, move):
        n = doc["nodes"][i]
        move = move + turn @ np.array(n.get("translation", (0, 0, 0)), float)
        turn = turn @ _turned(n.get("rotation", (0, 0, 0, 1)))
        if "mesh" in n:
            key = n.get("extras", {}).get("id", n.get("name"))
            if key in found:
                raise ValueError(f"{key} is in it twice")
            verts, faces, before = [], [], 0
            for p in doc["meshes"][n["mesh"]]["primitives"]:
                v = numbers(p["attributes"]["POSITION"]).astype(float) @ turn.T + move
                f = numbers(p["indices"]).astype(np.int64).reshape(-1, 3)
                if f.max() >= len(v):
                    raise ValueError(f"{key} uses corners it doesn't have")
                verts.append(v)
                faces.append(f + before)
                before += len(v)
            v = np.concatenate(verts) * 1000
            found[key] = (n.get("name"), np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1), np.concatenate(faces))  # y up in the file, z up in the model
        for c in n.get("children", []):
            walk(c, turn, move)
    for i in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        walk(i, np.eye(3), np.zeros(3))
    return found


def glb(path, wanted):
    """wanted: {key: (name, corners in mm, triangles)}. Returns (problems, what was found)."""
    try:
        found = _glb_things(path.read_bytes())
    except (OSError, ValueError, KeyError, IndexError, struct.error) as exc:
        return [f"{path.name}: {exc or type(exc).__name__}"], {"things": 0}
    return _compare(found, wanted), {"file": path.name, "bytes": path.stat().st_size, "things": len(found), "triangles": int(sum(len(f) for _, _, f in found.values()))}


def files(folder, outputs, shapes, tessellated):
    """{check: (problems, more)} of the GLB and 3MF files a part or assembly job asks for, against the solids of its STEP file: shapes {name: solid}."""
    from pathlib import Path
    out, stem = {}, Path(outputs["model"]).stem
    wanted = {name: (name, *tessellated(s)) for name, s in shapes.items()} if outputs.get("glb") or outputs.get("3mf") else {}
    if outputs.get("glb"):
        out["glb"] = glb(folder / f"{stem}.glb", wanted)
    if outputs.get("3mf"):
        out["3mf"] = threemf(folder / f"{stem}.3mf", wanted)
    return out


def threemf(path, wanted):
    """The same for a 3MF file, whose bodies are known by their names. Every body has to be closed."""
    import lib3mf
    try:
        model = lib3mf.get_wrapper().CreateModel()
        reader = model.QueryReader("3mf")
        reader.SetStrictModeActive(True)
        reader.ReadFromFile(str(path))
        unit, items, found, problems = model.GetUnit(), model.GetBuildItems(), {}, []
        while items.MoveNext():
            item = items.GetCurrent()
            body = model.GetMeshObjectByID(item.GetObjectResource().GetResourceID())
            t = np.array([list(row) for row in item.GetObjectTransform().Fields], float)
            v = np.array([list(p.Coordinates) for p in body.GetVertices()], float) @ t[:3] + t[3]
            name = body.GetName()
            if name in found:
                problems.append(f"{name} is in it twice")
            if not body.IsManifoldAndOriented():
                problems.append(f"{name}: its mesh isn't closed")
            found[name] = (name, v, np.array([list(f.Indices) for f in body.GetTriangleIndices()]))
    except Exception as exc:  # the library has errors of its own kinds
        return [f"{path.name}: {exc}"], {"bodies": 0}
    if unit != lib3mf.ModelUnit.MilliMeter:
        problems.append(f"it isn't in millimetres (unit {unit})")
    named = {w[0]: w for w in wanted.values()}
    return problems + _compare(found, named), {"file": path.name, "bytes": path.stat().st_size, "bodies": len(found)}
