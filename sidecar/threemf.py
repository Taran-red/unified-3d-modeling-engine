"""Parts as a 3MF file for 3D printing (core specification: https://github.com/3MFConsortium/spec_core): unlike an STL it says that it is in
millimetres, keeps each body's name, and holds closed bodies only. meshcheck.py reads it back with the 3MF Consortium's own library."""
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np

FINE_MM, FINE_RAD = 0.05, 0.1
SAME = 1e-5  # mm: corners of two faces this close are one corner
TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')


COLOURS = [(0.62, 0.70, 0.80), (0.86, 0.71, 0.45), (0.60, 0.76, 0.62), (0.82, 0.58, 0.55), (0.72, 0.66, 0.82), (0.55, 0.74, 0.76), (0.80, 0.80, 0.62)]


def out(folder, outputs, shapes):
    """The GLB and 3MF files a part or assembly job asks for. shapes: {name: (what it is, solid)}, one colour to each kind of thing."""
    stem, kinds = Path(outputs["model"]).stem, list(dict.fromkeys(of for of, _ in shapes.values()))
    things = {name: dict(zip(("name", "verts", "faces", "colour"), (name, *mesh(s), COLOURS[kinds.index(of) % len(COLOURS)]))) for name, (of, s) in shapes.items()}
    if outputs.get("glb"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
        import glb
        glb.write(folder / f"{stem}.glb", things)
    if outputs.get("3mf"):
        write(folder / f"{stem}.3mf", things)


def mesh(shape):
    """A solid of the CAD kernel as (corners in mm, triangles), its faces sewn at their edges."""
    points, faces = shape.tessellate(FINE_MM, FINE_RAD)
    return sewn(np.array([(p.X, p.Y, p.Z) for p in points]), np.array(faces))


def sewn(verts, faces):
    _, first, back = np.unique(np.round(np.asarray(verts, float) / SAME).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    faces = back.reshape(-1)[np.asarray(faces)]
    keep = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 2] != faces[:, 0])
    return np.asarray(verts, float)[first], faces[keep]


def closed(faces):
    """Is every edge shared by two triangles that go round the same way?"""
    a = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    there, back = (np.unique(e, axis=0, return_counts=True) for e in (a, a[:, ::-1]))
    return len(faces) > 3 and np.array_equal(there[0], back[0]) and np.array_equal(there[1], back[1])


def write(path, things):
    """things: {key: {"name", "verts" in mm, "faces"}}, one body each."""
    objects, items = [], []
    for n, (key, t) in enumerate(things.items(), 1):
        verts, faces = sewn(t["verts"], t["faces"])
        if not closed(faces):
            raise ValueError(f"{t['name']}: its mesh isn't closed, so it can't be printed")
        objects.append(f'<object id="{n}" type="model" name={quoteattr(t["name"])}><mesh><vertices>' + "".join(f'<vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>' for x, y, z in verts)
                       + "</vertices><triangles>" + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in faces) + "</triangles></mesh></object>")
        items.append(f'<item objectid="{n}"/>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("3D/3dmodel.model", '<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
                   f'<resources>{"".join(objects)}</resources><build>{"".join(items)}</build></model>')
    return {"file": path.name, "bodies": len(items)}
