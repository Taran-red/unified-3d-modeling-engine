"""Doors that don't swing: sectional doors, roller doors and sliding doors. Their leaf fills the opening like any other door's; what matters in a
building is the room their tracks, springs or coil need above, beside and behind the opening. That room is written as the door's Clearance shape,
IFC's own way to say it. The verifier works it out again in gatecheck.py, which shares no code with this.

The sizes are starting points from makers' published guidance; a job gives the chosen maker's own (headroom_mm, side_room_mm, room_depth_mm):
sectional doors on heavy tracks 410 mm above the opening, or 230 mm above twice its height when the leaf goes straight up; 90 mm or more beside it;
as deep as the door is high, and some more. Roller doors 450 to 480 mm above and 90 to 125 mm beside it."""
KINDS = ("sectional", "roller", "sliding")
SIDE = {"sectional": 100, "roller": 125, "sliding": 100}
HEADROOM = {"sectional": 410, "roller": 500, "sliding": 300}  # above the opening; above the lift too, for a sectional door
DEPTH = {"roller": 500, "sliding": 250}
VERTICAL, SHAFT = 230, 500  # mm: above twice the height, and how deep the springs of a vertical or high lift are
TRACK = 150  # mm: how far tracks beside an opening come in


def space(kind, width, height, lift=0, slides_to=None, headroom=None, side=None, depth=None):
    """The room it needs as boxes ((x, y, z) low, high), the one above the opening last: mm, x along the wall from the opening's start, y from the face
    its tracks are on, into the room, z from the opening's underside."""
    side = SIDE[kind] if side is None else side
    if kind == "sliding":
        deep, above = depth or DEPTH[kind], headroom or HEADROOM[kind]
        leaf = width / 2 if slides_to == "both" else width
        parked = [x for x, to in ((-leaf, "start"), (width, "end")) if slides_to in (to, "both")]
        a = -leaf if slides_to in ("start", "both") else 0
        b = width + leaf if slides_to in ("end", "both") else width
        boxes = [((x - side * (x < 0), 0, 0), (x + leaf + side * (x > 0), deep, height)) for x in parked]
        return [*boxes, ((a - side, 0, height), (b + side, deep, height + above))]
    straight = kind == "sectional" and lift >= height  # the leaf goes straight up
    track = [((x, 0, 0), (x + side, TRACK, height)) for x in (-side, width)]
    if kind == "roller" or straight:
        deep = depth or (SHAFT if straight else DEPTH[kind])
        above = headroom or (height + VERTICAL if straight else HEADROOM[kind])
        return [*track, ((-side, 0, height), (width + side, deep, height + above))]
    deep, above = depth or height - lift + SHAFT, headroom or lift + HEADROOM[kind]
    shaft = [((-side, 0, height), (width + side, min(SHAFT, deep), height + lift))] if lift else []
    return [*track, *shaft, ((-side, 0, height + lift), (width + side, deep, height + above))]


OPERATIONS = {"sectional": "USERDEFINED", "roller": "ROLLINGUP"}
SECTIONAL = "Sectional door"  # the door type's name: IFC has no operation for it


def operation(kind, slides_to=None, turned=False):
    """IFC's word for how it opens. LEFT and RIGHT are seen along the door's own +Y, which points to the side its tracks are on."""
    if kind != "sliding":
        return OPERATIONS[kind]
    return "DOUBLE_DOOR_SLIDING" if slides_to == "both" else f"SLIDING_TO_{'LEFT' if (slides_to == 'start') != turned else 'RIGHT'}"


def write(ifc, res, body, el, host_m, along, sill, width, height, faces, fill, gear):
    """Makes el (an IfcDoor) such a door: a plain leaf in the middle of its wall, its type, and the room it needs as its Clearance shape.
    faces: the wall's, in its own y; gear: {"side": the side of the wall, left or right from its start to its end, that the tracks are on, "gap": how
    far from the wall's face they are, on the frame of rails of a hall}."""
    from elements import api, door_type, matrix_mm, model_units, num
    kind, turned, thick = fill["kind"], gear["side"] == "right", num(res, fill.get("thickness_mm", 60))
    middle, said = sum(faces) / 2, fill.get("slides_to")
    here = matrix_mm([along + width, middle + thick / 2, sill], 180.0) if turned else matrix_mm([along, middle - thick / 2, sill])
    api.geometry.edit_object_placement(ifc, product=el, is_si=True, matrix=host_m @ here)
    api.geometry.assign_representation(ifc, product=el, representation=api.geometry.add_wall_representation(
        ifc, context=body, length=width / 1000, height=height / 1000, thickness=thick / 1000))
    op = operation(kind, said, turned)
    el.OverallWidth, el.OverallHeight = model_units(ifc, width), model_units(ifc, height)
    if hasattr(el, "OperationType"):
        el.PredefinedType, el.OperationType = "DOOR", op
        if op == "USERDEFINED":
            el.UserDefinedOperationType = SECTIONAL
    api.type.assign_type(ifc, related_objects=[el], relating_type=door_type(ifc, op, SECTIONAL if kind == "sectional" else None))
    if turned and said in ("start", "end"):
        said = "end" if said == "start" else "start"
    more = {k: num(res, fill[n]) for k, n in (("lift", "lift_mm"), ("headroom", "headroom_mm"), ("side", "side_room_mm"), ("depth", "room_depth_mm")) if n in fill}
    out = (faces[1] - faces[0]) / 2 + thick / 2 + gear["gap"]
    solids = as_solids(ifc, space(kind, width, height, slides_to=said, **more), out)
    context = clearance_context(ifc, body)
    api.geometry.assign_representation(ifc, product=el, representation=ifc.createIfcShapeRepresentation(context, "Clearance", "SweptSolid", solids))


def as_solids(ifc, boxes, out):
    """out: how far from the door's own y = 0 the boxes start."""
    from elements import extruded
    return [extruded(ifc, [(x0, out + y0), (x1, out + y0), (x1, out + y1), (x0, out + y1)], z1 - z0, origin=(0, 0, z0)) for (x0, y0, z0), (x1, y1, z1) in boxes]


def read(door):
    """(kind, the solids of the room it needs) of a door made here, else None. Of its type's words: IFC has none for a sectional door."""
    import ifcopenshell.util.element as ue
    of = ue.get_type(door)
    op, name = getattr(of, "OperationType", None), getattr(of, "Name", None)
    kind = "sectional" if op == "USERDEFINED" and name == SECTIONAL else "roller" if op == "ROLLINGUP" else "sliding" if "SLIDING" in (op or "") else None
    solids = [s for r in (door.Representation.Representations if door.Representation else ()) if r.RepresentationIdentifier == "Clearance" for s in r.Items]
    return (kind, solids) if kind and solids else None


def goes_straight_up(boxes):
    """A sectional door whose springs hang right above it: nothing of it lies under the ceiling."""
    low, high = boxes[-1]
    return high[1] - low[1] <= SHAFT


def resized(kind, boxes, size, new):
    """The room of a door of another size: what its maker needs beside and above it stays, the leaf's own part grows with it. size, new: (width, height)."""
    (w, h), (wide, high) = size, new
    low, top = boxes[-1]
    above, deep = top[2] - h, top[1] - low[1]
    if kind == "sliding":
        ways = [to for to, there in (("start", any(b[1][0] < 1 for b in boxes[:-1])), ("end", any(b[0][0] > w - 1 for b in boxes[:-1]))) if there]
        leaf = w / 2 if len(ways) == 2 else w
        return space(kind, wide, high, slides_to="both" if len(ways) == 2 else ways[0], headroom=above, side=-low[0] - (leaf if "start" in ways else 0), depth=deep)
    if kind == "sectional" and goes_straight_up(boxes):
        return space(kind, wide, high, lift=high, headroom=above + high - h, side=-low[0], depth=deep)
    more = {"lift": low[2] - h, "depth": max(deep + high - h, SHAFT)} if kind == "sectional" else {"depth": deep}
    return space(kind, wide, high, headroom=above, side=-low[0], **more)


def clearance_context(ifc, body):
    from elements import api
    have = next((c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Clearance"), None)
    return have or api.context.add_context(ifc, context_type="Model", context_identifier="Clearance", target_view="MODEL_VIEW", parent=body.ParentContext)
