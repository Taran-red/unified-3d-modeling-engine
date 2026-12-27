"""What a drawing's views cut, from IfcOpenShell's SVG serializer, and where the views are.

It is asked for cuts only. What can be seen beyond them comes from seen.py: the serializer's own hidden lines take hours in a detailed
building, may crash, and show the edge of every flat strip of a round face. Its automatic elevations and sections always have them, so
sections are cut along two marks put in a copy of the model, and elevations, which cut nothing, are made here."""
import json
import multiprocessing
import re
from xml.dom import minidom

import numpy as np

from common import planned, solids_only

MARK = "BLENDER-MCP-SECTION"
SIDES = {"Elevation East": ((0, 1, 0), (1, 0, 0)), "Elevation North": ((1, 0, 0), (0, -1, 0)),  # right on the paper, towards the viewer; the
         "Elevation South": ((-1, 0, 0), (0, 1, 0)), "Elevation West": ((0, -1, 0), (-1, 0, 0))}  # serializer's names, which view_info() puts right
CUT = 1.2  # m above a floor, where the serializer cuts plans
CLEAR = 100  # mm from an elevation's plane to the building
SETTINGS = {"svg-write-poly": True, "svg-xmlns": True, "svg-project": False, "section-height-from-storeys": True, "print-space-names": True,
            "print-space-areas": True, "door-arcs": True, "svg-no-css": False, "draw-storey-heights": "none", "profile-threshold": -1}
STEPS, JUST = (0, 37, -37, 74, -74, -140, 140), 2.6  # mm: where a section may move to, and how near a face is in its way (half a saw cut)
SIZE = 4000  # mm of paper, far more than any view needs


class Engine:
    """Reads a model's shapes once; svg() then draws it at any scale."""

    def __init__(self, ifc, views, parts, walls):
        """views: which of plans, elevations, sections; parts: the meshes (world mm) of everything, walls: of the walls."""
        self.views = set(views)
        points = [v for v in (np.asarray(p[0], float).reshape(-1, 3) for p in parts) if len(v)]
        if not points:
            points = [np.zeros((1, 3))]
        self.low, self.high = np.min([v.min(0) for v in points], axis=0), np.max([v.max(0) for v in points], axis=0)
        self.file, self.shapes = ifc, None
        if "sections" in self.views:
            self.file = marked(ifc, off_faces(middle(self.low, self.high, walls), parts), self.low - 1000, self.high + 1000)

    def read(self):
        import ifcopenshell.geom
        import ifcopenshell.ifcopenshell_wrapper as wrapper

        def settings(kind):
            s = solids_only(ifcopenshell.geom.settings(ELEMENT_HIERARCHY=True), self.file)
            s.set("dimensionality", kind)
            s.set("iterator-output", wrapper.NATIVE)
            s.set("apply-default-materials", True)
            return s
        marks = [a for a in self.file.by_type("IfcAnnotation") if a.ObjectType == MARK]
        self.iterators = [ifcopenshell.geom.iterator(settings(wrapper.SURFACES_AND_SOLIDS), self.file, multiprocessing.cpu_count(), exclude=["IfcAnnotation", "IfcFeatureElement", *planned(self.file)])]  # a hole given to it is drawn as a black block
        if marks:
            self.iterators.append(ifcopenshell.geom.iterator(settings(wrapper.CURVES_SURFACES_AND_SOLIDS), self.file, 1, include=marks))
        self.shapes = sorted((shape for it in self.iterators for shape in it), key=lambda shape: shape.id)  # several threads finish in any order

    def svg(self, scale):
        """The views as a parsed SVG: a group for each, with its ifc:name, ifc:plane (m) and ifc:matrix3 (model to paper)."""
        if self.views & {"plans", "sections"}:
            root = self.cuts(scale)
        else:
            root = minidom.parseString('<svg xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns"/>').documentElement
        if "elevations" in self.views:
            for name in SIDES:
                root.appendChild(self.elevation(root.ownerDocument, name, scale))
        return root

    def cuts(self, scale):
        import ifcopenshell.geom
        if self.shapes is None:
            self.read()
        settings = ifcopenshell.geom.settings(ELEMENT_HIERARCHY=True)
        for key, value in {**SETTINGS, "bounds": f"{SIZE}.0x{SIZE}.0", "scale": str(1.0 / scale), "section-ref": MARK}.items():
            settings.set(key, value)
        out = ifcopenshell.geom.serializers.buffer()
        writer = ifcopenshell.geom.serializers.svg(out, settings)
        writer.setFile(self.file)
        for shape in self.shapes:
            writer.write(shape)
        writer.finalize()
        svg = out.get_value().encode("ascii", "xmlcharrefreplace")
        svg = re.sub(rb'class="cut (?=Ifc)', b'class="', svg)  # it puts "cut" before the class of whatever has an ObjectType, as all of Revit's elements do
        root = minidom.parseString(re.sub(rb"&amp;#(\d+);", rb"&#\1;", svg)).documentElement
        if "plans" in self.views:
            self.uncut(root, scale)
        return root

    def uncut(self, root, scale):
        """Plans of the storeys where nothing is cut, such as a flat roof: the serializer leaves them out, or cuts them at height 0."""
        import ifcopenshell.util.element as ue
        import ifcopenshell.util.placement as up
        import ifcopenshell.util.unit as uu
        unit, plans = uu.calculate_unit_scale(self.file), {g.getAttribute("ifc:guid"): g for g in root.childNodes if g.nodeType == 1 and g.getAttribute("class") == "IfcBuildingStorey"}
        page = next((g.getAttribute("ifc:matrix3") for g in plans.values()), None)
        if page is None:
            centre = (self.low + self.high) / 2
            page = json.dumps([[1000 / scale, 0.0, SIZE / 2 - float(centre[0]) / scale], [0.0, 1000 / scale, SIZE / 2 + float(centre[1]) / scale], [0.0, 0.0, 1.0]])
        for storey in self.file.by_type("IfcBuildingStorey"):
            level = float(up.get_local_placement(storey.ObjectPlacement)[2][3]) * unit
            old = plans.get(storey.GlobalId)
            if old is not None and json.loads(old.getAttribute("ifc:plane"))[2][3] > level + 0.001:
                continue
            if not any(e.is_a("IfcElement") and e.Representation for e in ue.get_decomposition(storey)):
                continue
            g, plane = root.ownerDocument.createElement("g"), np.eye(4)
            plane[2, 3] = level + CUT
            for key, value in (("class", "IfcBuildingStorey"), ("ifc:name", storey.Name or ""), ("ifc:guid", storey.GlobalId), ("ifc:plane", json.dumps(plane.tolist())), ("ifc:matrix3", page)):
                g.setAttribute(key, value)
            root.replaceChild(g, old) if old is not None else root.appendChild(g)

    def elevation(self, doc, name, scale):
        right, towards = (np.array(v, float) for v in SIDES[name])
        at = np.where(towards > 0, self.high + CLEAR, np.where(towards < 0, self.low - CLEAR, 0.0))
        plane = np.eye(4)
        plane[:3, 0], plane[:3, 1], plane[:3, 2], plane[:3, 3] = right, (0, 0, 1), towards, at / 1000
        centre = (self.low + self.high) / 2
        page = [[1000 / scale, 0.0, SIZE / 2 - float(centre @ right) / scale], [0.0, 1000 / scale, SIZE / 2 + float(centre[2]) / scale], [0.0, 0.0, 1.0]]
        g = doc.createElement("g")
        for key, value in (("ifc:name", name), ("class", "section"), ("ifc:plane", json.dumps(plane.tolist())), ("ifc:matrix3", json.dumps(page))):
            g.setAttribute(key, value)
        return g


def middle(low, high, walls):
    """Where the two sections cut (x, y): the middle of all there is, unless something long outside, like a ramp, pulls that out of the
    building or to its edge; then the middle of the walls."""
    walls = [v for v in (np.asarray(w[0], float).reshape(-1, 3) for w in walls) if len(v)]
    at = ((low + high) / 2)[:2]
    if walls:
        lo, hi = np.min([v.min(0) for v in walls], axis=0)[:2], np.max([v.max(0) for v in walls], axis=0)[:2]
        inset = np.minimum(500, (hi - lo) / 4)
        if not ((at > lo + inset) & (at < hi - inset)).all():
            at = (lo + hi) / 2
    return at


def off_faces(at, parts):
    """The same cuts, a little aside where one would run along an upright face: in a saw cut the floor would look thinner than it is, and a wall
    whose face lies in the cut would be solid black or not there."""
    out = list(at)
    for k in (0, 1):
        there = []
        for p in parts:
            v, f = np.asarray(p[0], float).reshape(-1, 3), np.asarray(p[1], int).reshape(-1, 3)
            if len(f):
                x = v[f][:, :, k]
                there.append(x[(np.ptp(x, axis=1) < 0.5) & (np.abs(x[:, 0] - at[k]) < STEPS[-1] + JUST)][:, 0])
        there = np.concatenate(there) if there else np.zeros(0)
        out[k] = next((c for c in (at[k] + s for s in STEPS) if not (np.abs(there - c) < JUST).any()), at[k])
    return out


def marked(ifc, at, low, high):
    """A copy of the model with a line along each section, named as the serializer names its own."""
    import ifcopenshell
    import ifcopenshell.guid
    import ifcopenshell.util.unit as uu
    copy = ifcopenshell.file.from_string(ifc.to_string())
    k = 0.001 / uu.calculate_unit_scale(copy)
    point = lambda x, y: copy.createIfcCartesianPoint((float(x * k), float(y * k), 0.0))  # noqa: E731
    context = next(c for c in copy.by_type("IfcGeometricRepresentationContext", include_subtypes=False) if c.ContextType == "Model")
    marks = []
    for name, a, b in (("East West", (low[0], at[1]), (high[0], at[1])), ("North South", (at[0], high[1]), (at[0], low[1]))):
        shape = copy.createIfcShapeRepresentation(context, "Body", "Curve3D", [copy.createIfcPolyline([point(*a), point(*b)])])
        place = copy.createIfcLocalPlacement(None, copy.createIfcAxis2Placement3D(point(0, 0)))
        marks.append(copy.create_entity("IfcAnnotation", GlobalId=ifcopenshell.guid.new(), Name=name, ObjectType=MARK, ObjectPlacement=place,
                                        Representation=copy.createIfcProductDefinitionShape(None, None, [shape])))
    copy.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatedElements=marks,
                       RelatingStructure=copy.by_type("IfcBuildingStorey")[0])
    return copy
