"""One presentation picture of a finished model: sun, sky, shadows, and colours by what a thing is made of, else by its class.
Run by unified_3d_modeling_engine/renders.py in its own background Blender: blender -b --python present.py -- <folder>
(settings.json in, picture.png and result.json out). It only reads the model. Meant for computers without a graphics
card: the processor renders, on few threads, with few samples, a denoiser and a time limit."""
import json
import math
import re
import sys
import time
import traceback
from pathlib import Path

import numpy as np

VIEWS = {"front_right": (1.0, -1.5, 0.22), "front_left": (-1.0, -1.5, 0.22),
         "back_right": (1.0, 1.5, 0.22), "back_left": (-1.0, 1.5, 0.22)}  # from the building towards the viewer
FIELD = math.radians(40)  # the camera's angle across the picture
MARGIN = 1.12
# class prefix: colour (linear r, g, b), roughness, metallic; the first match wins
MATERIALS = (("IfcSlab ROOF", (0.23, 0.065, 0.04), 0.8, 0), ("IfcRoof", (0.23, 0.065, 0.04), 0.8, 0),
             ("IfcWindow", (0.05, 0.10, 0.14), 0.08, 0), ("IfcCurtainWall", (0.05, 0.10, 0.14), 0.08, 0),
             ("IfcDoor", (0.16, 0.07, 0.03), 0.5, 0), ("IfcWall", (0.72, 0.68, 0.60), 0.9, 0),
             ("IfcSlab", (0.38, 0.37, 0.35), 0.9, 0), ("IfcStair", (0.42, 0.30, 0.17), 0.7, 0), ("IfcRamp", (0.38, 0.37, 0.35), 0.9, 0),
             ("IfcRailing", (0.10, 0.10, 0.11), 0.4, 0), ("IfcColumn", (0.24, 0.27, 0.31), 0.5, 0),
             ("IfcBeam", (0.24, 0.27, 0.31), 0.5, 0), ("IfcMember", (0.24, 0.27, 0.31), 0.5, 0),
             ("IfcPipe", (0.12, 0.30, 0.24), 0.4, 0), ("IfcValve", (0.45, 0.07, 0.04), 0.4, 0),
             ("IfcFurni", (0.35, 0.22, 0.12), 0.7, 0))
OTHER = ("other", (0.42, 0.44, 0.46), 0.5, 0)
# words in a material's name (small letters): how it looks. Steel here is painted or galvanised, so not a bare metal; the first match wins
LOOKS = ((r"stainless|\b1\.4\d{3}\b|\b3(04|16)l?\b", ("stainless", (0.56, 0.57, 0.58), 0.35, 1)), (r"alumin", ("aluminium", (0.91, 0.92, 0.92), 0.4, 1)),
         (r"copper", ("copper", (0.93, 0.64, 0.54), 0.35, 1)), (r"sandwich|cladding|sheet|trapezoid", ("sheet", (0.52, 0.55, 0.57), 0.45, 0)),
         (r"concrete|beton|screed|\bc\d+/\d+", ("concrete", (0.29, 0.28, 0.26), 0.9, 0)), (r"brick|masonry|clay", ("brick", (0.31, 0.08, 0.045), 0.9, 0)),
         (r"timber|wood|glulam|plywood|\b(gl|c|d)\d\d[hc]?\b", ("timber", (0.40, 0.21, 0.08), 0.7, 0)),
         (r"steel|\b[sp]\d{3}|\ba(36|53|106|992)\b|iron", ("steel", (0.25, 0.27, 0.30), 0.5, 0)), (r"\b(u?pvc|pp|pe|hdpe|abs)\b|plastic", ("plastic", (0.33, 0.35, 0.37), 0.5, 0)),
         (r"gypsum|plaster|render", ("plaster", (0.68, 0.66, 0.61), 0.9, 0)), (r"asphalt|bitumen", ("asphalt", (0.05, 0.05, 0.05), 0.95, 0)))
OWN = ("IfcWindow", "IfcCurtainWall", "IfcSlab ROOF", "IfcRoof")  # their class says more than their material, which is often only the frame's
PAINTED = ("IfcPipe", "IfcValve", "IfcRailing")  # steel in these is told apart by the paint of their class
HIDDEN = ("IfcOpeningElement", "IfcVirtualElement", "IfcAnnotation", "IfcSpace", "IfcSpatialZone", "IfcExternalSpatialElement", "IfcGrid", "IfcSite")


def camera(pts, view, aspect, field):
    """Where to stand so that all points (m) just fit: (eye, 3x3 with the picture's right, up and towards-viewer axes)."""
    back = np.array(view, float) / np.linalg.norm(view)
    right = np.cross((0, 0, 1), back)
    right /= np.linalg.norm(right)
    turn = np.stack([right, np.cross(back, right), back], axis=1)
    middle = (pts.min(axis=0) + pts.max(axis=0)) / 2
    seen = (pts - middle) @ turn
    across = math.tan(field / 2)
    away = max((abs(seen[:, 0]) * MARGIN / across + seen[:, 2]).max(),
               (abs(seen[:, 1]) * MARGIN * aspect / across + seen[:, 2]).max())
    return middle + back * away, turn


def paint(kind, materials):
    """How a thing looks: by its material when the name says something, else by its class ("IfcSlab ROOF")."""
    own = next((m for m in MATERIALS if kind.startswith(m[0])), OTHER)
    if kind.startswith(OWN):
        return own
    like = next((look for name in materials for words, look in LOOKS if re.search(words, (name or "").lower())), own)
    return own if like[0] == "steel" and kind.startswith(PAINTED) else like


def step(i):
    """How far (m) the faces of thing number i are drawn in: under 2 mm, and never what its neighbours in the list get."""
    return 0.0003 + 0.0015 * ((i * 0.618034) % 1)


def drawn_in(co, faces, by):
    """The corners (m) with every face moved in by that much. Two things with faces in one place (walls at a corner) would turn black there."""
    at, which = np.unique(np.round(co, 6), axis=0, return_inverse=True)
    which = which.reshape(-1)
    lhs, rhs = np.zeros((len(at), 3, 3)), np.zeros((len(at), 3))
    count = np.array([len(f) for f in faces])
    if not len(count):
        return np.array(co, float)
    first = np.concatenate([[0], np.cumsum(count)[:-1]])
    loop = which[np.concatenate([np.asarray(f, int) for f in faces])]
    turn = np.arange(len(loop)) + 1
    turn[first + count - 1] = first
    face = np.repeat(np.arange(len(count)), count)
    n = np.zeros((len(count), 3))
    base = at[loop[first]][face]  # near the face, so that far from the origin nothing is lost
    np.add.at(n, face, np.cross(at[loop] - base, at[loop[turn]] - base))
    size = np.linalg.norm(n, axis=1)
    n[size > 0] /= size[size > 0, None]
    np.add.at(lhs, loop, n[face][:, :, None] * n[face][:, None, :])
    np.add.at(rhs, loop, n[face])
    move = -by * (np.linalg.pinv(lhs, rcond=0.02, hermitian=True) @ rhs[:, :, None])[:, :, 0]
    far = np.linalg.norm(move, axis=1)
    move *= np.minimum(1, 3 * by / np.maximum(far, 1e-12))[:, None]
    return np.asarray(co, float) + move[which]


def styled(rgba):
    """A colour another program gave a surface (as on a screen, with its opacity), as ours; see-through things look like glass."""
    c = [min(max(x, 0.0), 1.0) for x in rgba]
    line = tuple(round(min(max(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4, 0.01), 0.93), 4) for x in c[:3])
    if c[3] < 0.9:
        return next(m for m in MATERIALS if m[0] == "IfcWindow")
    return ("style " + " ".join(f"{x:.3f}" for x in line), line, 0.6, 0)


def material(entry):
    import bpy
    name, colour, rough, metal = entry
    m = bpy.data.materials.get(f"present {name}") or bpy.data.materials.new(f"present {name}")
    m.use_nodes = True
    node = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    node.inputs["Base Color"].default_value = (*colour, 1)
    node.inputs["Roughness"].default_value = rough
    node.inputs["Metallic"].default_value = metal
    return m


def settle(mesh, by):
    """Draw a mesh in, a thin one by less."""
    if not len(mesh.polygons):
        return
    co = np.empty(3 * len(mesh.vertices))
    mesh.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    mesh.calc_loop_triangles()
    tri = np.empty(3 * len(mesh.loop_triangles), np.int64)
    mesh.loop_triangles.foreach_get("vertices", tri)
    a, b, c = (co[tri.reshape(-1, 3)[:, i]] - co[0] for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2
    thick = 2 * abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6) / max(area, 1e-12)  # of a plate or a pipe's wall
    mesh.vertices.foreach_set("co", drawn_in(co, [p.vertices[:] for p in mesh.polygons], min(by, 0.1 * thick)).ravel())
    mesh.update()


def load(model):
    """The model's visible objects through Bonsai, each in its colours: those of the model's own surface styles, else by material and class."""
    import bpy
    import ifcopenshell
    import ifcopenshell.util.element as ue
    from common import load_model
    load_model(model)
    ifc, shown, done = ifcopenshell.open(str(model)), [], set()
    for o in bpy.data.objects:
        props = getattr(o, "BIMObjectProperties", None)
        e = ifc.by_id(props.ifc_definition_id) if props and props.ifc_definition_id else None
        if o.type != "MESH" or e is None or not e.is_a("IfcProduct") or e.is_a() in HIDDEN:
            o.hide_render = True
            continue
        kind = f"{e.is_a()} {getattr(e, 'PredefinedType', None) or ''}"
        plain = material(paint(kind, [m.Name for m in ue.get_materials(e)]))
        if o.data.name not in done:  # things of one type share their mesh
            done.add(o.data.name)
            if any(o.data.materials):
                for i, m in enumerate(o.data.materials):
                    o.data.materials[i] = material(styled(m.diffuse_color)) if m else plain
            else:
                o.data.materials.clear()
                o.data.materials.append(plain)
                o.data.polygons.foreach_set("material_index", [0] * len(o.data.polygons))
            settle(o.data, step(len(done)))
        o.hide_render = False
        shown.append(o)
    return shown


def stage(pts, view, aspect):
    """Ground, sun, sky and camera."""
    import bpy
    from mathutils import Matrix, Vector
    sc = bpy.context.scene

    def add(name, data):
        o = bpy.data.objects.new(name, data)
        sc.collection.objects.link(o)
        return o

    eye, turn = camera(pts, view, aspect, FIELD)
    size = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
    cam = add("present camera", bpy.data.cameras.new("present camera"))
    cam.data.angle = FIELD
    cam.data.clip_end = size * 200
    cam.matrix_world = Matrix.Translation(Vector(eye)) @ Matrix(turn.tolist()).to_4x4()
    sc.camera = cam
    x, y, z = (pts.min(axis=0) + pts.max(axis=0)) / 2
    z, r = float(pts[:, 2].min()) - 0.005, size * 60
    ground = bpy.data.meshes.new("present ground")
    ground.from_pydata([(x - r, y - r, z), (x + r, y - r, z), (x + r, y + r, z), (x - r, y + r, z)], [], [(0, 1, 2, 3)])
    ground.materials.append(material(("ground", (0.20, 0.23, 0.14), 1.0, 0)))
    add("present ground", ground)
    sun = add("present sun", bpy.data.lights.new("present sun", "SUN"))
    sun.data.energy, sun.data.angle, sun.data.color = 3.5, math.radians(1.5), (1.0, 0.93, 0.82)
    # From beside the viewer, so that one side of the building is lit and the other shaded.
    to_sun = Vector(turn[:, 2] * 0.8 - turn[:, 0] * 0.9)
    to_sun.z = 1.0
    sun.rotation_mode = "QUATERNION"
    sun.rotation_quaternion = to_sun.to_track_quat("Z", "Y")
    world = bpy.data.worlds.new("present sky")
    world.use_nodes = True
    sky = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    sky.inputs["Color"].default_value = (0.50, 0.68, 0.95, 1)
    sky.inputs["Strength"].default_value = 0.8
    sc.world = world


def shoot(path, s):
    """Render, and say whether there is anything on the picture."""
    import bpy
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    c = sc.cycles
    c.device, c.samples, c.time_limit = "CPU", s["samples"], s["time_limit_s"]
    c.use_adaptive_sampling, c.adaptive_threshold = True, 0.05
    c.use_denoising, c.denoiser = True, "OPENIMAGEDENOISE"
    c.max_bounces, c.caustics_reflective, c.caustics_refractive = 4, False, False
    sc.render.threads_mode, sc.render.threads = "FIXED", s["threads"]
    sc.render.resolution_x, sc.render.resolution_y = s["size"]
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(path))
    px = np.empty(len(img.pixels), dtype=np.float32)
    img.pixels.foreach_get(px)
    w, h = s["size"]
    inner = px.reshape(h, w, 4)[h // 4:3 * h // 4, w // 4:3 * w // 4, :3].mean(axis=2)
    spread = float(np.percentile(inner, 98) - np.percentile(inner, 2))
    return spread > 0.1, f"light and dark in the middle of the picture differ by {spread:.2f}"


def main(folder):
    start, out = time.time(), {"ok": False}
    try:
        s = json.loads((folder / "settings.json").read_text(encoding="utf-8"))
        shown = load(s["model"])
        if not shown:
            raise ValueError("the model has nothing to show")
        from common import corners
        stage(corners(shown), VIEWS[s["view"]], s["size"][0] / s["size"][1])
        loaded = time.time() - start
        ok, detail = shoot(folder / "picture.png", s)
        out = {"ok": ok, "detail": detail, "parts": len(shown), "load_seconds": round(loaded, 1)}
    except Exception:
        out = {"ok": False, "detail": traceback.format_exc()[-1200:]}
    out["seconds"] = round(time.time() - start, 1)
    pending = folder / "result.writing"
    pending.write_text(json.dumps(out), encoding="utf-8")
    pending.replace(folder / "result.json")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main(Path(sys.argv[sys.argv.index("--") + 1]))
