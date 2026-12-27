"""What a floor plan shows of doors that don't swing: a thin dashed outline of where they open to. A sectional door lies under the ceiling inside, a
roller door is rolled up above its opening, a sliding door stands beside it. Read from the model alone, so that it is right for a model opened again.
The verifier works out the same places from the job in gatecheck.py, which shares no code with this."""
import numpy as np

import gates
import pipeplan

CSS = ".blender-mcp-gate path { fill: none; stroke: #000; stroke-width: 0.13; stroke-dasharray: 1.4 0.7; }\n"
NOTE = "Dashed at doors: where they open to."
LEAF = 100  # mm that a parked leaf takes


def collect(ifc, model):
    """{door guid: [its outlines when open, four corners each, world mm]}."""
    import ifcopenshell.geom
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up
    out = {}
    for door in ifc.by_type("IfcDoor"):
        made = gates.read(door)
        if not made or not door.OverallWidth:
            continue
        (kind, solids), op = made, ue.get_type(door).OperationType
        m = np.array(up.get_local_placement(door.ObjectPlacement), float)
        m[:3, 3] *= model.unit
        above = np.array(ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), solids[-1]).verts).reshape(-1, 3) * 1000  # the room above the opening
        (x0, y0), (x1, y1), wide = above.min(0)[:2], above.max(0)[:2], door.OverallWidth * model.unit
        if kind == "sliding":
            leaf = wide / 2 if op == "DOUBLE_DOOR_SLIDING" else wide
            spans = [(x, x + leaf) for x, words in ((-leaf, ("SLIDING_TO_LEFT", "DOUBLE_DOOR_SLIDING")), (wide, ("SLIDING_TO_RIGHT", "DOUBLE_DOOR_SLIDING"))) if op in words]
            y1 = y0 + LEAF
        else:
            spans = [(x0, x1) if kind == "roller" or y1 - y0 <= gates.SHAFT else (0, wide)]
        out[door.GlobalId] = [[(m[:3, :3] @ [x, y, 0] + m[:3, 3]).tolist() for x, y in ((a, y0), (b, y0), (b, y1), (a, y1))] for a, b in spans]
    return out


def drawn(g, doors, spot):
    """The outlines of the doors this plan cuts, as a group."""
    shown = {p.getAttribute("ifc:guid") for p in g.getElementsByTagName("g") if p.getElementsByTagName("path")}
    out = pipeplan._node(g.ownerDocument, "g", cls="blender-mcp-gates")
    for guid, outlines in doors.items():
        if guid in shown:
            one = pipeplan._node(g.ownerDocument, "g", cls="blender-mcp-gate", data_door=guid)
            for corners in outlines:
                one.appendChild(pipeplan._node(g.ownerDocument, "path", d=pipeplan._line(np.array([spot(np.array(c)) for c in [*corners, corners[0]]]))))
            out.appendChild(one)
    return out
