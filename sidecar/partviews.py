"""What the views of a part show: its edges as the CAD kernel sees them from one side (in sight and hidden), the faces a section cuts, and how all of it goes on flat paper."""
import math

import numpy as np
from build123d import Box, Edge, GeomType, Pos
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepLib import BRepLib
from OCP.gp import gp_Ax2, gp_Dir, gp_Lin, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.Standard import Standard_NullObject
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

# view: (where one stands, what runs to the right, what runs up)
SIDES = {"front": ((0, -1, 0), (1, 0, 0), (0, 0, 1)), "back": ((0, 1, 0), (-1, 0, 0), (0, 0, 1)), "right": ((1, 0, 0), (0, 1, 0), (0, 0, 1)), "left": ((-1, 0, 0), (0, -1, 0), (0, 0, 1)),
         "top": ((0, 0, 1), (1, 0, 0), (0, 1, 0)), "bottom": ((0, 0, -1), (1, 0, 0), (0, -1, 0))}
AS = {"y": "front", "x": "right", "z": "top"}  # a section across this axis is seen like this view
FINE = 0.02  # mm: how far a drawn curve may be from the real one


def _points(edge):
    if edge.geom_type == GeomType.LINE:
        return np.array([tuple(edge @ 0)[:2], tuple(edge @ 1)[:2]], float)
    if edge.geom_type == GeomType.CIRCLE:
        n = max(4, math.ceil(edge.length / edge.radius / (2 * math.acos(max(1 - FINE / edge.radius, 0.0)))))
    else:
        n = 48
    return np.array([tuple(edge @ (k / n))[:2] for k in range(n + 1)], float)


def _plain(edge):
    """A line or an arc instead of the spline the kernel gives, where it is one."""
    try:
        return edge.to_analytic()
    except (IndexError, ValueError):  # a crumb of an edge, too short to tell
        return edge


def _seen(shape, stand, up, middle):
    """(lines in sight, hidden lines): sharp edges and outlines. The seams where a flat side runs over into a round one aren't drawn, as nothing is seen there."""
    place = gp_Ax2(gp_Pnt(*map(float, middle)), gp_Dir(*map(float, stand)))
    place.SetYDirection(gp_Dir(*map(float, up)))
    BRepLib.EncodeRegularity_s(shape.wrapped, 0.02)  # marks smooth edges as smooth: neither a cut nor a STEP file says so by itself
    algo = HLRBRep_Algo()
    algo.Add(shape.wrapped)
    algo.Projector(HLRAlgo_Projector(place))
    algo.Update()
    algo.Hide()
    found, out = HLRBRep_HLRToShape(algo), []
    for groups in ((found.VCompound(), found.OutLineVCompound()), (found.HCompound(), found.OutLineHCompound())):
        lines = []
        for group in groups:
            if group is None or group.IsNull():
                continue
            BRepLib.BuildCurves3d_s(group)
            walk = TopExp_Explorer(group, TopAbs_EDGE)
            while walk.More():
                try:
                    lines.append(_points(_plain(Edge(TopoDS.Edge(walk.Current())))))
                except Standard_NullObject:  # an edge without a curve: a point
                    pass
                walk.Next()
        out.append(lines)
    return _end_on(shape, np.array(stand, float), np.array(up, float), np.array(middle, float), *out)


def _end_on(shape, stand, up, middle, shown, hidden):
    """The kernel can't tell which part of a cylinder seen exactly end-on is covered (a rod with a bend in front of it), so its circle is looked at again."""
    right, tops = np.cross(up, stand), {}
    for f in shape.faces():
        if f.geom_type == GeomType.CYLINDER:
            c = BRepAdaptor_Surface(f.wrapped).Cylinder()
            at, way = c.Axis().Location(), c.Axis().Direction()
            if abs(abs(np.array([way.X(), way.Y(), way.Z()]) @ stand) - 1) < 1e-9:
                at = np.array([at.X(), at.Y(), at.Z()]) - middle
                b = f.bounding_box()
                top = max(np.array(p) @ stand for p in (tuple(b.min), tuple(b.max)))
                tops.setdefault((round(at @ right, 4), round(at @ up, 4), round(c.Radius(), 4)), []).append(top)
    if not tops:
        return shown, hidden
    size = max(shape.bounding_box().size)
    rays, eps, keep, more = IntCurvesFace_ShapeIntersector(), size * 1e-4, [], []
    rays.Load(shape.wrapped, 1e-6)

    def free(c, r, way, heights):
        for off in (eps, -eps):
            side = middle + right * (c[0] + way[0] * (r + off)) + up * (c[1] + way[1] * (r + off))
            for h in heights:
                p = side + stand * (h - side @ stand + eps / 3)
                rays.Perform(gp_Lin(gp_Pnt(*map(float, p)), gp_Dir(*map(float, stand))), 0.0, 4 * size)
                if not rays.NbPnt():
                    return True
        return False
    for line in shown:
        mine = next(((c, r, hs) for (x, y, r), hs in tops.items() for c in [np.array([x, y])] if len(line) > 2 and np.abs(np.linalg.norm(line - c, axis=1) - r).max() < 1e-3), None)
        if mine is None:
            keep.append(line)
            continue
        c, r, heights = mine
        turn = np.unwrap(np.arctan2(*(line - c).T[::-1]))
        n = int(min(2000, max(len(line), abs(turn[-1] - turn[0]) / min(math.radians(1), 0.1 / r)))) + 1
        fine = np.interp(np.linspace(0, len(turn) - 1, n), range(len(turn)), turn)
        way = np.stack([np.cos(fine), np.sin(fine)], 1)
        seen = [free(c, r, w / np.linalg.norm(w), heights) for w in (way[1:] + way[:-1]) / 2]
        if all(seen):
            keep.append(line)
            continue
        a = 0
        for b in range(1, n):
            if b == n - 1 or seen[b] != seen[a]:
                (keep if seen[a] else more).append(c + way[a:b + 1] * r)
                a = b
    return keep, hidden + more


class View:
    def __init__(self, name, title, stand, right, up, cut=None):
        self.name, self.title, self.stand, self.right, self.up, self.cut = name, title, np.array(stand, float), np.array(right, float), np.array(up, float), cut
        self.shown, self.hidden, self.faces = [], [], []

    def flat(self, p):
        p = np.asarray(p, float)
        return np.stack([p @ self.right, p @ self.up], -1)

    def axis(self, i):
        """0 when the part's axis i runs across the view, 1 when it runs up, None when one looks along it."""
        return 0 if abs(self.right[i]) > 0.5 else 1 if abs(self.up[i]) > 0.5 else None

    def way(self, i):
        return (self.right if self.axis(i) == 0 else self.up)[i]

    def box(self):
        p = np.concatenate(self.shown)
        return p.min(0), p.max(0)


def view(solid, name):
    out = View(name, name.capitalize(), *SIDES[name])
    out.shown, out.hidden = _seen(solid, out.stand, tuple(out.up), (0, 0, 0))
    return out


def section(solid, name, across, at):
    i = "xyz".index(across)
    stand, right, up = SIDES[AS[across]]
    out = View(name, f"{name} – {name}", stand, right, up, (i, at))
    box = solid.bounding_box()
    size = 4 * max(box.size) + 4 * abs(at) + 10
    middle = [0.0] * 3
    middle[i] = at - stand[i] * size / 2  # what lies between the eye and the cut is taken away
    rest = solid & (Pos(*middle) * Box(size, size, size))
    solids = rest.solids() if rest is not None else []
    if not solids or sum(s.volume for s in solids) > solid.volume - 1e-6:
        raise ValueError(f"section {name}: {across} = {at:g} doesn't cut the part")
    if any(f.geom_type == GeomType.PLANE and abs(tuple(f.center())[i] - at) < 1e-6 and abs(tuple(f.normal_at())[i]) > 1 - 1e-9 for f in solid.faces()):
        raise ValueError(f"section {name}: {across} = {at:g} runs along a flat face of the part, so it isn't clear what is cut: move the section a little")
    for s in solids:
        shown, _ = _seen(s, stand, up, (0, 0, 0))
        out.shown += shown
        for f in s.faces():
            if f.geom_type == GeomType.PLANE and abs(tuple(f.center())[i] - at) < 1e-6 and abs(abs(tuple(f.normal_at())[i]) - 1) < 1e-6:
                rings = [f.outer_wire(), *f.inner_wires()]
                out.faces.append([out.flat(np.concatenate([[tuple(e.position_at(k / 24)) for k in range(24)] if e.geom_type != GeomType.LINE else [tuple(e.position_at(0))]
                                                           for e in w.order_edges()])) for w in rings])
    return out


def aslant(first):
    """A view from above at an angle, without lines yet."""
    a, b = math.radians(45), math.asin(1 / math.sqrt(3))
    stand = np.array([math.cos(a) * math.cos(b), -math.sin(a) * math.cos(b), math.sin(b)])
    right = np.array([math.sin(a), math.cos(a), 0.0])
    return View("picture", "", stand, right, np.cross(stand, right))


def picture(solid, first):
    """The part seen from above at an angle, for whoever reads the sheet."""
    out = aslant(first)
    out.shown, _ = _seen(solid, out.stand, (0, 0, 1), (0, 0, 0))
    return out
