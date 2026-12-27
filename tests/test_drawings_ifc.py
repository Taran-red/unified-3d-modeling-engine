"""TrueNorth and door swings end to end with the real ifcopenshell.draw: build a small model with blender/elements.py,
draw it with blender/drawings.py and measure the SVGs with blender/drawcheck.py (what the verifier uses).

Needs IfcOpenShell 0.9 (Bonsai's version) in the test's Python; skipped otherwise. The server's own environment has
0.8 for STEP reading, so on a normal install these tests skip and the Blender end-to-end jobs cover the same ground.
"""
import importlib
import json
import re
import sys
from pathlib import Path
from xml.dom import minidom

import pytest

ifcopenshell = pytest.importorskip("ifcopenshell")
if tuple(int(x) for x in ifcopenshell.version.split(".")[:2]) < (0, 9):
    pytest.skip(f"needs IfcOpenShell 0.9 (this is {ifcopenshell.version})", allow_module_level=True)
pytest.importorskip("ifcopenshell.draw")

import numpy as np  # noqa: E402
import ifcopenshell.api as api  # noqa: E402

for _m in ("project", "unit", "context", "root", "aggregate", "spatial", "geometry", "georeference", "type"):
    importlib.import_module(f"ifcopenshell.api.{_m}")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import drawcheck as dc  # noqa: E402
import drawings  # noqa: E402
import elements  # noqa: E402
from common import Resolver, matrix_mm  # noqa: E402

SCALE = 50


def build(true_north=None, doors=()):
    """A 6 x 4 m room of 200 mm walls (south wall first, walls run anticlockwise) with the given swing doors."""
    ifc = api.project.create_file(version="IFC4")
    project = api.root.create_entity(ifc, ifc_class="IfcProject", name="t")
    api.unit.assign_unit(ifc, units=[api.unit.add_si_unit(ifc, unit_type="LENGTHUNIT", prefix="MILLI")])
    model = api.context.add_context(ifc, context_type="Model")
    body = api.context.add_context(ifc, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW",
                                   parent=model)
    if true_north is not None:
        api.georeference.edit_true_north(ifc, true_north=true_north)
    site = api.root.create_entity(ifc, ifc_class="IfcSite")
    building = api.root.create_entity(ifc, ifc_class="IfcBuilding")
    storey = api.root.create_entity(ifc, ifc_class="IfcBuildingStorey", name="Ground")
    api.geometry.edit_object_placement(ifc, product=storey, matrix=matrix_mm([0, 0, 0]), is_si=True)
    storey.Elevation = 0.0
    api.aggregate.assign_object(ifc, relating_object=project, products=[site])
    api.aggregate.assign_object(ifc, relating_object=site, products=[building])
    api.aggregate.assign_object(ifc, relating_object=building, products=[storey])
    aliases = {"g": storey}
    corners = [(0, 0), (6000, 0), (6000, 4000), (0, 4000)]
    for i, (a, b) in enumerate(zip(corners, corners[1:] + corners[:1])):
        aliases[f"w{i}"] = elements.wall(ifc, Resolver(ifc, {}, aliases), body, {
            "name": f"W{i}", "start_mm": list(a), "end_mm": list(b), "thickness_mm": 200, "height_mm": 2700,
            "container": "$g", "align": "left"})
    made = []
    for d in doors:
        f = {"name": d["name"], "host": d.get("host", "$w0"), "offset_mm": d["offset"], "width_mm": d.get("width", 900),
             "height_mm": 2100, "fill": {"ifc_class": "IfcDoor", "operation_type": d["op"], "opens_to": d["side"]}}
        made.append((elements.opening(ifc, Resolver(ifc, {}, aliases), body, f), d))
    return ifc, storey, made


def draw(ifc, tmp_path, views=("plans", "elevations")):
    return drawings.make(ifc, tmp_path, {"views": list(views), "scale": SCALE}, "t-r1", "t.ifc")


def view_group(path):
    doc = minidom.parse(str(path))
    tops = [g for g in doc.documentElement.childNodes if g.nodeType == 1 and g.tagName == "g"
            and g.getAttribute("class") in ("IfcBuildingStorey", "section")]
    assert len(tops) == 1
    return doc, tops[0]


def plane_axes(group):
    m = np.array(json.loads(group.getAttribute("ifc:plane")))
    return m[:3, 0], m[:3, 1], m[:3, 2]


def plan_offsets(group):
    """The serializer's own paper offset (fine for a test; the verifier fits it from the walls instead)."""
    m3 = json.loads(group.getAttribute("ifc:matrix3"))
    return m3[0][2], m3[1][2]


def local_box(el):
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", False)
    v = np.array(ifcopenshell.geom.create_shape(s, el).geometry.verts).reshape(-1, 3) * 1000
    return v.min(0), v.max(0)


def placement(el):
    import ifcopenshell.util.placement as up
    return np.array(up.get_local_placement(el.ObjectPlacement), dtype=float)  # mm model: already mm


def test_without_true_north_names_and_no_arrow(tmp_path):
    ifc, _, _ = build()
    info = draw(ifc, tmp_path)
    assert "true_north_deg" not in info
    names = sorted(v["name"] for v in info["views"] if v["kind"] == "elevation")
    assert names == ["East elevation", "North elevation", "South elevation", "West elevation"]
    plan = next(v for v in info["views"] if v["kind"] == "plan")
    doc, g = view_group(tmp_path / plan["file"])
    u, w, _ = plane_axes(g)
    assert dc.north_arrows(doc.documentElement, u, w, dc.model_north(ifc)) == ([], [])
    assert "north_arrow" not in plan and "blender-mcp-north" not in (tmp_path / plan["file"]).read_text("utf-8")


@pytest.mark.parametrize("north", [30.0, -100.0, 0.0])
def test_true_north_names_elevations_and_draws_the_arrow(tmp_path, north):
    ifc, _, _ = build(true_north=north)
    info = draw(ifc, tmp_path)
    assert info["true_north_deg"] == pytest.approx(north)
    tn = dc.model_north(ifc)
    elevations = [v for v in info["views"] if v["kind"] == "elevation"]
    assert len({v["name"] for v in elevations}) == 4
    for v in elevations:  # each name worked out again from the camera's own axis
        _, g = view_group(tmp_path / v["file"])
        back = plane_axes(g)[2]
        assert v["name"] == dc.compass_name(back[:2], tn)[0] + " elevation"
        assert v["file"] == f"drawing-{drawings.slug(v['name'])}.svg"
    plan = next(v for v in info["views"] if v["kind"] == "plan")
    doc, g = view_group(tmp_path / plan["file"])
    u, w, _ = plane_axes(g)
    problems, rows = dc.north_arrows(doc.documentElement, u, w, tn)
    assert problems == [] and len(rows) == 1 and abs(rows[0]["error_deg"]) < 0.01
    # true north at 30 degrees anticlockwise from +Y: on the paper the arrow points up and to the left
    assert rows[0]["paper_deg"] == pytest.approx(90 + north, abs=0.01)


def test_true_north_30_names():
    tn = np.array([-0.5, 0.8660254])
    assert dc.compass_name((0, 1), tn)[0] == "North-east"  # +Y is 30 degrees east of true north
    assert dc.compass_name((1, 0), tn)[0] == "South-east"
    assert dc.compass_name((0, -1), tn)[0] == "South-west"
    assert dc.compass_name((-1, 0), tn)[0] == "North-west"
    assert [drawings.face_name(f, 30.0) for f in ("North", "East", "South", "West")] == \
        ["North-east", "South-east", "South-west", "North-west"]


DOORS = [{"name": "D-LL", "offset": 600, "op": "SINGLE_SWING_LEFT", "side": "left"},
         {"name": "D-RL", "offset": 2000, "op": "SINGLE_SWING_RIGHT", "side": "left"},
         {"name": "D-LR", "offset": 3400, "op": "SINGLE_SWING_LEFT", "side": "right"},
         {"name": "D-RR", "offset": 4800, "op": "SINGLE_SWING_RIGHT", "side": "right", "width": 800}]


def swings(ifc, tmp_path, made, swap=False):
    info = draw(ifc, tmp_path, views=("plans",))
    plan = info["views"][0]
    _, g = view_group(tmp_path / plan["file"])
    u, w, _ = plane_axes(g)
    point, direction = dc.to_paper(u, w, SCALE, *plan_offsets(g))
    out = {}
    for el, d in made:
        groups = [x for x in g.getElementsByTagName("g") if x.getAttribute("ifc:guid") == el.GlobalId]
        pts = [q for x in groups for p in x.getElementsByTagName("path") for q in dc.path_vertices(p.getAttribute("d"))]
        op = d["op"]
        if swap:
            op = "SINGLE_SWING_RIGHT" if op == "SINGLE_SWING_LEFT" else "SINGLE_SWING_LEFT"
        lo, hi = local_box(el)
        hinge, c, o, r = dc.door_swing(lo, hi, placement(el), op)
        out[d["name"]] = dc.swing_match(pts, point(hinge), direction(c), direction(o), r / SCALE, 0.4)
    return out


def test_door_swings_are_drawn_at_each_door(tmp_path):
    ifc, _, made = build(doors=DOORS)
    for el, d in made:
        ty = ifcopenshell.util.element.get_type(el)
        assert ty.OperationType == d["op"] and el.OperationType == d["op"]
        lo, hi = local_box(el)
        assert hi[0] - lo[0] == pytest.approx(d.get("width", 900), abs=0.5)  # no casing: the door is the opening
        open_dir = placement(el)[:3, 1]
        assert open_dir[1] == pytest.approx(1 if d["side"] == "left" else -1)  # south wall: its left is +Y
    assert len(ifc.by_type("IfcDoorType")) == 2  # one type per operation type, shared
    for name, (ok, info) in swings(ifc, tmp_path, made).items():
        assert ok, (name, info)


def test_a_mislabelled_swing_is_caught(tmp_path):
    ifc, _, made = build(doors=DOORS)
    for name, (ok, info) in swings(ifc, tmp_path, made, swap=True).items():
        assert not ok, (name, info)


def test_plain_doors_are_unchanged(tmp_path):
    """No operation_type: the old 60 mm block, no type, no swing (existing jobs build the same model)."""
    ifc, _, _ = build()
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    wall = next(w for w in ifc.by_type("IfcWall") if w.Name == "W0")
    el = elements.opening(ifc, Resolver(ifc, {}, {"w": wall}), body, {
        "name": "D", "host": "$w", "offset_mm": 1000, "width_mm": 900, "height_mm": 2100, "fill": {"ifc_class": "IfcDoor"}})
    lo, hi = local_box(el)
    assert hi - lo == pytest.approx([900, 60, 2100], abs=0.01)
    assert ifcopenshell.util.element.get_type(el) is None and el.OperationType is None


# ---- paper and rooms

def sheets(tmp_path, info):
    return [minidom.parse(str(tmp_path / v["file"])).documentElement for v in info["views"]]


def test_the_set_goes_on_one_standard_size(tmp_path):
    ifc, _, _ = build()
    info = drawings.make(ifc, tmp_path, True, "t-r1", "t.ifc")
    assert (info["scale"], info["paper"]) == (100, "A4")
    assert all(dc.sheet_problems(root, "A4") == [] for root in sheets(tmp_path, info))


@pytest.mark.parametrize("paper,scale", [("A4", 50), ("A2", 20)])
def test_a_named_size_picks_its_scale(tmp_path, paper, scale):
    ifc, _, _ = build()
    info = drawings.make(ifc, tmp_path, {"paper": paper}, "t-r1", "t.ifc")
    assert (info["scale"], info["paper"]) == (scale, paper)
    for root in sheets(tmp_path, info):
        assert dc.sheet_problems(root, paper) == [] and dc.title_fields(root)["scale"] == f"1:{scale}"


def test_a_scale_that_does_not_fit_is_refused_with_a_way_out(tmp_path):
    ifc, _, _ = build()
    with pytest.raises(ValueError, match="A4 at 1:10.*paper A"):
        drawings.make(ifc, tmp_path, {"paper": "A4", "scale": 10, "views": ["plans"]}, "t-r1", "t.ifc")


def test_fit_still_cuts_the_sheet_to_the_drawing(tmp_path):
    ifc, _, _ = build()
    info = drawings.make(ifc, tmp_path, {"paper": "fit", "views": ["plans"]}, "t-r1", "t.ifc")
    root, = sheets(tmp_path, info)
    assert info["paper"] == "fit" and dc.paper_name(root) is None and dc.sheet_problems(root, None) == []


def test_a_room_gets_its_clear_size(tmp_path):
    ifc, _, _ = build(doors=[{"name": "D", "offset": 1000, "op": "SINGLE_SWING_LEFT", "side": "left"}])
    info = draw(ifc, tmp_path, views=("plans",))
    sizes = [d["mm"] for d in dc.dims(sheets(tmp_path, info)[0])]
    assert sizes.count(5600) == 1 and sizes.count(3600) == 1


# ---- the door and window schedule

TWO = [{"name": "A", "offset": 1000, "op": "SINGLE_SWING_LEFT", "side": "left"}, {"name": "B", "offset": 1000, "op": "SINGLE_SWING_LEFT", "side": "left", "host": "$w2"}]


def test_doors_are_tagged_and_listed(tmp_path):
    import schedulecheck as sd
    ifc, _, made = build(doors=TWO)
    info = draw(ifc, tmp_path, views=("plans",))
    assert [v["kind"] for v in info["views"]] == ["plan", "schedule"]
    plan, table = sheets(tmp_path, info)
    assert [t["mark"] for t in sd.tags(plan)] == ["D1", "D1"]
    assert sd.printed([table]) == [("D1", {"mark": "D1", "words": "Single swing, hinged left", "width": "900", "height": "2100",
                                           "where": "Ground 2", "quantity": "2"})]
    assert set(sd.read_csv(tmp_path / "schedule.csv")["D1"]["guids"]) == {el.GlobalId for el, _ in made}
    assert [dc.title_fields(r)["sheet"] for r in (plan, table)] == ["1 of 2", "2 of 2"] and "scale" not in dc.title_fields(table)


@pytest.mark.parametrize("spec,doors", [({"views": ["plans"], "schedule": False}, TWO), ({"views": ["elevations"]}, TWO), ({"views": ["plans"]}, ())])
def test_no_schedule_when_it_is_off_or_there_is_nothing_to_list(tmp_path, spec, doors):
    ifc, _, _ = build(doors=doors)
    info = drawings.make(ifc, tmp_path, {**spec, "scale": 50}, "t-r1", "t.ifc")
    assert all(v["kind"] != "schedule" for v in info["views"]) and not (tmp_path / "schedule.csv").exists()


def test_a_schedule_cut_to_size_and_a_plan_note(tmp_path):
    ifc, _, _ = build(doors=TWO)
    info = drawings.make(ifc, tmp_path, {"views": ["plans"], "paper": "fit", "scale": 50}, "t-r1", "t.ifc")
    plan, table = sheets(tmp_path, info)
    assert dc.sheet_problems(table, None) == []
    said = [t.firstChild.data for t in plan.getElementsByTagName("text") if t.getAttribute("class") == "blender-mcp-note"]
    assert said == [drawings.PLAN_NOTE]


# ---- openings in slanting and curved walls

def angled_room(version="IFC4"):
    """A room with one corner cut off by a slanting wall with a window, and a curved wall with a door inside it."""
    from test_elements_ifc import model
    ifc, make = model(version)
    corners = [(0, 0), (6000, 0), (9000, 3000), (9000, 7000), (0, 7000)]
    for i, (a, b) in enumerate(zip(corners, corners[1:] + corners[:1])):
        make("wall", f"w{i}", container="$g", start_mm=list(a), end_mm=list(b), thickness_mm=250, height_mm=2700, align="left")
    make("wall", "c", container="$g", start_mm=[250, 3000], through_mm=[2600, 3900], end_mm=[3600, 6750], thickness_mm=150, height_mm=2700)
    make("opening", host="$w1", offset_mm=1500, width_mm=1200, height_mm=1300, sill_mm=900, fill={"ifc_class": "IfcWindow"})
    make("opening", host="$c", offset_mm=1800, width_mm=900, height_mm=2100, fill={"ifc_class": "IfcDoor"})
    return ifc


@pytest.mark.parametrize("version", ["IFC4", "IFC2X3"])
def test_openings_in_slanting_and_curved_walls_are_dimensioned(tmp_path, version):
    info = draw(angled_room(version), tmp_path, views=("plans",))
    found = dc.dims(sheets(tmp_path, info)[0])
    beside = [d["mm"] for d in found if d["angled"]]
    assert all(note in sheets(tmp_path, info)[0].toxml().replace("&apos;", "'") for note in (drawings.ANGLED_NOTE, drawings.CURVED_NOTE))
    bent = [d["mm"] for d in found if d["curved"]]
    assert beside.count(1200) == 1 and len(beside) >= 5 and any(900 <= mm <= 906 for mm in bent)
    assert len(dc.radii(sheets(tmp_path, info)[0])) == 1
    assert dc.dim_problems([d for d in found if d["angled"]], info["scale"], {}) == []


def test_an_object_type_changes_nothing_on_the_drawings(tmp_path):
    """The engine calls whatever has an ObjectType "cut IfcWall" instead of "IfcWall"; Revit writes one on every element."""
    drawn = {}
    for typed in (False, True):
        ifc, _, _ = build(doors=[{"name": "D1", "offset": 1000, "op": "SINGLE_SWING_LEFT", "side": "left"}])
        if typed:
            for el in ifc.by_type("IfcElement"):
                el.ObjectType = "Basic Wall:Exterior 200"
        folder = tmp_path / str(typed)
        folder.mkdir()
        info = draw(ifc, folder, ("plans", "sections"))
        drawn[typed] = {}
        for v in info["views"]:
            root = minidom.parse(str(folder / v["file"])).documentElement
            found = [g.getAttribute("class") for g in root.getElementsByTagName("g") if g.getAttribute("ifc:guid")]
            drawn[typed][v["name"]] = (sorted(found), sorted(d["mm"] or 0 for d in dc.dims(root)))
    assert any("IfcWall" in classes for classes, _ in drawn[False].values())
    assert drawn[True] == drawn[False]


def arched_roof(ifc, storey, sides=24):
    """A vaulted roof over the 6 x 4 m room as other programs write one out: hundreds of flat faces."""
    a = np.linspace(0, np.pi, sides + 1)
    ring = [(2100 - 2300 * np.cos(t), 2700 + 900 * np.sin(t)) for t in a] + [(2100 - 2150 * np.cos(t), 2700 + 750 * np.sin(t)) for t in a[::-1]]
    stops, n = np.linspace(-200, 6200, 9), len(ring)
    points = [(float(x), float(y), float(z)) for x in stops for y, z in ring]
    faces = [t for s in range(len(stops) - 1) for i in range(n) for p, q, r, o in [(s * n + i, s * n + (i + 1) % n, (s + 1) * n + (i + 1) % n, (s + 1) * n + i)]
             for t in ((p, r, q), (p, o, r))]
    for s, flip in ((0, False), (len(stops) - 1, True)):
        for i in range(sides):
            p, q, r, o = (s * n + k for k in (i, i + 1, n - 2 - i, n - 1 - i))
            faces += [(p, r, q)[::-1], (p, o, r)[::-1]] if flip else [(p, r, q), (p, o, r)]
    corner = [ifc.createIfcCartesianPoint(p) for p in points]
    shell = ifc.createIfcClosedShell([ifc.createIfcFace([ifc.createIfcFaceOuterBound(ifc.createIfcPolyLoop([corner[k] for k in f]), True)]) for f in faces])
    roof = api.root.create_entity(ifc, ifc_class="IfcRoof", name="Vault")
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    api.geometry.assign_representation(ifc, product=roof, representation=ifc.createIfcShapeRepresentation(body, "Body", "Brep", [ifc.createIfcFacetedBrep(shell)]))
    api.geometry.edit_object_placement(ifc, product=roof, matrix=np.eye(4))
    api.spatial.assign_container(ifc, products=[roof], relating_structure=storey)


def test_a_curved_roof_of_flat_faces_is_drawn_clean(tmp_path):
    """The edges between the faces of a curve are no lines on a drawing, and what is a line is drawn once."""
    ifc, storey, _ = build()
    arched_roof(ifc, storey)
    info = draw(ifc, tmp_path, ("elevations",))
    south = next(v for v in info["views"] if v["name"] == "South elevation")
    _, group = view_group(tmp_path / south["file"])
    lines = [seg for g in group.getElementsByTagName("g") if g.getAttribute("class") == "projection"
             for p in g.getElementsByTagName("path") for seg in drawings.equipment.pieces(p.getAttribute("d"))]
    assert lines
    ends = np.array(lines).reshape(-1, 2, 2)
    length = np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1).sum()
    # the roof 6400 x 900 seen from its side, the front wall below it, and the ends of the two side walls in that wall's face
    assert length * SCALE == pytest.approx(2 * 6400 + 2 * 900 + 6000 + 4 * 2700, rel=0.02)


def test_the_ground_is_a_line_where_a_view_cuts_it(tmp_path):
    """Files from other programs hold the terrain as the site's own surface: filled like a wall it hides half the plan."""
    ifc, _, _ = build()
    site, body = ifc.by_type("IfcSite")[0], next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    p = [ifc.createIfcCartesianPoint(tuple(map(float, q))) for q in ((-3000, -3000, 0), (9000, -3000, 0), (9000, 7000, 0), (-3000, 7000, 0), (3500, 1500, 2000))]
    faces = [ifc.createIfcFace([ifc.createIfcFaceOuterBound(ifc.createIfcPolyLoop([p[i], p[(i + 1) % 4], p[4]]), True)]) for i in range(4)]
    api.geometry.assign_representation(ifc, product=site, representation=ifc.createIfcShapeRepresentation(
        body, "Body", "SurfaceModel", [ifc.createIfcFaceBasedSurfaceModel([ifc.createIfcConnectedFaceSet(faces)])]))
    api.geometry.edit_object_placement(ifc, product=site)
    views = draw(ifc, tmp_path, ("plans", "sections"))["views"]
    for view in [v for v in views if v["kind"] in ("plan", "section")]:
        root = minidom.parse(str(tmp_path / view["file"])).documentElement
        ground = [g for g in root.getElementsByTagName("g") if g.getAttribute("class").split()[:1] == ["IfcSite"]]
        assert ground and ground[0].getElementsByTagName("path"), view["name"]
        style = "".join(s.firstChild.data for s in root.getElementsByTagName("style"))
        rules = [r for names, r in re.findall(r"([^{}]+)\{([^}]*)\}", style) if ".IfcSite path" in [n.strip() for n in names.split(",")]]
        assert rules and "fill: none" in rules[-1] and "stroke: #000" in rules[-1], view["name"]


@pytest.mark.parametrize("kind", ["IfcSpatialZone", "IfcVirtualElement"])
def test_what_is_only_planned_is_not_drawn(tmp_path, kind):
    """A volume around the whole house, for its gross volume, or an imaginary boundary: no part of the building."""
    ifc, storey, _ = build()
    whole = api.root.create_entity(ifc, ifc_class=kind, name="gross volume")
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    ring = ifc.createIfcPolyline([ifc.createIfcCartesianPoint((float(x), float(y))) for x, y in ((-500, -500), (6500, -500), (6500, 4500), (-500, 4500), (-500, -500))])
    solid = ifc.createIfcExtrudedAreaSolid(ifc.createIfcArbitraryClosedProfileDef("AREA", None, ring), None, ifc.createIfcDirection((0.0, 0.0, 1.0)), 3000.0)
    api.geometry.assign_representation(ifc, product=whole, representation=ifc.createIfcShapeRepresentation(body, "Body", "SweptSolid", [solid]))
    api.geometry.edit_object_placement(ifc, product=whole)
    if kind == "IfcVirtualElement":
        api.spatial.assign_container(ifc, relating_structure=storey, products=[whole])
    else:
        api.aggregate.assign_object(ifc, relating_object=ifc.by_type("IfcBuilding")[0], products=[whole])
    (tmp_path / "with").mkdir(), (tmp_path / "without").mkdir()
    views = draw(ifc, tmp_path / "with", ("plans", "elevations", "sections"))["views"]
    ifc.remove(whole)
    draw(ifc, tmp_path / "without", ("plans", "elevations", "sections"))
    paths = lambda f: sorted(p.getAttribute("d") for p in minidom.parse(str(f)).getElementsByTagName("path"))  # noqa: E731
    for view in views:
        assert paths(tmp_path / "with" / view["file"]) == paths(tmp_path / "without" / view["file"]), view["name"]


def test_a_row_that_says_what_the_first_one_says_is_left_out(tmp_path):
    """Without its south wall one sees the ends of the walls that run away from it: their row and the row of all walls are the same."""
    ifc, storey, _ = build()
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    elements.wall(ifc, Resolver(ifc, {}, {"g": storey}), body, {"name": "inner", "start_mm": [3000, 0], "end_mm": [3000, 3800], "thickness_mm": 100,
                                                               "height_mm": 2700, "container": "$g", "align": "left"})
    api.root.remove_product(ifc, product=next(w for w in ifc.by_type("IfcWall") if w.Name == "W0"))
    view = next(v for v in draw(ifc, tmp_path, ("plans",))["views"])
    dims = [d for d in dc.dims(minidom.parse(str(tmp_path / view["file"])).documentElement) if abs(d["a"][1] - d["b"][1]) < 0.01]
    rows = {}
    for d in dims:
        rows.setdefault(round(float(d["a"][1]), 1), []).append((round(float(min(d["a"][0], d["b"][0])), 1), d["mm"]))
    said = [sorted(r) for y, r in rows.items() if len(r) > 1]
    assert said and all(r not in said[:i] for i, r in enumerate(said))


def test_a_roof_that_nothing_stands_on_gets_its_plan(tmp_path):
    """A flat roof on a storey of its own: at 1.2 m above it there is nothing to cut, and it is what a roof plan has to show."""
    ifc, ground, _ = build()
    building = ifc.by_type("IfcBuilding")[0]
    aliases, body = {}, next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    for name, z in (("Roof", 2900), ("Empty", 6000)):
        st = aliases[name.lower()] = api.root.create_entity(ifc, ifc_class="IfcBuildingStorey", name=name)
        api.geometry.edit_object_placement(ifc, product=st, matrix=matrix_mm([0, 0, z]), is_si=True)
        st.Elevation = float(z)
        api.aggregate.assign_object(ifc, relating_object=building, products=[st])
    elements.slab(ifc, Resolver(ifc, {}, aliases), body, {"name": "Roof slab", "container": "$roof", "outline_mm": [[-300, -300], [6300, -300], [6300, 4300], [-300, 4300]],
                                                          "depth_mm": 200, "top_mm": 0})
    plans = [v for v in draw(ifc, tmp_path, ("plans",))["views"] if v["kind"] == "plan"]
    assert [v["name"] for v in plans] == ["Plan Ground", "Plan Roof"], "and none of a storey with nothing on it"
    assert plans[1]["storey"] == aliases["roof"].GlobalId
    _, g = view_group(tmp_path / plans[1]["file"])
    points = np.array([[float(v) for v in p] for path in g.getElementsByTagName("path") for p in re.findall(r"(-?[\d.]+),(-?[\d.]+)", path.getAttribute("d"))])
    assert np.ptp(points, axis=0) * SCALE == pytest.approx([6600, 4600], abs=5)


def pierced(tmp_path):
    """A room with a window and an empty opening in its walls, and a stairwell in a floor above it, drawn: (ifc, {view: its file})."""
    ifc, storey, _ = build()
    res = Resolver(ifc, {}, {"g": storey, **{w.Name.lower(): w for w in ifc.by_type("IfcWall")}})
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    elements.opening(ifc, res, body, {"name": "Window", "host": "$w0", "offset_mm": 2300, "width_mm": 1400, "height_mm": 1200, "sill_mm": 900, "fill": {"ifc_class": "IfcWindow"}})
    elements.opening(ifc, res, body, {"name": "Hatch", "host": "$w1", "offset_mm": 1200, "width_mm": 1600, "height_mm": 1500, "sill_mm": 600})
    floor = elements.slab(ifc, res, body, {"name": "Upper", "container": "$g", "outline_mm": [[0, 0], [6000, 0], [6000, 4000], [0, 4000]], "depth_mm": 200, "base_offset_mm": 2900})
    res.aliases["upper"] = floor
    elements.slab_opening(ifc, res, body, {"name": "Stairwell", "host": "$upper", "outline_mm": [[2000, 1000], [4000, 1000], [4000, 3000], [2000, 3000]]})
    info = draw(ifc, tmp_path, ("plans", "sections"))
    return ifc, {v["name"]: tmp_path / v["file"] for v in info["views"] if v["kind"] in ("plan", "section")}


def black(ifc, doc, group):
    u, w, n = plane_axes(group)
    at = np.array(json.loads(group.getAttribute("ifc:plane")))[:3, 3] * 1000
    a, b = plan_offsets(group)
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    meshes = {}
    for el in ifc.by_type("IfcElement"):
        g = ifcopenshell.geom.create_shape(s, el)
        meshes[el] = np.array(g.geometry.verts).reshape(-1, 3) * 1000, np.array(g.geometry.faces).reshape(-1, 3)
    def pieces(el):
        c = dc.cut(*meshes[el], at, n, u, w)
        return None if c is None else np.array([a, b]) + c["ends"].reshape(-1, 2, 2) / SCALE * [1, -1]
    cuts = {el: pieces(el) for el in meshes}
    holes = {el.Name: c for el, c in cuts.items() if el.is_a("IfcOpeningElement") and c is not None}
    return holes, dc.black_openings(doc.documentElement, group, holes, [c for el, c in cuts.items() if c is not None and not el.is_a("IfcOpeningElement")])


def test_what_is_open_is_not_drawn_black(tmp_path):
    ifc, files = pierced(tmp_path)
    seen = set()
    for name, path in files.items():
        doc, group = view_group(path)
        holes, wrong = black(ifc, doc, group)
        seen |= {h.replace("Opening ", "") for h in holes}
        assert wrong == [], name
    assert seen == {"Window", "Hatch", "Stairwell"}


def test_a_hole_drawn_as_a_solid_is_found(tmp_path):
    ifc, files = pierced(tmp_path)
    doc, group = view_group(next(p for n, p in files.items() if n.startswith("Section")))
    holes, _ = black(ifc, doc, group)
    name = next(h for h in holes if "Stairwell" in h)
    lo, hi = holes[name].reshape(-1, 2).min(0), holes[name].reshape(-1, 2).max(0)
    g, p = doc.createElement("g"), doc.createElement("path")
    g.setAttribute("class", "IfcOpeningElement"), g.setAttribute("ifc:guid", "x"), g.appendChild(p), group.appendChild(g)
    p.setAttribute("d", f"M{lo[0]},{lo[1]} L{hi[0]},{lo[1]} L{hi[0]},{hi[1]} L{lo[0]},{hi[1]} Z")
    assert black(ifc, doc, group)[1] == [name]
    g.setAttribute("class", "IfcDoor")  # drawn with a line only
    assert black(ifc, doc, group)[1] == []
