"""One-step building elements for the worker: wall, slab, opening (optionally filled by a door or window, and a door
optionally with a swing), slab_opening, column, beam, stair, railing and roof.

Each replaces the 4-6 raw `api` features a job needed before. Job numbers are mm; positions are absolute in the
model's XY with heights relative to the container storey. Works in mm or metre models and in IFC2X3 or IFC4.
"""
import math

import numpy as np
import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.api.feature
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.type
import ifcopenshell.geom
import ifcopenshell.util.element as ue
import ifcopenshell.util.placement as up
import ifcopenshell.util.unit as uu

import cladding
import docks
import footings
import framing
import gates
import halls
import joints
import pits
import platforms
import racking
import racks
import railings
import ramps
import shapes
from common import matrix_mm

OPENING_PAD_MM = 50  # an opening sticks out this far on both faces so it cuts cleanly
SWINGS = ("SINGLE_SWING_LEFT", "SINGLE_SWING_RIGHT")  # the operation types ifcopenshell.draw draws a swing for


def num(res, v):
    return float(res.value(v))


def world_si(ifc, product):
    """Product's world placement as a 4x4 matrix in SI metres."""
    if product.ObjectPlacement is None:
        return np.eye(4)
    m = np.array(up.get_local_placement(product.ObjectPlacement), dtype=float)
    m[:3, 3] *= uu.calculate_unit_scale(ifc)
    return m


def model_units(ifc, mm):
    """mm -> the model's length unit (for attributes such as OverallWidth)."""
    return mm * 0.001 / uu.calculate_unit_scale(ifc)


def declare_radians(ifc):
    """Say what angles are in, for a model that doesn't: IfcOpenShell sweeps a solid backwards when no unit is given."""
    if uu.get_project_unit(ifc, "PLANEANGLEUNIT") is None:
        given = ifc.by_type("IfcProject")[0].UnitsInContext
        given.Units = [*given.Units, ifc.createIfcSIUnit(None, "PLANEANGLEUNIT", None, "RADIAN")]


def contain(ifc, container, el):
    if container.is_a("IfcSpatialStructureElement") or container.is_a("IfcSpatialElement"):
        api.spatial.assign_container(ifc, relating_structure=container, products=[el])
    else:
        raise ValueError(f"container must be a storey/building/site/space, not {container.is_a()}")


def wall(ifc, res, body, f):
    """Wall along start_mm -> end_mm. align: which side of that line the wall body lies on, looking from start to
    end ("center" default, "left", "right"). base_mm lifts the wall above the storey. through_mm bends it: the line is
    then the arc through that point."""
    if "through_mm" in f:
        return curved_wall(ifc, res, body, f)
    (x0, y0), (x1, y1) = ([num(res, c) for c in f["start_mm"]], [num(res, c) for c in f["end_mm"]])
    length = math.hypot(x1 - x0, y1 - y0)
    if length < 1:
        raise ValueError(f"wall '{f['name']}': start and end are {length:.2f} mm apart")
    t, h = num(res, f["thickness_mm"]), num(res, f["height_mm"])
    if t <= 0 or h <= 0:
        raise ValueError(f"wall '{f['name']}': thickness and height must be positive")
    container = res.element(f["container"])
    shift = {"center": -t / 2, "left": 0.0, "right": -t}[f.get("align", "center")]
    nx, ny = -(y1 - y0) / length, (x1 - x0) / length  # left normal = the wall's local +Y (thickness side)
    z = world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))
    el = api.root.create_entity(ifc, ifc_class=f.get("ifc_class", "IfcWall"), name=f["name"])
    contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=matrix_mm(
        [x0 + nx * shift, y0 + ny * shift, z], math.degrees(math.atan2(y1 - y0, x1 - x0))))
    rep = api.geometry.add_wall_representation(ifc, context=body, length=length / 1000, height=h / 1000, thickness=t / 1000)
    api.geometry.assign_representation(ifc, product=el, representation=rep)
    return el


def curved_wall(ifc, res, body, f):
    """A wall along an arc. Its placement is at the start of its line, local X along the wall there; the profile is two
    true arcs, so the curve stays exact in the IFC."""
    start, through, end = ([num(res, c) for c in f[k]] for k in ("start_mm", "through_mm", "end_mm"))
    t, h = num(res, f["thickness_mm"]), num(res, f["height_mm"])
    if t <= 0 or h <= 0:
        raise ValueError(f"wall '{f['name']}': thickness and height must be positive")
    try:
        a = shapes.curved_wall(start, through, end, t, f.get("align", "center"))
    except ValueError as exc:
        raise ValueError(f"wall '{f['name']}': {exc}") from None
    container = res.element(f["container"])
    z = world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))
    way = 1 if a["sweep"] > 0 else -1
    el = api.root.create_entity(ifc, ifc_class=f.get("ifc_class", "IfcWall"), name=f["name"])
    contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=matrix_mm(
        [*start, z], math.degrees(a["start_angle"]) + way * 90))
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    first, last = -way * math.pi / 2, -way * math.pi / 2 + a["sweep"]  # seen from the centre, in the wall's own axes
    inner, outer = sorted((a["r_left"], a["r_right"]))
    centre = (0.0, way * a["radius"])
    at = lambda r, ang: (centre[0] + r * math.cos(ang), centre[1] + r * math.sin(ang))  # noqa: E731
    low, high = min(first, last), max(first, last)

    def arc(r, forward):
        circle = ifc.createIfcCircle(ifc.createIfcAxis2Placement2D(ifc.createIfcCartesianPoint([u(v) for v in centre])), u(r))
        ends = [(ifc.createIfcCartesianPoint([u(v) for v in at(r, ang)]),) for ang in (low, high)]
        curve = ifc.createIfcTrimmedCurve(circle, ends[0], ends[1], True, "CARTESIAN")
        return ifc.createIfcCompositeCurveSegment("CONTINUOUS", forward, curve)

    def line(p, q):
        curve = ifc.createIfcPolyline([ifc.createIfcCartesianPoint([u(v) for v in r]) for r in (p, q)])
        return ifc.createIfcCompositeCurveSegment("CONTINUOUS", True, curve)
    outline = ifc.createIfcCompositeCurve([arc(outer, True), line(at(outer, high), at(inner, high)),
                                           arc(inner, False), line(at(inner, low), at(outer, low))], False)
    origin = ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    solid = ifc.createIfcExtrudedAreaSolid(ifc.createIfcArbitraryClosedProfileDef("AREA", None, outline), origin,
                                           ifc.createIfcDirection((0.0, 0.0, 1.0)), u(h))
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(
        body, body.ContextIdentifier, "SweptSolid", [solid]))
    return el


def curve_of(ifc, host):
    """A wall that curved_wall() made, read back (mm, in its own axes): the line starts at the origin along +X and bends
    around (0, centre_y). None for any other element."""
    reps = host.Representation.Representations if host.Representation else ()
    body = next((r for r in reps if r.RepresentationIdentifier == "Body"), None)
    solid = body.Items[0] if body and len(body.Items) == 1 and body.Items[0].is_a("IfcExtrudedAreaSolid") else None
    outline = getattr(solid.SweptArea, "OuterCurve", None) if solid else None
    if outline is None or not outline.is_a("IfcCompositeCurve") or len(outline.Segments) != 4:
        return None
    arcs = [s.ParentCurve for s in outline.Segments if s.ParentCurve.is_a("IfcTrimmedCurve") and s.ParentCurve.BasisCurve.is_a("IfcCircle")]
    if len(arcs) != 2:
        return None
    mm = uu.calculate_unit_scale(ifc) * 1000
    (cx, cy), other = ([float(c) * mm for c in a.BasisCurve.Position.Location.Coordinates] for a in arcs)
    if math.dist((cx, cy), other) > 0.01 or abs(cx) > 0.01 or abs(cy) < 1:
        return None
    ends = [np.array(t[0].Coordinates, float) * mm - (cx, cy) for t in (arcs[0].Trim1, arcs[0].Trim2)]
    turn = (math.atan2(*ends[1][::-1]) - math.atan2(*ends[0][::-1])) % (2 * math.pi)
    inner, outer = sorted(a.BasisCurve.Radius * mm for a in arcs)
    return {"centre_y": cy, "radius": abs(cy), "inner": inner, "outer": outer, "length": abs(cy) * turn, "height": solid.Depth * mm}


def curved_quantities(ifc, host):
    """A curved wall's length along the middle of its thickness, its thickness and height in SI (None for other walls):
    the quantity rules measure a wall's bounding box."""
    c = curve_of(ifc, host)
    if c is None:
        return None
    return {"length": c["length"] / c["radius"] * (c["inner"] + c["outer"]) / 2000, "thickness": (c["outer"] - c["inner"]) / 1000,
            "height": c["height"] / 1000}


def slab(ifc, res, body, f):
    """Slab from an XY outline (mm), depth_mm thick, its top at top_mm above the storey (default 0)."""
    outline = [[num(res, c) for c in p] for p in f["outline_mm"]]
    if len(outline) > 3 and outline[0] == outline[-1]:
        outline = outline[:-1]
    area2 = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1]))
    if abs(area2) < 1:
        raise ValueError(f"slab '{f['name']}': outline has no area")
    if area2 < 0:
        outline.reverse()  # keep it counter-clockwise so the extrusion faces up
    depth = num(res, f["depth_mm"])
    container = res.element(f["container"])
    z = world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("top_mm", 0)) - depth
    el = api.root.create_entity(ifc, ifc_class=f.get("ifc_class", "IfcSlab"), name=f["name"],
                                predefined_type=f.get("predefined_type", "FLOOR"))
    contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, matrix=matrix_mm([0, 0, z]), is_si=True)
    rep = api.geometry.add_slab_representation(ifc, context=body, depth=depth / 1000,
                                               polyline=[(x / 1000, y / 1000) for x, y in outline])
    api.geometry.assign_representation(ifc, product=el, representation=rep)
    return el


def host_extent(host):
    """Host's own geometry in its local axes (SI metres): (min xyz, max xyz). Works for walls from any tool."""
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", False)
    v = np.array(ifcopenshell.geom.create_shape(s, host).geometry.verts).reshape(-1, 3)
    return v.min(0), v.max(0)


def opening(ifc, res, body, f):
    """Rectangular opening in a wall: offset_mm along the wall from its start, sill_mm above its base, through its
    whole thickness. fill: {"ifc_class": "IfcDoor"|"IfcWindow", ...} adds the door/window. Returns the fill (or
    the opening when there is none). In a curved wall offset_mm runs along its line and the opening is a straight box,
    square to the wall in its middle. through_plinth and gear (hall_cladding's, not a job's): it may start below the wall; where the tracks of a
    door that doesn't swing go (gates.write)."""
    host = res.element(f["host"])
    along, sill = num(res, f["offset_mm"]), num(res, f.get("sill_mm", 0))
    width, height = num(res, f["width_mm"]), num(res, f["height_mm"])
    lo, hi = host_extent(host)
    lo_mm, hi_mm = lo * 1000, hi * 1000
    curve = curve_of(ifc, host)
    if curve and (f.get("fill") or {}).get("kind"):
        raise ValueError(f"opening '{f['name']}': a {f['fill']['kind']} door needs a straight wall")
    if curve:  # below, x runs along the wall's line and y across it, 0 on the line and positive to the left
        way = 1 if curve["centre_y"] > 0 else -1
        faces = sorted(way * (curve["radius"] - r) for r in (curve["inner"], curve["outer"]))
        lo_mm, hi_mm = np.array([0, faces[0], lo_mm[2]]), np.array([curve["length"], faces[1], hi_mm[2]])
    if along < lo_mm[0] - 0.5 or along + width > hi_mm[0] + 0.5:
        raise ValueError(f"opening '{f['name']}' runs {along:.0f}-{along + width:.0f} mm along the host, "
                         f"which is {lo_mm[0]:.0f}-{hi_mm[0]:.0f} mm long")
    if (sill < lo_mm[2] - 0.5 and not f.get("through_plinth")) or sill + height > hi_mm[2] + 0.5:
        raise ValueError(f"opening '{f['name']}' spans {sill:.0f}-{sill + height:.0f} mm high, "
                         f"the host {lo_mm[2]:.0f}-{hi_mm[2]:.0f} mm")
    host_m, pad = world_si(ifc, host), OPENING_PAD_MM
    if curve:
        if width / 2 >= curve["inner"]:
            raise ValueError(f"opening '{f['name']}' is too wide for its curved wall (inner radius {curve['inner']:.0f} mm)")
        turn = way * (along + width / 2) / curve["radius"]
        middle = matrix_mm([curve["radius"] * math.sin(abs(turn)), way * curve["radius"] * (1 - math.cos(turn)), 0], math.degrees(turn))
        host_m = host_m @ middle @ matrix_mm([-along - width / 2, 0, 0])
        bend = curve["inner"] - math.sqrt(curve["inner"] ** 2 - width ** 2 / 4)  # the faces curve away from a straight box
        pad += bend
    op = api.root.create_entity(ifc, ifc_class="IfcOpeningElement", name=f"Opening {f['name']}")
    api.geometry.edit_object_placement(ifc, product=op, is_si=True,
                                       matrix=host_m @ matrix_mm([along, lo_mm[1] - pad, sill]))
    rep = api.geometry.add_wall_representation(ifc, context=body, length=width / 1000, height=height / 1000,
                                               thickness=(hi_mm[1] - lo_mm[1] + 2 * pad) / 1000)
    api.geometry.assign_representation(ifc, product=op, representation=rep)
    api.feature.add_feature(ifc, feature=op, element=host)
    fill = f.get("fill")
    if not fill:
        return op
    el = api.root.create_entity(ifc, ifc_class=fill["ifc_class"], name=fill.get("name", f["name"]))
    container = ue.get_container(host)
    if container is None:
        raise ValueError(f"host of opening '{f['name']}' is not in a storey, so the {fill['ifc_class']} has nowhere to go")
    contain(ifc, container, el)
    if fill.get("kind"):
        gates.write(ifc, res, body, el, host_m, along, sill, width, height, (lo_mm[1], hi_mm[1]), fill, f.get("gear") or {"side": fill.get("opens_to", "left"), "gap": 0})
        api.feature.add_filling(ifc, opening=op, element=el)
        GATES.append({"guid": el.GlobalId, "step": f.get("of", f["name"]), "opening": f["name"]})
        return el
    if fill.get("operation_type"):
        swing_door(ifc, body, el, host_m, along, sill, width, height, lo_mm[1], hi_mm[1], fill)
        api.feature.add_filling(ifc, opening=op, element=el)
        return el
    ft = num(res, fill.get("thickness_mm", 60))
    mid = (lo_mm[1] + hi_mm[1]) / 2
    api.geometry.edit_object_placement(ifc, product=el, is_si=True,
                                       matrix=host_m @ matrix_mm([along, mid - ft / 2, sill]))
    rep = api.geometry.add_wall_representation(ifc, context=body, length=width / 1000, height=height / 1000, thickness=ft / 1000)
    api.geometry.assign_representation(ifc, product=el, representation=rep)
    el.OverallWidth, el.OverallHeight = model_units(ifc, width), model_units(ifc, height)
    api.feature.add_filling(ifc, opening=op, element=el)
    return el


GATES = []  # every door that doesn't swing made here: {"guid", "step": the job's step, "opening": its opening's name}


def door_type(ifc, operation_type, called=None):
    """One door type per operation type, reused: ifcopenshell.draw reads the swing from the type, not the door. called: its name, for an operation
    that IFC has no word for."""
    cls = "IfcDoorStyle" if ifc.schema == "IFC2X3" else "IfcDoorType"
    name = called or f"Door {operation_type}"
    for t in ifc.by_type(cls):
        if t.Name == name and t.OperationType == operation_type:
            return t
    t = api.root.create_entity(ifc, ifc_class=cls, name=name)
    t.OperationType = operation_type
    if cls == "IfcDoorStyle":  # IFC2X3 requires these
        t.ConstructionType, t.ParameterTakesPrecedence, t.Sizeable = "NOTDEFINED", False, False
    else:
        t.PredefinedType = "DOOR"
    return t


def door_shape(ifc, body, op_type, width, height, depth):
    """Lining as deep as the wall, panel flush with the face it opens towards (local +Y), no casings, so it is exactly this wide."""
    u = lambda v: model_units(ifc, v)  # noqa: E731  mm -> the model's unit, as add_door_representation expects
    return api.geometry.add_door_representation(
        ifc, context=body, overall_width=u(width), overall_height=u(height), operation_type=op_type,
        lining_properties={"LiningDepth": u(depth), "CasingThickness": 0.0, "ThresholdDepth": u(depth),
                           "LiningToPanelOffsetY": u(max(depth - 35.0, 0.0))},
        panel_properties={"PanelDepth": u(min(35.0, depth))})


def swing_door(ifc, body, el, host_m, along, sill, width, height, y_lo, y_hi, fill):
    """A door shaped by door_shape and typed with its operation type.
    opens_to: the side of the wall, looking from its start to its end, the door swings into. The door's local +Y
    points that way, and SINGLE_SWING_LEFT/RIGHT put the hinge on the left/right looking along local +Y (IFC)."""
    op_type = fill["operation_type"]
    if op_type not in SWINGS:
        raise ValueError(f"door '{el.Name}': operation_type {op_type!r} is not one of {', '.join(SWINGS)}")
    if el.is_a() != "IfcDoor":
        raise ValueError(f"'{el.Name}': operation_type is for doors, not {el.is_a()}")
    rep = door_shape(ifc, body, op_type, width, height, y_hi - y_lo)
    if fill.get("opens_to", "left") == "left":
        local = matrix_mm([along, y_lo, sill])
    else:  # turned half a turn: local +Y now points to the wall's right side
        local = matrix_mm([along + width, y_hi, sill], 180.0)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=host_m @ local)
    api.geometry.assign_representation(ifc, product=el, representation=rep)
    el.OverallWidth, el.OverallHeight = model_units(ifc, width), model_units(ifc, height)
    if hasattr(el, "OperationType"):  # IFC4+: the occurrence says it too
        el.PredefinedType, el.OperationType = "DOOR", op_type
    api.type.assign_type(ifc, related_objects=[el], relating_type=door_type(ifc, op_type))


def extruded(ifc, outline, depth, origin=(0, 0, 0), axis=(0, 0, 1), ref=(1, 0, 0), direction=(0, 0, 1)):
    """A solid: an outline (mm, in the plane through origin with normal axis and x axis ref) extruded by depth (mm)
    along direction (in that plane's own axes)."""
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    points = [ifc.createIfcCartesianPoint((u(x), u(y))) for x, y in outline]
    profile = ifc.createIfcArbitraryClosedProfileDef("AREA", None, ifc.createIfcPolyline([*points, points[0]]))
    position = ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint([u(v) for v in origin]),
                                             ifc.createIfcDirection([float(v) for v in axis]),
                                             ifc.createIfcDirection([float(v) for v in ref]))
    return ifc.createIfcExtrudedAreaSolid(profile, position, ifc.createIfcDirection([float(v) for v in direction]), u(depth))


def extrusion(ifc, body, *outline_and_depth, **placed):
    """Body representation of one extruded() solid."""
    return ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", [extruded(ifc, *outline_and_depth, **placed)])


def part_of(ifc, whole, ifc_class, name, matrix, rep, **kw):
    """A part with geometry inside an assembly-like element (a stair's flight, a roof's slab)."""
    el = api.root.create_entity(ifc, ifc_class=ifc_class, name=name, **kw)
    api.aggregate.assign_object(ifc, relating_object=whole, products=[el])
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=matrix)
    api.geometry.assign_representation(ifc, product=el, representation=rep)
    return el


def set_kind(el, kind):
    """The stair's or roof's shape: PredefinedType, or ShapeType in IFC2X3."""
    setattr(el, "PredefinedType" if hasattr(el, "PredefinedType") else "ShapeType", kind)


def world_extent(el):
    """(min xyz, max xyz) of an element's shape in the model, mm."""
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    v = np.array(ifcopenshell.geom.create_shape(s, el).geometry.verts).reshape(-1, 3) * 1000
    return v.min(0), v.max(0)


def slab_opening(ifc, res, body, f):
    """A hole straight down through a slab (or anything flat), outline_mm in the model's XY."""
    host = res.element(f["host"])
    outline = [(num(res, p[0]), num(res, p[1])) for p in f["outline_mm"]]
    if len(outline) > 3 and outline[0] == outline[-1]:
        outline = outline[:-1]
    if abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1]))) < 1:
        raise ValueError(f"slab opening '{f['name']}': outline has no area")
    lo, hi = world_extent(host)
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    if min(xs) < lo[0] - 0.5 or max(xs) > hi[0] + 0.5 or min(ys) < lo[1] - 0.5 or max(ys) > hi[1] + 0.5:
        raise ValueError(f"slab opening '{f['name']}' spans x {min(xs):.0f} to {max(xs):.0f}, y {min(ys):.0f} to {max(ys):.0f}, "
                         f"outside its host (x {lo[0]:.0f} to {hi[0]:.0f}, y {lo[1]:.0f} to {hi[1]:.0f})")
    op = api.root.create_entity(ifc, ifc_class="IfcOpeningElement", name=f["name"])
    api.geometry.edit_object_placement(ifc, product=op, is_si=True, matrix=matrix_mm([0, 0, lo[2] - OPENING_PAD_MM]))
    api.geometry.assign_representation(ifc, product=op, representation=extrusion(
        ifc, body, outline, hi[2] - lo[2] + 2 * OPENING_PAD_MM))
    api.feature.add_feature(ifc, feature=op, element=host)
    return op


def loading_dock(ifc, res, body, f):
    """A dock at a door that opens on a floor above the yard (docks.py): a pit in the floor's edge, open to the yard, with a leveller in it, bumpers and a
    canopy. It goes in the middle of the door; the floor lies on the inside. dock_wall: the wall under the floor's edge, which gets a hole for the pit."""
    import shapely
    called, door, floor = f"loading dock '{f['name']}'", res.element(f["door"]), res.element(f["floor"])
    holes = [r.RelatingOpeningElement for r in getattr(door, "FillsVoids", None) or ()]
    host = next((v.RelatingBuildingElement for h in holes for v in h.VoidsElements), None)
    if host is None or not door.is_a("IfcDoor") or not host.is_a("IfcWall") or curve_of(ifc, host):
        raise ValueError(f"{called}: door has to be a door in a straight wall")
    if not floor.is_a("IfcSlab"):
        raise ValueError(f"{called}: floor has to be a slab, not {floor.is_a()}")
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    world = lambda el: (lambda g: (np.array(g.verts).reshape(-1, 3) * 1000, np.array(g.faces).reshape(-1, 3)))(ifcopenshell.geom.create_shape(s, el).geometry)  # noqa: E731
    m = world_si(ifc, host)
    to_wall = lambda v: (v - m[:3, 3] * 1000) @ m[:3, :3]  # noqa: E731
    leaf, (verts, faces), (lo, hi) = to_wall(world(door)[0]), world(floor), (1000 * v for v in host_extent(host))
    top, plate = verts[:, 2].max(), shapely.unary_union([t for t in (shapely.Polygon(verts[i][:, :2]) for i in faces) if t.area > 1]).buffer(0.5).buffer(-0.5)
    if abs(leaf[:, 2].min() + m[2, 3] * 1000 - top) > 5:
        raise ValueError(f"{called}: its door starts {leaf[:, 2].min() + m[2, 3] * 1000 - top:.0f} mm above the floor; a dock needs it level with the floor")
    flat = lambda x, y: (m[:2, :3] @ [x, y, 0] + m[:2, 3] * 1000)  # noqa: E731
    x, middle = (leaf[:, 0].min() + leaf[:, 0].max()) / 2, plate.centroid
    left = to_wall(np.array([middle.x, middle.y, 0]))[1] > (lo[1] + hi[1]) / 2
    into, face = (1, lo[1]) if left else (-1, hi[1])  # the wall's outer face, and which way is in, across the wall
    ray = shapely.LineString([flat(x, face + into * (hi[1] - lo[1] + 500)), flat(x, face - into * 20000)]).intersection(plate)
    ends = [to_wall(np.array([*c, 0]))[1] for g in shapely.get_parts(ray) if g.geom_type == "LineString" for c in g.coords]
    edge = (min(ends) if left else max(ends)) if ends else None
    if edge is None or (edge - face) * into > 1:
        raise ValueError(f"{called}: the floor doesn't reach the outside of the wall at its door, so a lorry can't stand at it")
    n = lambda k, default: num(res, f.get(k, default))  # noqa: E731
    pad = f.get("bumpers", True) and {"size": [250, 500], "out": 100}
    if isinstance(f.get("bumpers"), dict):
        pad = {"size": [num(res, v) for v in f["bumpers"]["size_mm"]], "out": num(res, f["bumpers"]["out_mm"])}
    roof = f.get("canopy") and {"out": num(res, f["canopy"]["out_mm"]), "clear": num(res, f["canopy"]["clear_mm"]), "thick": num(res, f["canopy"].get("thickness_mm", 150)),
                                "wide": num(res, f["canopy"].get("width_mm", np.ptp(leaf[:, 0]) + 1000)), "from": (face - edge) * into}
    size = {"width": n("width_mm", 2000), "length": n("length_mm", 2500), "deep": n("pit_depth_mm", 600), "wall": n("wall_mm", 200), "base": n("base_mm", 200), "yard": num(res, f["yard_mm"])}
    try:
        d = docks.dock(**size, bumper=pad or None, canopy=roof or None)
    except ValueError as exc:
        raise ValueError(f"{called}: {exc}") from None
    if roof and roof["clear"] - size["yard"] < np.ptp(leaf[:, 2]) - 1:
        raise ValueError(f"{called}: its canopy hangs {roof['clear'] - size['yard']:.0f} mm above the floor, lower than the top of its door ({np.ptp(leaf[:, 2]):.0f} mm); "
                         f"clear_mm counts from the yard, so it has to be {np.ptp(leaf[:, 2]) + size['yard']:.0f} or more")
    here = m[:3, :3] @ (np.eye(3) if left else np.diag([-1.0, -1, 1]))
    place = np.eye(4)
    place[:3, :3], place[:3, 3] = here, np.array([*flat(x, edge), top]) / 1000
    box = lambda p: extruded(ifc, [(p["low"][0], p["low"][1]), (p["high"][0], p["low"][1]), (p["high"][0], p["high"][1]), (p["low"][0], p["high"][1])],  # noqa: E731
                             p["high"][2] - p["low"][2], origin=(0, 0, p["low"][2]))
    shape = lambda *ps: ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", [box(p) for p in ps])  # noqa: E731
    x0, y0, x1, y1 = d["hole"]
    cuts = [(floor, y1, -(top - verts[:, 2].min()) - OPENING_PAD_MM)] + ([(res.element(f["dock_wall"]), y1, -size["deep"] - size["base"])] if "dock_wall" in f else [])
    for what, deep, bottom in cuts:
        hole = api.root.create_entity(ifc, ifc_class="IfcOpeningElement", name=f"{f['name']} hole")
        api.geometry.edit_object_placement(ifc, product=hole, is_si=True, matrix=place)
        api.geometry.assign_representation(ifc, product=hole, representation=shape({"low": [x0, -OPENING_PAD_MM, bottom], "high": [x1, deep, OPENING_PAD_MM]}))
        api.feature.add_feature(ifc, feature=hole, element=what)
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=f["name"], predefined_type="NOTDEFINED")
    whole.ObjectType = "Loading dock"
    whole.Description = f"Floor {size['yard']:g} mm above the yard; the leveller reaches {int(docks.reach(size['length']))} mm up or down at 12.5 %"
    contain(ifc, ue.get_container(floor), whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=place)
    concrete = []
    for p in d["parts"]:
        kind = p["name"].split()[0]
        cls, sort, said = {"leveller": ("IfcTransportElement", "USERDEFINED", "Dock leveller"), "bumper": ("IfcDiscreteAccessory", "USERDEFINED", "Dock bumper"),
                           "canopy": ("IfcSlab", "USERDEFINED", "Dock canopy")}.get(kind) or (("IfcSlab", "BASESLAB", None) if p["name"] == "pit base" else ("IfcWall", "RETAININGWALL", None))
        el = api.root.create_entity(ifc, ifc_class=cls, name=f"{f['name']} {p['name']}", predefined_type=None if said or ifc.schema == "IFC2X3" and cls == "IfcWall" else sort)
        if said:
            el.ObjectType = said
            if hasattr(el, "PredefinedType"):
                el.PredefinedType = sort
        api.aggregate.assign_object(ifc, relating_object=whole, products=[el])
        api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=place)
        api.geometry.assign_representation(ifc, product=el, representation=shape(p, d["frame"]) if kind == "leveller" else shape(p))
        concrete += [el] if kind == "pit" else []
    if "material" in f:
        api.material.assign_material(ifc, products=concrete, type="IfcMaterial", material=material_named(ifc, f["material"]))
    return whole


def floor_joints(ifc, res, body, f):
    """Saw cuts in the top of a floor slab, across x and y: at x_mm and y_mm, or evenly with no bay longer than largest_bay_mm."""
    host = res.element(f["floor"])
    lo, hi = world_extent(host)
    many = lambda k: [num(res, c) for c in f[k]] if k in f else None  # noqa: E731
    one = lambda k: num(res, f[k]) if k in f else None  # noqa: E731
    try:
        j = joints.layout(lo, hi, many("x_mm"), many("y_mm"), one("largest_bay_mm"), one("depth_mm"), num(res, f.get("width_mm", 5)))
    except ValueError as exc:
        raise ValueError(f"floor joints '{f['name']}': {exc}") from None
    w, pad, solids = j["width"] / 2, OPENING_PAD_MM, []
    for k, name in enumerate("xy"):
        a, b = lo[1 - k] - pad, hi[1 - k] + pad
        for c in j[name]:
            ring = [(c - w, a), (c + w, a), (c + w, b), (c - w, b)]
            solids.append(extruded(ifc, ring if k == 0 else [(y, x) for x, y in reversed(ring)], j["depth"] + pad))
    op = api.root.create_entity(ifc, ifc_class="IfcOpeningElement", name=f["name"], **({} if ifc.schema == "IFC2X3" else {"predefined_type": "RECESS"}))
    op.ObjectType, op.Description = "Floor joints", f"saw cuts {j['width']:g} wide, {j['depth']:g} deep"  # the plans say this
    api.geometry.edit_object_placement(ifc, product=op, is_si=True, matrix=matrix_mm([0, 0, hi[2] - j["depth"]]))
    api.geometry.assign_representation(ifc, product=op, representation=ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids))
    api.feature.add_feature(ifc, feature=op, element=host)
    return op


def stair_kind(landings):
    """IFC's name for the shape a stair's landings give it."""
    turns = [p["turn"] for p in landings]
    if not turns:
        return "STRAIGHT_RUN_STAIR"
    if len(turns) == 1:
        return {"none": "TWO_STRAIGHT_RUN_STAIR", "left": "QUARTER_TURN_STAIR", "right": "QUARTER_TURN_STAIR"}.get(turns[0], "HALF_TURN_STAIR")
    quarters = turns in (["left"] * len(turns), ["right"] * len(turns))
    return {2: "TWO_QUARTER_TURN_STAIR", 3: "THREE_QUARTER_TURN_STAIR"}.get(len(turns) if quarters else 0, "NOTDEFINED")


STAIRS = {}  # GlobalId -> (its flights and landings, its width, its axes in the world): what a railing on it follows


def stair(ifc, res, body, f):
    """A stair: an IfcStair holding an IfcStairFlight per flight and an IfcSlab (LANDING) per landing. start_mm is the foot
    of the first riser on the line the stair follows; direction_deg the way up (0 = +X, anticlockwise); align as for
    walls. landings: each `after` a riser, turning none, left, right, half_left or half_right."""
    height, width = num(res, f["height_mm"]), num(res, f["width_mm"])
    landings = [{"after": num(res, p["after"]), "turn": p["turn"],
                 **{k: num(res, p[k + "_mm"]) for k in ("length", "gap") if k + "_mm" in p}} for p in f.get("landings", [])]
    try:
        s = shapes.stair_flights(height, num(res, f.get("going_mm", 280)), num(res, f.get("waist_mm", 150)), width, landings,
                                 num(res, f["risers"]) if "risers" in f else None)
    except ValueError as exc:
        raise ValueError(f"stair '{f['name']}': {exc}") from None
    container = res.element(f["container"])
    x, y = (num(res, c) for c in f["start_mm"])
    z = world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))
    aside = {"center": 0.0, "left": width / 2, "right": -width / 2}[f.get("align", "center")]
    m = matrix_mm([x, y, z], num(res, f.get("direction_deg", 0))) @ matrix_mm([0, aside, 0])
    el = api.root.create_entity(ifc, ifc_class="IfcStair", name=f["name"])
    set_kind(el, stair_kind(landings))
    contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    STAIRS[el.GlobalId] = (s, width, m)
    for i, run in enumerate(s["flights"], 1):
        # The side profile stands upright (its y is up) and is extruded across the stair, towards local -Y.
        flight = part_of(ifc, el, "IfcStairFlight", f"{f['name']} Flight" + (f" {i}" if landings else ""),
                         m @ matrix_mm([*run["at"], run["base"]], run["heading"]),
                         extrusion(ifc, body, run["profile"], width, origin=(0, width / 2, 0), axis=(0, -1, 0)))
        if hasattr(flight, "PredefinedType"):
            flight.PredefinedType = "STRAIGHT"
        setattr(flight, "NumberOfRisers" if hasattr(flight, "NumberOfRisers") else "NumberOfRiser", run["risers"])
        flight.NumberOfTreads, flight.RiserHeight = run["risers"] - 1, model_units(ifc, s["riser"])
        flight.TreadLength = model_units(ifc, s["going"])
    for i, p in enumerate(s["landings"], 1):
        part_of(ifc, el, "IfcSlab", f"{f['name']} Landing {i}", m, extrusion(
            ifc, body, p["outline"], p["thickness"], origin=(0, 0, p["top"] - p["thickness"])), predefined_type="LANDING")
    return el


def ramp_kind(landings):
    """IFC's name for the shape a ramp's landings give it."""
    turns = [p["turn"] for p in landings]
    if len(turns) < 2:
        return {"": "STRAIGHT_RUN_RAMP", "none": "TWO_STRAIGHT_RUN_RAMP", "left": "QUARTER_TURN_RAMP", "right": "QUARTER_TURN_RAMP"}.get("".join(turns), "HALF_TURN_RAMP")
    return "TWO_QUARTER_TURN_RAMP" if turns in (["left"] * 2, ["right"] * 2) else "NOTDEFINED"


RAMPS = {}  # GlobalId -> (its runs and landings, its width, its axes in the world): what a railing on it follows


def ramp(ifc, res, body, f):
    """A ramp: an IfcRamp holding an IfcRampFlight per run and an IfcSlab (LANDING) per landing. start_mm is its foot on the line it
    follows, or end_mm the middle of its last edge at the top; direction_deg the way up its first run; landings as ramps.layout."""
    height, width = num(res, f["height_mm"]), num(res, f["width_mm"])
    landings = None if "landings" not in f else [{"turn": p["turn"], **{k: num(res, p[k + "_mm"]) for k in ("up", "length", "gap") if k + "_mm" in p}} for p in f["landings"]]
    try:
        s = ramps.layout(height, width, num(res, f.get("slope_1_in", 12)), landings, num(res, f["thickness_mm"]) if "thickness_mm" in f else None,
                         num(res, f.get("top_landing_mm", 0)))
    except ValueError as exc:
        raise ValueError(f"ramp '{f['name']}': {exc}") from None
    container = res.element(f["container"])
    x, y = (num(res, c) for c in f["end_mm" if "end_mm" in f else "start_mm"])
    z = world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))
    aside = {"center": 0.0, "left": width / 2, "right": -width / 2}[f.get("align", "center")]
    back = [-c for c in s["end"]] if "end_mm" in f else [0, aside]
    m = matrix_mm([x, y, z], num(res, f.get("direction_deg", 0))) @ matrix_mm([*back, 0])
    el = api.root.create_entity(ifc, ifc_class="IfcRamp", name=f["name"])
    set_kind(el, ramp_kind([p for p in s["landings"] if p["turn"]]))
    contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    RAMPS[el.GlobalId] = (s, width, m)
    for i, run in enumerate(s["runs"], 1):  # an upright side profile, extruded across the ramp towards local -Y
        flight = part_of(ifc, el, "IfcRampFlight", f"{f['name']} Run" + (f" {i}" if len(s["runs"]) > 1 else ""), m @ matrix_mm([*run["at"], 0], run["heading"]),
                         extrusion(ifc, body, run["profile"], width, origin=(0, width / 2, 0), axis=(0, -1, 0)))
        if hasattr(flight, "PredefinedType"):
            flight.PredefinedType = "STRAIGHT"
    for i, p in enumerate(s["landings"], 1):
        part_of(ifc, el, "IfcSlab", f"{f['name']} Landing {i}" if p["turn"] else f"{f['name']} Top landing", m, extrusion(
            ifc, body, p["outline"], p["top"] - p["bottom"], origin=(0, 0, p["bottom"])), predefined_type="LANDING")
    return el


def ramp_quantities(ifc, flight):
    """A run's sizes in SI, for Qto_RampFlightBaseQuantities: the quantity rules leave them empty. As IFC defines them: the length
    along the walking line and the area of the slope itself, not of its footprint."""
    k = uu.calculate_unit_scale(ifc)
    solid = next(r for r in flight.Representation.Representations if r.RepresentationIdentifier == "Body").Items[0]
    p = np.array([q.Coordinates for q in solid.SweptArea.OuterCurve.Points], float)[:-1] * k
    after = np.roll(p, -1, axis=0)
    width, side = float(solid.Depth * k), abs(float(np.sum(p[:, 0] * after[:, 1] - after[:, 0] * p[:, 1]))) / 2
    long = float(np.hypot(np.ptp(p[:, 0]), p[p[:, 0] > p[:, 0].max() - 1e-6][:, 1].max() - p[p[:, 0] < p[:, 0].min() + 1e-6][:, 1].max()))
    return {"Length": long, "Width": width, "GrossArea": long * width, "NetArea": long * width, "GrossVolume": side * width, "NetVolume": side * width}


def railing(ifc, res, body, f):
    """A railing: an IfcRailing of posts, a top rail and balusters. on and side put it beside a stair or a ramp made in this job,
    round its landings too; path_mm is the middle line of one that stands on a floor."""
    try:
        if "on" in f:
            whole = res.element(f["on"])
            if whole.GlobalId not in {**STAIRS, **RAMPS}:
                raise ValueError(f"`on` must be a stair or ramp feature of this job, not {whole.is_a()} {whole.Name!r}")
            s, width, m = {**STAIRS, **RAMPS}[whole.GlobalId]
            where, container = (
                ramps.beside(s, width, f["side"], f.get("leave_top_landing_open", False)) if whole.GlobalId in RAMPS else railings.beside(s, width, f["side"])), ue.get_container(whole)
        else:
            container = res.element(f["container"])
            where = railings.along([[num(res, c) for c in p] for p in f["path_mm"]], f.get("closed", False))
            m = matrix_mm([0, 0, world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))])
        pieces = railings.build(where, num(res, f.get("height_mm", 1000)), num(res, f.get("gap_mm", 100)))
    except ValueError as exc:
        raise ValueError(f"railing '{f['name']}': {exc}") from None
    el = api.root.create_entity(ifc, ifc_class="IfcRailing", name=f["name"], predefined_type="GUARDRAIL")
    contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    solids = []
    for p in pieces:  # side profiles that stand upright, extruded across the railing towards its right
        (x, y), (c, d), half = p["at"], p["way"], p["thick"] / 2
        solids.append(extruded(ifc, p["profile"], p["thick"], origin=(x - d * half, y + c * half, 0), axis=(d, -c, 0), ref=(c, d, 0)))
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(
        body, body.ContextIdentifier, "SweptSolid", solids))
    LENGTHS[el.GlobalId] = railings.length(where) / 1000
    return el


LENGTHS = {}  # GlobalId -> a railing's length along its top rail (m)


def railing_length(el):
    """A railing's length along its top rail in SI (None for one this job didn't make): the quantity rules give none."""
    return LENGTHS.get(el.GlobalId)


def roof_slab(ifc, body, whole, name, m, outline, z, vertical):
    """One plane of a roof: its outline on plan with the height of its underside at each corner, and how thick it is measured upright."""
    pts = np.array([(a, b, c) for (a, b), c in zip(outline, z)], float)
    ex = (pts[1] - pts[0]) / np.linalg.norm(pts[1] - pts[0])
    n = np.cross(pts, np.roll(pts, -1, axis=0)).sum(0)  # summed over the outline, which may have inner corners
    n /= np.linalg.norm(n)
    ey = np.cross(n, ex)
    flat = [((q - pts[0]) @ ex, (q - pts[0]) @ ey) for q in pts]
    up = (ex[2], ey[2], n[2])  # straight up, in the sloping plane's own axes: plumb eaves and clean mitres
    return part_of(ifc, whole, "IfcSlab", name, m, extrusion(ifc, body, flat, vertical, origin=pts[0], axis=n, ref=ex, direction=up), predefined_type="ROOF")


def roof(ifc, res, body, f):
    """A pitched roof over a rectangle: an IfcRoof holding one IfcSlab (ROOF) per plane. corner_mm and size_mm are the
    walls' outer faces, base_mm the wall tops above the storey; gable_wall_mm also builds the end walls up to it. wings
    are lower roofs at right angles that run into an eaves side: L, T, U and cross shapes."""
    length, width = (num(res, c) for c in f["size_mm"])
    pitch, options = num(res, f["pitch_deg"]), {"ridge": f.get("ridge"), "low_side": f.get("low_side")}
    options["wings"] = [{"side": w["side"], **{k: num(res, w[k + "_mm"]) for k in ("offset", "width", "length")}} for w in f.get("wings", [])]
    try:
        r = shapes.roof(f["shape"], length, width, pitch, num(res, f["thickness_mm"]), num(res, f.get("overhang_mm", 0)), **options)
        ends = shapes.gable_walls(f["shape"], length, width, pitch, num(res, f["gable_wall_mm"]), **options) if "gable_wall_mm" in f else []
    except ValueError as exc:
        raise ValueError(f"roof '{f['name']}': {exc}") from None
    container = res.element(f["container"])
    x, y = (num(res, c) for c in f["corner_mm"])
    m = matrix_mm([x, y, world_si(ifc, container)[2, 3] * 1000 + num(res, f["base_mm"])], num(res, f.get("rotation_z_deg", 0)))
    el = api.root.create_entity(ifc, ifc_class="IfcRoof", name=f["name"])
    set_kind(el, {"gable": "GABLE_ROOF", "hip": "HIP_ROOF", "shed": "SHED_ROOF"}[f["shape"]])
    contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    for p in r["planes"]:
        roof_slab(ifc, body, el, f"{f['name']} {p['side']}", m, p["outline"], p["z"], r["vertical"])
    t = num(res, f["gable_wall_mm"]) if ends else 0
    for w in ends:
        wall_el = api.root.create_entity(ifc, ifc_class="IfcWall", name=f"{f['name']} Gable {w['side']}")
        contain(ifc, container, wall_el)
        api.geometry.edit_object_placement(ifc, product=wall_el, is_si=True, matrix=m @ matrix_mm(
            [*w["start"], 0], math.degrees(math.atan2(w["direction"][1], w["direction"][0]))))
        api.geometry.assign_representation(ifc, product=wall_el, representation=extrusion(
            ifc, body, w["profile"], t, origin=(0, t, 0), axis=(0, -1, 0)))
    return el


def grid_lines(ifc, res, body, f):
    """The building's named grid: x holds the names and places of the lines across X (its U axes), y those across Y (its V axes). Every line
    runs past the outermost lines of the other direction."""
    container = res.element(f["container"]) if "container" in f else ifc.by_type("IfcBuilding")[0]
    grid = api.root.create_entity(ifc, ifc_class="IfcGrid", name=f["name"])
    contain(ifc, container, grid)
    api.geometry.edit_object_placement(ifc, product=grid, matrix=matrix_mm([0, 0, world_si(ifc, container)[2, 3] * 1000]), is_si=True)
    past = 2000
    for axes, own, other, at in (("UAxes", f["x"], f["y"], lambda v, w: (v, w)), ("VAxes", f["y"], f["x"], lambda v, w: (w, v))):
        ends = min(other["at_mm"]) - past, max(other["at_mm"]) + past
        made = [ifc.createIfcGridAxis(name, ifc.createIfcPolyline([ifc.createIfcCartesianPoint(tuple(float(model_units(ifc, c)) for c in at(v, e))) for e in ends]), True)
                for name, v in zip(own["names"], own["at_mm"])]
        setattr(grid, axes, made)
    return grid


def column(ifc, res, body, f):
    """An upright column standing at at_mm, base_mm above its storey. Unturned, its profile's width runs along X and its
    depth along Y."""
    x, y = (num(res, c) for c in f["at_mm"])
    container = res.element(f["container"])
    m = matrix_mm([x, y, world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))], num(res, f.get("rotation_z_deg", 0)))
    return _member(ifc, res, body, f, "IfcColumn", container, m, num(res, f["height_mm"]))


def beam(ifc, res, body, f):
    """A beam from start_mm to end_mm (its middle line on plan), its top top_mm above the storey, or going up or down to end_top_mm.
    A rafter or a brace is an IfcMember; a rafter's ends are cut plumb unless the job says otherwise."""
    start, end = ([num(res, c) for c in f[k]] for k in ("start_mm", "end_mm"))
    container, top, kind = res.element(f["container"]), num(res, f["top_mm"]), f.get("kind", "beam")
    m = np.eye(4)
    try:  # along the member is its own +Z, up is +Y
        m[:3, :3], length, lean = framing.slope(start, end, num(res, f.get("end_top_mm", top)) - top, f.get("cut", CUTS.get(kind)) == "plumb")
    except ValueError as exc:
        raise ValueError(f"beam '{f['name']}': {exc}") from None
    m[:3, 3] = np.array([*start, world_si(ifc, container)[2, 3] * 1000 + top]) / 1000
    return _member(ifc, res, body, f, "IfcBeam" if kind == "beam" else "IfcMember", container, m, length, kind.upper(), lean)


CUTS = {"rafter": "plumb"}  # how a kind of beam is cut when the job doesn't say; the others square


def _member(ifc, res, body, f, ifc_class, container, m, length, sort="COLUMN", lean=0.0):
    what = f"{'column' if ifc_class == 'IfcColumn' else 'beam'} '{f['name']}'"
    said = f["profile"]
    if not isinstance(said, str):
        said = {k.removesuffix("_mm"): v if k == "shape" else num(res, v) for k, v in said.items()}
    try:
        s = framing.section(said)
    except ValueError as exc:
        raise ValueError(f"{what}: {exc}") from None
    if length < 1:
        raise ValueError(f"{what}: is {length:.2f} mm long")
    cuts, solid = [], length
    if ifc_class != "IfcColumn":  # its line is the middle of its top
        m, half, before = m.copy(), s["depth"] / 2000, 0.0
        if lean:  # longer, and both ends cut off upright through the line's ends
            before = max(lean, 0) * s["depth"] + 10
            solid = length + abs(lean) * s["depth"] + 20
            out = np.array([0.0, -lean, 1.0]) / math.hypot(1, lean)
            cuts = [{"location": (0.0, half, at / 1000), "normal": tuple(float(v) for v in way)} for at, way in ((before, -out), (before + length, out))]
        m[:3, 3] -= m[:3, 1] * half + m[:3, 2] * before / 1000
    el = api.root.create_entity(ifc, ifc_class=ifc_class, name=f["name"])
    if ifc.schema != "IFC2X3":  # there only the type says what kind it is
        set_kind(el, sort)
    if container.is_a("IfcElementAssembly"):
        api.aggregate.assign_object(ifc, relating_object=container, products=[el])
    else:
        contain(ifc, container, el)
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
    kind, profile = member_type(ifc, ifc_class, s, f.get("material"), sort)
    api.type.assign_type(ifc, related_objects=[el], relating_type=kind)
    rep = api.geometry.add_profile_representation(ifc, context=body, profile=profile, depth=solid / 1000, **({"clippings": cuts} if cuts else {}))
    api.geometry.assign_representation(ifc, product=el, representation=rep)
    return el


MEMBER_TYPES = {}  # (class, sort, section, material) -> GlobalIds of the type made for it in this job and the id of its profile


def member_type(ifc, ifc_class, s, material, sort):
    """The type that members of one section and material share, and its profile. The material is what the job says; a
    member without one gets none."""
    key = (ifc_class, sort, tuple(sorted(s.items(), key=str)), material)
    for guid, profile in MEMBER_TYPES.get(key, []):
        try:
            return ifc.by_guid(guid), ifc.by_id(profile)
        except RuntimeError:
            pass  # another file's
    u = lambda k: float(model_units(ifc, s[k]))  # noqa: E731
    what = {"i": "IfcIShapeProfileDef", "rectangle": "IfcRectangleProfileDef", "circle": "IfcCircleProfileDef",
            "box": "IfcRectangleHollowProfileDef", "pipe": "IfcCircleHollowProfileDef"}[s["shape"]]
    sizes = {"i": lambda: {"OverallWidth": u("width"), "OverallDepth": u("depth"), "WebThickness": u("web"), "FlangeThickness": u("flange"),
                           "FilletRadius": u("radius") if s["radius"] else None},
             "rectangle": lambda: {"XDim": u("width"), "YDim": u("depth")}, "circle": lambda: {"Radius": u("width") / 2},
             "box": lambda: {"XDim": u("width"), "YDim": u("depth"), "WallThickness": u("wall")},
             "pipe": lambda: {"Radius": u("width") / 2, "WallThickness": u("wall")}}[s["shape"]]()
    profile = ifc.create_entity(what, ProfileType="AREA", ProfileName=s["name"], Position=ifc.createIfcAxis2Placement2D(
        ifc.createIfcCartesianPoint((0.0, 0.0))), **sizes)
    kind = api.root.create_entity(ifc, ifc_class=ifc_class + "Type", name=s["name"], predefined_type=sort)
    stuff = None
    if material:
        stuff = material_named(ifc, material)
    if ifc.schema != "IFC2X3":
        layers = api.material.add_material_set(ifc, name=s["name"], set_type="IfcMaterialProfileSet")
        api.material.add_profile(ifc, profile_set=layers, profile=profile, **({"material": stuff} if stuff else {}))
        api.material.assign_material(ifc, products=[kind], type="IfcMaterialProfileSet", material=layers)
    elif stuff:
        api.material.assign_material(ifc, products=[kind], type="IfcMaterial", material=stuff)
    MEMBER_TYPES.setdefault(key, []).append((kind.GlobalId, profile.id()))
    return kind, profile


def material_named(ifc, name):
    return next((m for m in ifc.by_type("IfcMaterial") if m.Name == name), None) or api.material.add_material(ifc, name=name)


def steel_hall(ifc, res, body, f):
    """The steel of a hall with portal frames (halls.layout): an IfcElementAssembly that holds one per frame (columns, rafters, haunches and base
    plates) and the eaves beams and braces between them. at_mm is the middle of its first column; it runs along direction_deg, its span to the left."""
    optional = {k: num(res, f[k + "_mm"]) for k in ("haunch_length", "haunch_depth", "apex_haunch") if k + "_mm" in f}
    said = {k: f[k] if isinstance(f[k], str) else {x.removesuffix("_mm"): v if x == "shape" else num(res, v) for x, v in f[k].items()}
            for k in ("column", "rafter", "eaves_beam", "brace")}
    bays = [num(res, b) for b in f["bays_mm"]] if "bays_mm" in f else [num(res, f["bay_mm"])] * int(num(res, f["bays"]))
    try:
        h = halls.layout(num(res, f["span_mm"]), bays, num(res, f["eaves_mm"]), num(res, f.get("pitch_deg", 6)), **{k: framing.section(p) for k, p in said.items()},
                         spans=num(res, f.get("spans", 1)), plate=num(res, f.get("base_plate_mm", 25)), braced=f.get("braced_bays"), **optional)
    except ValueError as exc:
        raise ValueError(f"steel hall '{f['name']}': {exc}") from None
    container, called = res.element(f["container"]), f["name"]
    x, y = (num(res, c) for c in f["at_mm"])
    m = matrix_mm([x, y, world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))], num(res, f.get("direction_deg", 0)))
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=called, predefined_type="NOTDEFINED")
    whole.ObjectType = "Steel hall"
    contain(ifc, container, whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=m)
    frames = []
    for n, along in enumerate(h["frames"], 1):
        frame = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=f"{called} frame {n}", predefined_type="RIGID_FRAME")
        api.aggregate.assign_object(ifc, relating_object=whole, products=[frame])
        api.geometry.edit_object_placement(ifc, product=frame, is_si=True, matrix=m @ matrix_mm([along, 0, 0]))
        frames.append(frame)
    bare, names = [], {}
    for p in h["parts"]:
        kind, owner = p["kind"], frames[p["frame"] - 1] if "frame" in p else whole
        name = f"{called} {kind.replace('_', ' ')} {p.get('frame', p.get('bay'))}." + str(p.get("line") or p["slope"])
        names[name] = names.get(name, 0) + 1
        name += f" {names[name]}" if names[name] > 1 else ""
        of = lambda what: {"name": name, "profile": f[what], **({"material": f["material"]} if "material" in f else {})}  # noqa: E731, B023
        if kind == "column":
            _member(ifc, res, body, of("column"), "IfcColumn", owner, m @ matrix_mm([*p["at"], p["base"]]), p["height"])
        elif kind in ("rafter", "eaves_beam", "wall_brace", "roof_brace"):
            brace = kind.endswith("brace")
            start, end = (p["from"], p["to"]) if brace else ([*p["start"], p["top"]], [*p["end"], p["end_top"]])
            t = np.eye(4)
            t[:3, :3], length, lean = framing.slope(start[:2], end[:2], end[2] - start[2], kind == "rafter")
            t[:3, 3] = np.array(start) / 1000
            if brace:  # _member wants the top of it
                t[:3, 3] += t[:3, 1] * framing.section(said["brace"])["depth"] / 2000
            _member(ifc, res, body, of("brace" if brace else kind), "IfcBeam" if kind == "eaves_beam" else "IfcMember", owner, m @ t, length,
                    {"eaves_beam": "BEAM", "rafter": "RAFTER"}.get(kind, "BRACE"), lean)
        elif kind == "base_plate":
            wide, deep, thick = p["size"]
            bare.append(part_of(ifc, owner, "IfcPlate", name, m @ matrix_mm([*p["at"], 0]), extrusion(
                ifc, body, [[-wide / 2, -deep / 2], [wide / 2, -deep / 2], [wide / 2, deep / 2], [-wide / 2, deep / 2]], thick)))
        else:  # a haunch: its web and its flange, upright outlines extruded along the hall
            solids = []
            for outline, thick in ((p["web"], p["web_mm"]), (p["flange"], p["flange_mm"])):
                turn = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1]))
                solids.append(extruded(ifc, outline if turn > 0 else outline[::-1], thick, origin=(-thick / 2, 0, 0), axis=(1, 0, 0), ref=(0, 1, 0)))
            el = part_of(ifc, owner, "IfcMember", name, m @ matrix_mm([h["frames"][p["frame"] - 1], 0, 0]),
                         ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids))
            el.ObjectType = "HAUNCH"
            if hasattr(el, "PredefinedType"):
                el.PredefinedType = "USERDEFINED"
            bare.append(el)
    if "material" in f and bare:
        api.material.assign_material(ifc, products=bare, type="IfcMaterial", material=material_named(ifc, f["material"]))
    HALLS[whole.GlobalId] = (h, m)
    return whole


def pipe_rack(ifc, res, body, f):
    """A pipe rack (racks.layout): an IfcElementAssembly with its columns, base plates, beams, stringers and braces. at_mm is the middle of its first column; it
    runs along direction_deg, its width to the left."""
    said = {k: f[k] if isinstance(f[k], str) else {x.removesuffix("_mm"): v if x == "shape" else num(res, v) for x, v in f[k].items()} for k in ("column", "beam", "stringer", "brace")}
    bays = [num(res, b) for b in f["bays_mm"]] if "bays_mm" in f else [num(res, f["bay_mm"])] * int(num(res, f["bays"]))
    try:
        r = racks.layout(num(res, f["width_mm"]), bays, [num(res, z) for z in f["levels_mm"]], **{k: framing.section(p) for k, p in said.items()},
                         between=num(res, f.get("beams_between", 1)), plate=num(res, f.get("base_plate_mm", 25)), braced=f.get("braced_bays"))
    except ValueError as exc:
        raise ValueError(f"pipe rack '{f['name']}': {exc}") from None
    container, called = res.element(f["container"]), f["name"]
    x, y = (num(res, c) for c in f["at_mm"])
    m = matrix_mm([x, y, world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))], num(res, f.get("direction_deg", 0)))
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=called, predefined_type="NOTDEFINED")
    whole.ObjectType = "Pipe rack"
    contain(ifc, container, whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=m)
    plates, count = [], {}
    for p in r["parts"]:
        kind = p["kind"]
        name = f"{called} " + {"column": "column {frame}.{line}", "base_plate": "base plate {frame}.{line}", "beam": "beam {frame} level {level}", "stringer": "stringer {bay}.{line} level {level}",
                               "between": "beam {bay}{letter} level {level}", "brace": "brace {bay}.{line}"}[kind].format(**p, letter=chr(96 + p.get("number", 1)))
        if kind == "brace":
            count[name] = count.get(name, 0) + 1
            name += f" {count[name]}"
        if kind == "base_plate":
            wide, deep, thick = p["size"]
            plates.append(part_of(ifc, whole, "IfcPlate", name, m @ matrix_mm([*p["at"], 0]), extrusion(
                ifc, body, [[-wide / 2, -deep / 2], [wide / 2, -deep / 2], [wide / 2, deep / 2], [-wide / 2, deep / 2]], thick)))
            continue
        of = {"name": name, "profile": f["beam" if kind == "between" else kind], **({"material": f["material"]} if "material" in f else {})}
        if kind == "column":
            _member(ifc, res, body, of, "IfcColumn", whole, m @ matrix_mm([*p["at"], p["base"]]), p["height"])
            continue
        start, end = (p["from"], p["to"]) if kind == "brace" else ([*p["start"], p["top"]], [*p["end"], p["top"]])
        t = np.eye(4)
        t[:3, :3], length, lean = framing.slope(start[:2], end[:2], end[2] - start[2], False)
        t[:3, 3] = np.array(start) / 1000
        if kind == "brace":  # _member wants the top of it
            t[:3, 3] += t[:3, 1] * framing.section(said["brace"])["depth"] / 2000
        _member(ifc, res, body, of, "IfcMember" if kind == "brace" else "IfcBeam", whole, m @ t, length, "BRACE" if kind == "brace" else "BEAM", lean)
    if "material" in f and plates:
        api.material.assign_material(ifc, products=plates, type="IfcMaterial", material=material_named(ifc, f["material"]))
    return whole


def platform(ifc, res, body, f):
    """A platform or walkway (platforms.layout): an IfcElementAssembly with its columns, base plates, beams, joists, deck, railings and ladders. at_mm is the
    deck's corner at its start, on its right; it runs along direction_deg, its width to the left."""
    said = {k: f[k] if isinstance(f[k], str) else {x.removesuffix("_mm"): v if x == "shape" else num(res, v) for x, v in f[k].items()} for k in ("column", "beam", "joist")}
    base, deck = num(res, f.get("base_mm", 0)), num(res, f.get("deck_mm", 30))
    size = [num(res, f[k]) for k in ("length_mm", "width_mm")]
    top = num(res, f["top_mm"]) - base
    ladders = [{"side": x["side"], "at": num(res, x["at_mm"]), **({"cage": x["cage"]} if "cage" in x else {})} for x in f.get("ladders", [])]
    openings = [{"side": x["side"], "at": num(res, x["at_mm"]), "width": num(res, x["width_mm"])} for x in f.get("openings", [])]
    try:
        r = platforms.layout(*size, top, **{k: framing.section(p) for k, p in said.items()}, deck=deck, bay=num(res, f.get("bay_mm", 4000)), span=num(res, f.get("span_mm", 6000)), joists=num(res, f.get("joists_mm", 1000)),
                             plate=num(res, f.get("base_plate_mm", 20)), railing=num(res, f.get("railing_mm", 1100)), ladders=ladders, openings=openings)
    except ValueError as exc:
        raise ValueError(f"platform '{f['name']}': {exc}") from None
    container, called = res.element(f["container"]), f["name"]
    x, y = (num(res, c) for c in f["at_mm"])
    m = matrix_mm([x, y, world_si(ifc, container)[2, 3] * 1000 + base], num(res, f.get("direction_deg", 0)))
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=called, predefined_type="NOTDEFINED")
    whole.ObjectType = "Platform"
    contain(ifc, container, whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=m)
    box = lambda a, b, c, d: [(a, c), (b, c), (b, d), (a, d)]  # noqa: E731
    plain = []
    for p in r["parts"]:
        kind = p["kind"]
        name = f"{called} " + {"column": "column {frame}.{line}", "base_plate": "base plate {frame}.{line}", "beam": "beam {frame}.{field}", "edge": "{where} beam {bay}.{line}",
                               "joist": "joist {bay}.{field}.{number}", "deck": "deck"}[kind].format(**p, where="edge" if p.get("line") in (1, len(r["lines"])) else "inner")
        if kind == "deck":
            long, wide, thick = p["size"]
            plain.append(part_of(ifc, whole, "IfcPlate", name, m @ matrix_mm([0, 0, p["base"]]), extrusion(ifc, body, box(0, long, 0, wide), thick)))
            plain[-1].ObjectType = "Deck"
        elif kind == "base_plate":
            wide, deep, thick = p["size"]
            plain.append(part_of(ifc, whole, "IfcPlate", name, m @ matrix_mm([*p["at"], 0]), extrusion(ifc, body, box(-wide / 2, wide / 2, -deep / 2, deep / 2), thick)))
        else:
            of = {"name": name, "profile": f["beam" if kind == "edge" else kind], **({"material": f["material"]} if "material" in f else {})}
            if kind == "column":
                _member(ifc, res, body, of, "IfcColumn", whole, m @ matrix_mm([*p["at"], p["base"]]), p["height"])
                continue
            t = np.eye(4)
            t[:3, :3], length, lean = framing.slope(p["start"], p["end"], 0, False)
            t[:3, 3] = np.array([*p["start"], p["top"]]) / 1000
            _member(ifc, res, body, of, "IfcBeam", whole, m @ t, length, "JOIST" if kind == "joist" else "BEAM", lean)

    def solids(prisms, side, middle, up):
        """Upright prisms given along a side of the deck and out from it."""
        at = platforms.turned(side, *size)
        return ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", [
            extruded(ifc, [at(middle + a, out) for a, out in line], high - low, origin=(0, 0, up + low)) for line, low, high in prisms])

    for i, q in enumerate(r["railings"], 1):
        prisms = [(box(b["from"], b["to"], -b["inset"] - b["thick"] / 2, -b["inset"] + b["thick"] / 2), b["low"], b["high"]) for b in q["bars"]]
        prisms += [(box(p["at"] - p["wide"] / 2, p["at"] + p["wide"] / 2, -q["inset"] - p["wide"] / 2, -q["inset"] + p["wide"] / 2), p["low"], p["high"]) for p in q["posts"]]
        plain.append(part_of(ifc, whole, "IfcRailing", f"{called} railing {i}", m, solids(prisms, q["side"], 0, top), predefined_type="GUARDRAIL"))
        LENGTHS[plain[-1].GlobalId] = (q["to"] - q["from"]) / 1000
    for i, q in enumerate(r["ladders"], 1):
        el = part_of(ifc, whole, "IfcStair", f"{called} ladder {i}", m, solids(platforms.ladder_solids(q, top, deck), q["side"], q["at"], 0))
        set_kind(el, "LADDER" if ifc.schema == "IFC4X3" else "USERDEFINED")
        el.ObjectType = "Ladder"
        plain.append(el)
    if "material" in f:
        api.material.assign_material(ifc, products=plain, type="IfcMaterial", material=material_named(ifc, f["material"]))
    return whole


def pallet_racking(ifc, res, body, f):
    """Pallet racking (racking.layout): an IfcElementAssembly with its frames, pairs of beams and spacers. at_mm is the outer corner of its first frame, on its
    right; the rows run along direction_deg, the next ones lie to the left. Frames, beams and spacers of one size share one shape."""
    load = tuple(num(res, f["pallet"][k]) for k in ("width_mm", "depth_mm", "height_mm"))
    more = {k: num(res, f[k + "_mm"]) for k in ("frame_depth", "back_gap", "beam", "above", "lift") if k + "_mm" in f}
    tunnels = [{"bay": int(num(res, t["bay"])), "height": num(res, t["height_mm"])} for t in f.get("tunnels", [])]
    try:
        r = racking.layout(f["rows"], int(num(res, f["bays"])), num(res, f["bay_mm"]), num(res, f.get("aisle_mm", 0)), [num(res, z) for z in f["levels_mm"]], load, truck=f.get("truck", "reach"),
                           per_bay=int(num(res, f["per_bay"])) if "per_bay" in f else None, floor=f.get("floor", True), tunnels=tunnels, **more)
    except ValueError as exc:
        raise ValueError(f"pallet racking '{f['name']}': {exc}") from None
    container, called = res.element(f["container"]), f["name"]
    x, y = (num(res, c) for c in f["at_mm"])
    m = matrix_mm([x, y, world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("base_mm", 0))], num(res, f.get("direction_deg", 0)))
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=called, predefined_type="NOTDEFINED")
    whole.ObjectType = "Pallet racking"
    whole.Description = f"{r['places']} pallet places, loads {load[0]:g} x {load[1]:g} x {load[2]:g} mm"  # pitplan.py puts the number on the plan
    contain(ifc, container, whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=m)
    u = lambda v: float(model_units(ifc, v))  # noqa: E731
    shapes, parts = {}, []

    def tube(size, sheet, a, b):
        """A square or oblong tube from a to b: size across it, first the one that lies level."""
        a, b = np.array(a, float), np.array(b, float)
        along = (b - a) / np.linalg.norm(b - a)
        level = np.array([1.0, 0, 0]) if abs(along[0]) < 0.5 else np.array([0, 1.0, 0])
        at = ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint([u(v) for v in a]), ifc.createIfcDirection(along.tolist()), ifc.createIfcDirection(level.tolist()))
        flat = ifc.createIfcAxis2Placement2D(ifc.createIfcCartesianPoint((0.0, 0.0)), None)
        area = ifc.createIfcRectangleHollowProfileDef("AREA", None, flat, u(size[0]), u(size[1]), u(sheet), None, None)
        return ifc.createIfcExtrudedAreaSolid(area, at, ifc.createIfcDirection((0.0, 0.0, 1.0)), u(np.linalg.norm(b - a)))

    def put(ifc_class, kind, name, at, solids):
        if kind not in shapes:
            zero = ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
            shapes[kind] = ifc.createIfcRepresentationMap(zero, ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids()))
        to = ifc.createIfcCartesianTransformationOperator3D(None, None, ifc.createIfcCartesianPoint((0.0, 0.0, 0.0)), 1.0, None)
        el = part_of(ifc, whole, ifc_class, name, m @ matrix_mm(at), ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "MappedRepresentation", [ifc.createIfcMappedItem(shapes[kind], to)]))
        el.ObjectType = kind
        parts.append(el)

    deep, (wide, thick), (across, along, plate) = r["rows"][0][1], racking.UPRIGHT, racking.FOOT
    sheet, beam, bay = racking.SHEET, more.get("beam", 120.0), num(res, f["bay_mm"])

    def frame():
        middles = [thick / 2, deep - thick / 2]
        out = [extruded(ifc, [(wide / 2 - across / 2, q - along / 2), (wide / 2 + across / 2, q - along / 2), (wide / 2 + across / 2, q + along / 2), (wide / 2 - across / 2, q + along / 2)], plate) for q in middles]
        out += [tube((wide, thick), sheet, (wide / 2, q, plate), (wide / 2, q, r["frame_height"])) for q in middles]
        return out + [tube((racking.BRACE, racking.BRACE), 1.5, (wide / 2, *a), (wide / 2, *b)) for a, b in r["frames"][0]["braces"]]

    def beams():
        w, t = racking.BEAM
        return [tube((w, beam), t, (0, q, -beam / 2), (bay, q, -beam / 2)) for q in (10 + w / 2, deep - 10 - w / 2)]

    for p in r["frames"]:
        put("IfcMember", "Rack frame", f"{called} frame {p['row']}.{p['line']}", [*p["at"], 0], frame)
    for p in r["beams"]:
        put("IfcBeam", "Rack beams", f"{called} beams {p['row']}.{p['bay']} level {p['level']}", [p["from"], p["y"], p["top"]], beams)
    for p in r["spacers"]:
        for i, z in enumerate(p["z"], 1):
            put("IfcMember", "Rack spacer", f"{called} spacer {p['row']}.{p['line']}.{i}", [p["x"] + wide / 2, p["from"], z],
                lambda p=p: [tube((racking.BRACE, racking.BRACE), 1.5, (0, 0, 0), (0, p["to"] - p["from"], 0))])
    if "material" in f:
        api.material.assign_material(ifc, products=parts, type="IfcMaterial", material=material_named(ifc, f["material"]))
    return whole


def vessel(ifc, res, body, f):
    import vesselwork  # it needs this module first
    return vesselwork.vessel(ifc, res, body, f)


HALLS = {}  # GlobalId of a steel hall made in this job -> its halls.layout() and where it stands
SKINS = {}  # GlobalId of a hall cladding's steel -> {"roof": GlobalId, "walls": {wall: GlobalId}}
WALL_NAMES = {"first_line": "first line", "last_line": "last line", "start": "start gable", "end": "end gable"}


def hall_cladding(ifc, res, body, f):
    """The skin of a steel hall of the same job (cladding.layout): an IfcElementAssembly with the purlins, rails, gable posts and door frames, an IfcRoof
    with a slab per slope and four IfcWalls, with their openings, doors and windows. Returns the assembly; SKINS has the rest."""
    hall = res.element(f["hall"])
    if hall.GlobalId not in HALLS:
        raise ValueError(f"hall cladding '{f['name']}': hall has to be the alias of a steel_hall made earlier in this job")
    h, m = HALLS[hall.GlobalId]
    said = {k: f[k] if isinstance(f[k], str) else {x.removesuffix("_mm"): v if x == "shape" else num(res, v) for x, v in f[k].items()} for k in ("purlin", "rail", "post")}
    more = {k: num(res, f[k + "_mm"]) for k in ("purlin_spacing", "rail_spacing", "post_spacing", "base", "overhang") if k + "_mm" in f}
    holes = [{"name": o["name"], "wall": o["wall"], "sill": num(res, o.get("sill_mm", 0)), **{k: num(res, o[k + "_mm"]) for k in ("offset", "width", "height")}} for o in f.get("openings", [])]
    try:
        c = cladding.layout(h, **{k: framing.section(p) for k, p in said.items()}, roof=num(res, f["roof_mm"]), wall=num(res, f["wall_mm"]), openings=holes, **more)
    except ValueError as exc:
        raise ValueError(f"hall cladding '{f['name']}': {exc}") from None
    container, called = ue.get_container(hall), f["name"]
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=f"{called} steel", predefined_type="NOTDEFINED")
    whole.ObjectType = "Hall cladding"
    contain(ifc, container, whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=m)
    names = {}
    for p in c["parts"]:
        kind = p["kind"]
        name = {"purlin": lambda: f"purlin {p['slope']}.{p['row']} bay {p['bay']}", "rail": lambda: f"rail {WALL_NAMES[p['wall']]} {p['row']}",  # noqa: B023
                "post": lambda: f"post {WALL_NAMES[p['wall']]}"}.get(kind, lambda: f"{p['of']} {kind}")()  # noqa: B023
        names[name] = names.get(name, 0) + 1
        of = {"name": f"{called} {name}" + (f".{names[name]}" if kind in ("rail", "post", "jamb") else ""), "profile": f[kind if kind in ("purlin", "post") else "rail"],
              **({"material": f["material"]} if "material" in f else {})}
        if kind == "post":  # its depth along the hall
            _member(ifc, res, body, of, "IfcColumn", whole, m @ matrix_mm([*p["at"], 0], 90), p["height"])
            continue
        start, end, t = np.array(p["from"], float), np.array(p["to"], float), np.eye(4)
        length = float(np.linalg.norm(end - start))
        along = (end - start) / length
        t[:3, :3], t[:3, 3] = np.stack([np.cross(p["up"], along), p["up"], along], 1), start / 1000
        _member(ifc, res, body, of, "IfcMember", whole, m @ t, length, {"purlin": "PURLIN", "jamb": "POST"}.get(kind, "MEMBER"))
    roof_el = api.root.create_entity(ifc, ifc_class="IfcRoof", name=f"{called} roof")
    set_kind(roof_el, "GABLE_ROOF" if h["steep"] else "FLAT_ROOF")
    contain(ifc, container, roof_el)
    api.geometry.edit_object_placement(ifc, product=roof_el, is_si=True, matrix=m)
    panels = [roof_slab(ifc, body, roof_el, f"{called} roof {p['slope']}", m, p["outline"], p["z"], p["vertical"]) for p in c["roof"]]
    walls = {}
    for w in c["walls"]:
        el = walls[w["wall"]] = api.root.create_entity(ifc, ifc_class="IfcWall", name=f"{called} {WALL_NAMES[w['wall']]}")
        contain(ifc, container, el)
        api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m @ matrix_mm([*w["origin"], 0], w["turn"]))
        api.geometry.assign_representation(ifc, product=el, representation=extrusion(ifc, body, w["outline"], w["thick"], origin=(0, w["thick"], 0), axis=(0, -1, 0)))
        panels.append(el)
    if "panel_material" in f:
        api.material.assign_material(ifc, products=panels, type="IfcMaterial", material=material_named(ifc, f["panel_material"]))
    middle = m @ matrix_mm([h["frames"][-1] / 2, h["lines"][-1] / 2, 0])
    for o, hole in zip(f.get("openings", []), c["openings"]):
        inside = (np.linalg.inv(world_si(ifc, walls[o["wall"]])) @ middle)[1, 3] > 0
        opening(ifc, res, body, {"of": called, "gear": {"side": "left" if inside else "right", "gap": framing.section(said["rail"])["depth"]}, **{k: o[k] for k in ("name", "width_mm", "height_mm", "sill_mm", "fill") if k in o}, "host": {"guid": walls[o["wall"]].GlobalId}, "offset_mm": hole["along"], "through_plinth": True})
    SKINS[whole.GlobalId] = {"roof": roof_el.GlobalId, "walls": {k: el.GlobalId for k, el in walls.items()}}
    SKIN_LAYOUTS[whole.GlobalId] = c
    return whole


SKIN_LAYOUTS = {}  # the same GlobalId -> its cladding.layout()
FOOTINGS = {"strip": "STRIP_FOOTING", "ground_beam": "FOOTING_BEAM"}


def footing(ifc, res, body, f):
    """A pad (at_mm, size_mm, turned by direction_deg, with or without a pedestal on it) or a strip or ground beam from start_mm to end_mm. top_mm is
    where it ends above the storey: with a pedestal, that one's top."""
    container, depth, top = res.element(f["container"]), num(res, f["depth_mm"]), num(res, f.get("top_mm", 0))
    neck = None
    if "at_mm" in f:
        at, size, turn, kind = [num(res, c) for c in f["at_mm"]], [num(res, c) for c in f["size_mm"]], num(res, f.get("direction_deg", 0)), "PAD_FOOTING"
        if "pedestal" in f:
            neck = {"size": [num(res, c) for c in f["pedestal"]["size_mm"]], "height": num(res, f["pedestal"]["height_mm"])}
    else:
        a, b = ([num(res, c) for c in f[k]] for k in ("start_mm", "end_mm"))
        at, size = [(p + q) / 2 for p, q in zip(a, b)], [math.dist(a, b), num(res, f["width_mm"])]
        turn, kind = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), FOOTINGS[f.get("kind", "strip")]
    if min(*size, depth, *([*neck["size"], neck["height"]] if neck else [])) <= 0:
        raise ValueError(f"footing '{f['name']}': its sizes have to be more than 0")
    if neck and (neck["size"][0] > size[0] or neck["size"][1] > size[1]):
        raise ValueError(f"footing '{f['name']}': its pedestal is wider than the pad")
    m = matrix_mm([*at, world_si(ifc, container)[2, 3] * 1000 + top], turn)
    el = api.root.create_entity(ifc, ifc_class="IfcFooting", name=f["name"], predefined_type=kind)
    contain(ifc, container, el)
    _concrete(ifc, body, [el], m, size, depth, neck, f.get("material"))
    footings.BUILT.add(el.GlobalId)
    return el


def _concrete(ifc, body, els, m, size, depth, neck, material):
    """The shape and the place of a footing: a block with its middle under the origin, and a pedestal between that and the block."""
    ring = lambda s: [(-s[0] / 2, -s[1] / 2), (s[0] / 2, -s[1] / 2), (s[0] / 2, s[1] / 2), (-s[0] / 2, s[1] / 2)]  # noqa: E731
    high = neck["height"] if neck else 0.0
    solids = [extruded(ifc, ring(size), depth, origin=(0, 0, -high - depth))]
    if neck:
        solids.append(extruded(ifc, ring(neck["size"]), high, origin=(0, 0, -high)))
    for el in els:
        api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
        api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(body, body.ContextIdentifier, "SweptSolid", solids))
    if material:
        api.material.assign_material(ifc, products=els, type="IfcMaterial", material=material_named(ifc, material))


def hall_foundations(ifc, res, body, f):
    """Pads under every column of a steel hall of the same job, and under the gable posts of its cladding, with ground beams between them (footings.layout)."""
    hall, skin = res.element(f["hall"]), res.element(f["cladding"]) if "cladding" in f else None
    if hall.GlobalId not in HALLS or (skin and skin.GlobalId not in SKINS):
        raise ValueError(f"hall foundations '{f['name']}': hall and cladding have to be the aliases of a steel_hall and a hall_cladding made earlier in this job")
    h, m = HALLS[hall.GlobalId]
    size = lambda s: {"size": [num(res, c) for c in s["size_mm"]], **{k: num(res, s[k + "_mm"]) for k in ("depth", "height") if k + "_mm" in s}}  # noqa: E731
    more = {k: size(f[k]) for k in ("post_pad", "pedestal") if k in f}
    if "ground_beam" in f:
        more["beam"] = {k: num(res, f["ground_beam"].get(k + "_mm", 0)) for k in ("width", "depth", "top")}
    try:
        parts = footings.layout(h, size(f["pad"]), num(res, f.get("top_mm", 0)), skin=SKIN_LAYOUTS[skin.GlobalId] if skin else None, **more)
    except ValueError as exc:
        raise ValueError(f"hall foundations '{f['name']}': {exc}") from None
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=f["name"], predefined_type="NOTDEFINED")
    whole.ObjectType = "Hall foundations"
    contain(ifc, ue.get_container(hall), whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=m)
    count = {}
    for p in parts:
        if p["kind"] == "pad":
            name, kind, at, turn, wide = f"pad {p['of']}", "PAD_FOOTING", p["at"], 0, p["size"]
        else:
            n = count[p["wall"]] = count.get(p["wall"], 0) + 1
            name, kind, turn = f"ground beam {WALL_NAMES[p['wall']]} {n}", "FOOTING_BEAM", 0 if p["wall"] in ("first_line", "last_line") else 90
            at, wide = [(a + b) / 2 for a, b in zip(p["from"], p["to"])], [math.dist(p["from"], p["to"]), p["width"]]
        el = api.root.create_entity(ifc, ifc_class="IfcFooting", name=f"{f['name']} {name}", predefined_type=kind)
        api.aggregate.assign_object(ifc, relating_object=whole, products=[el])
        _concrete(ifc, body, [el], m @ matrix_mm([*at, p["top"]], turn), wide, p["depth"], p.get("pedestal"), f.get("material"))
        footings.BUILT.add(el.GlobalId)
    return whole


def _on_floor(ifc, res, f, what):
    """The storey and the height (mm) of what a pit is cut into or a bund stands on: the top of its floor slab, or top_mm above its container."""
    if "floor" not in f:
        container = res.element(f["container"])
        return container, world_si(ifc, container)[2, 3] * 1000 + num(res, f.get("top_mm", 0)), 0.0
    floor = res.element(f["floor"])
    lo, hi = world_extent(floor)
    container = ue.get_container(floor)
    if container is None:
        raise ValueError(f"{what} '{f['name']}': its floor isn't in any storey")
    return container, float(hi[2]), float(hi[2] - lo[2])


def _walls_and_base(ifc, body, f, container, m, parts, kind):
    """An assembly of walls, and a base when there is one, placed round the middle of a pit or bund. parts: [(name, class, type, part as in pits.py)]."""
    whole = api.root.create_entity(ifc, ifc_class="IfcElementAssembly", name=f["name"], predefined_type="NOTDEFINED")
    whole.ObjectType = kind
    contain(ifc, container, whole)
    api.geometry.edit_object_placement(ifc, product=whole, is_si=True, matrix=m)
    els = []
    for name, cls, sort, p in parts:
        el = api.root.create_entity(ifc, ifc_class=cls, name=f"{f['name']} {name}", predefined_type=sort if ifc.schema != "IFC2X3" or cls != "IfcWall" else None)
        api.aggregate.assign_object(ifc, relating_object=whole, products=[el])
        (x, y), (a, b) = p["at"], (s / 2 for s in p["size"])
        api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=m)
        api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(
            body, body.ContextIdentifier, "SweptSolid", [extruded(ifc, [(x - a, y - b), (x + a, y - b), (x + a, y + b), (x - a, y + b)], p["high"], origin=(0, 0, p["top"] - p["high"]))]))
        els.append(el)
    if "material" in f:
        api.material.assign_material(ifc, products=els, type="IfcMaterial", material=material_named(ifc, f["material"]))
    return whole


def pit(ifc, res, body, f):
    """A pit (at_mm, size_mm, direction_deg) or a trench (start_mm, end_mm, width_mm) of clear size and depth, with walls and a base of its own. With `floor`
    it cuts its hole in that slab and its walls end level with it."""
    container, z, thick = _on_floor(ifc, res, f, "pit")
    depth, sizes = num(res, f["depth_mm"]), {k: num(res, f.get(k + "_mm", 200)) for k in ("wall", "base")}
    try:
        if "at_mm" in f:
            p = pits.pit([num(res, c) for c in f["size_mm"]], depth, **sizes)
            at, turn = [num(res, c) for c in f["at_mm"]], num(res, f.get("direction_deg", 0))
        else:
            p = pits.trench(*([num(res, c) for c in f[k]] for k in ("start_mm", "end_mm")), num(res, f["width_mm"]), depth, **sizes)
            at, turn = p["at"], p["direction"]
        if thick and depth <= thick:
            raise ValueError(f"at {depth:g} mm it is no deeper than the floor slab is thick ({thick:g} mm)")
    except ValueError as exc:
        raise ValueError(f"pit '{f['name']}': {exc}") from None
    m = matrix_mm([*at, z], turn)
    if "floor" in f:
        a, b = p["hole"][0] / 2, p["hole"][1] / 2
        slab_opening(ifc, res, body, {"name": f"{f['name']} hole", "host": f["floor"], "outline_mm": [[float(v) for v in (m[:2, :2] @ c + at)] for c in np.array([(-a, -b), (a, -b), (a, b), (-a, b)])]})
    return _walls_and_base(ifc, body, f, container, m, [*((f"wall {i}", "IfcWall", "RETAININGWALL", w) for i, w in enumerate(p["walls"], 1)), ("base", "IfcSlab", "BASESLAB", p["base"])],
                           "Pit" if "at_mm" in f else "Trench")


def bund(ifc, res, body, f):
    """Low walls round a clear inside, standing on a floor, that hold what leaks out of the tanks in them."""
    container, z, _ = _on_floor(ifc, res, f, "bund")
    try:
        b = pits.bund([num(res, c) for c in f["size_mm"]], num(res, f["height_mm"]), num(res, f.get("wall_mm", 200)))
    except ValueError as exc:
        raise ValueError(f"bund '{f['name']}': {exc}") from None
    m = matrix_mm([*(num(res, c) for c in f["at_mm"]), z], num(res, f.get("direction_deg", 0)))
    whole = _walls_and_base(ifc, body, f, container, m, [(f"wall {i}", "IfcWall", "SOLIDWALL", w) for i, w in enumerate(b["walls"], 1)], "Bund")
    if "holds_m3" in f:
        whole.Description = f"Holds at least {num(res, f['holds_m3']):g} m3"  # pitplan.py puts it on the plan
    return whole


def top_area(el, holes=True):
    """The area in m2 of everything on an element that faces up as its largest face does; holes: without them."""
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    s.set("disable-opening-subtractions", not holes)
    g = ifcopenshell.geom.create_shape(s, el).geometry
    v, t = np.array(g.verts).reshape(-1, 3), np.array(g.faces).reshape(-1, 3)
    c = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]) / 2
    size = np.linalg.norm(c, axis=1)
    up = c[np.argmax(size)] * np.sign(c[np.argmax(size), 2])
    return float(size[c @ up > 0.9999 * size * np.linalg.norm(up)].sum())  # not the low edge of a hole cut square through a slope


def sloped_quantities(ifc, slab):
    """A roof slab's own sizes in SI, along its slope: the quantity rules measure any slab by its footprint, which makes
    a pitched roof too small. Read from the solid this file builds (one outline extruded straight up)."""
    k = uu.calculate_unit_scale(ifc)
    solid = next(r for r in slab.Representation.Representations if r.RepresentationIdentifier == "Body").Items[0]
    pts = np.array([p.Coordinates for p in solid.SweptArea.OuterCurve.Points], float)[:-1] * k
    after = np.roll(pts, -1, axis=0)
    up = np.array(solid.ExtrudedDirection.DirectionRatios, float)
    return {"area": abs(float(np.sum(pts[:, 0] * after[:, 1] - after[:, 0] * pts[:, 1]))) / 2,
            "perimeter": float(np.linalg.norm(after - pts, axis=1).sum()),
            "length": float(np.ptp(pts[:, 0])), "width": float(np.ptp(pts[:, 1])),
            "thickness": float(solid.Depth * k * up[2] / np.linalg.norm(up))}


def overhead_crane(ifc, res, body, f):
    import cranework  # it needs this module first
    return cranework.crane(ifc, res, body, f)


def conveyor(ifc, res, body, f):
    import conveyorwork  # it needs this module first
    return conveyorwork.conveyor(ifc, res, body, f)


def equipment(ifc, res, body, f):
    import machinework  # it needs this module first
    return machinework.equipment(ifc, res, body, f)
