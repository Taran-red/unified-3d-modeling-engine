"""A model as one GLB file (glTF 2.0, https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html), which web browsers and phones can show.
Plain numbers and numpy, no Blender and no IFC: the worker uses it for buildings, sidecar/ for parts and assemblies.

Each thing is a node of its own with its name and, in extras.id, the key it was given (an IFC GlobalId). glTF is in metres with Y up, so a node
above them all turns the model upright; each mesh is stored round its own middle, since 32-bit numbers are too coarse far from the origin.
The reader for checks is meshcheck.py, which shares no code with this."""
import json
import struct

import numpy as np

UPRIGHT = [-(0.5 ** 0.5), 0.0, 0.0, 0.5 ** 0.5]  # a quarter turn round x: the model's z becomes the viewer's y
GREY = (0.72, 0.74, 0.76)


def _linear(c):
    """A colour as seen (sRGB) as glTF wants it (linear)."""
    return [round(float(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4), 5) for v in c]


def write(path, things):
    """things: {key: {"name", "verts" (n x 3, mm, z up), "faces" (m x 3), and when known "colour" (r, g, b from 0 to 1) and "alpha",
    or, for a thing of several materials, "looks" [(colour, alpha)] and "look_of" (which of them each face has)}}."""
    things = {k: t for k, t in things.items() if len(t["faces"])}
    if not things:
        raise ValueError("there is nothing to put in the GLB file")
    blob, views, accessors, meshes, nodes, materials, looks = bytearray(), [], [], [], [{"name": "model", "rotation": UPRIGHT, "children": []}], [], {}

    def put(array, target):
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": array.nbytes, "target": target})
        blob.extend(array.tobytes())
        blob.extend(b"\0" * (-len(blob) % 4))
        return len(views) - 1
    for key, t in things.items():
        verts, faces = np.asarray(t["verts"], float) / 1000, np.asarray(t["faces"])
        middle = (verts.min(0) + verts.max(0)) / 2
        near = (verts - middle).astype("<f4")
        accessors.append({"bufferView": put(near, 34962), "componentType": 5126, "count": len(near), "type": "VEC3",
                          "min": near.min(0).tolist(), "max": near.max(0).tolist()})
        at, primitives = len(accessors) - 1, []
        look_of = np.asarray(t["look_of"]) if t.get("looks") else np.zeros(len(faces), int)
        for n, (colour, alpha) in enumerate(t.get("looks") or [(t.get("colour"), t.get("alpha", 1.0))]):
            index = faces[look_of == n].astype("<u2" if len(verts) < 65535 else "<u4").ravel()
            if not len(index):
                continue
            look = (*_linear(colour or GREY), round(float(alpha), 3))
            if look not in looks:
                looks[look] = len(materials)
                materials.append({"pbrMetallicRoughness": {"baseColorFactor": list(look), "metallicFactor": 0.0, "roughnessFactor": 0.8}, "doubleSided": True,
                                  **({"alphaMode": "BLEND"} if look[3] < 1 else {})})
            accessors.append({"bufferView": put(index, 34963), "componentType": 5123 if index.dtype.itemsize == 2 else 5125, "count": len(index), "type": "SCALAR"})
            primitives.append({"attributes": {"POSITION": at}, "indices": len(accessors) - 1, "material": looks[look]})
        meshes.append({"name": t["name"] or key, "primitives": primitives})
        nodes[0]["children"].append(len(nodes))
        nodes.append({"name": t["name"] or key, "mesh": len(meshes) - 1, "translation": middle.tolist(), "extras": {"id": key}})
    doc = {"asset": {"version": "2.0", "generator": "Unified 3D Modeling Engine"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes, "meshes": meshes,
           "materials": materials, "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    said = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    said += b" " * (-len(said) % 4)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, 28 + len(said) + len(blob)))
        fh.write(struct.pack("<I4s", len(said), b"JSON") + said + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    return {"file": path.name, "things": len(things)}
