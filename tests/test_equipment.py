"""How equipment is drawn (blender/equipment.py): cut tanks and pumps as outlines, round faces without the lines between their flat strips."""
import sys
from pathlib import Path
from xml.dom import minidom

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import equipment  # noqa: E402

def drum(sides, r=500.0, h=1000.0, at=(0.0, 0.0)):
    turn = np.arange(sides) * 2 * np.pi / sides
    ring = np.stack([at[0] + r * np.cos(turn), at[1] + r * np.sin(turn)], 1)
    verts = np.concatenate([np.c_[ring, np.zeros(sides)], np.c_[ring, np.full(sides, h)], [[*at, 0], [*at, h]]])
    faces = []
    for i in range(sides):
        j = (i + 1) % sides
        faces += [(i, j, sides + j), (i, sides + j, sides + i), (2 * sides, j, i), (2 * sides + 1, sides + i, sides + j)]
    return verts, faces


def fold(degrees):
    s, c = np.sin(np.radians(degrees)), np.cos(np.radians(degrees))
    return [(0, 0, 0), (0, 1000, 0), (-1000, 0, 0), (-1000, 1000, 0), (1000 * c, 0, 1000 * s), (1000 * c, 1000, 1000 * s)], [(0, 1, 2), (1, 3, 2), (0, 4, 1), (1, 4, 5)]


@pytest.mark.parametrize("sides,gentle", [(16, 16), (48, 48), (6, 0), (8, 0)])
def test_the_strips_of_a_round_face(sides, gentle):
    ends, _, soft = equipment.edges(*drum(sides))
    assert soft.sum() == gentle and (np.abs(ends[soft][:, 0, 2] - ends[soft][:, 1, 2]) > 999).all(), "the uprights, never the rims"


def test_one_shallow_fold_is_a_real_corner():
    ends, _, soft = equipment.edges(*fold(20))
    assert len(ends) and not soft.any()


def test_cut_equipment_is_an_outline_over_what_lies_behind_it():
    class Part:
        def __init__(self, *kinds):
            self.kinds = kinds

        def is_a(self, kind):
            return kind in self.kinds
    parts = {"t": Part("IfcTank", "IfcDistributionElement"), "p": Part("IfcBuildingElementProxy", "IfcBuildingElement"), "w": Part("IfcWall", "IfcBuildingElement")}

    class Ifc:
        def by_guid(self, guid):
            return parts[guid]
    doc = minidom.parseString('<svg xmlns:ifc="x"><g><g class="IfcTank" ifc:guid="t"/><g class="IfcWall" ifc:guid="w"/>'
                              '<g class="IfcBuildingElementProxy" ifc:guid="p"/><g class="projection"/></g></svg>')
    group = doc.getElementsByTagName("g")[0]
    assert equipment.outline(Ifc(), group) == 2
    assert [g.getAttribute("class") for g in group.childNodes] == ["IfcWall", "projection", "IfcTank blender-mcp-equipment", "IfcBuildingElementProxy blender-mcp-equipment"]


# --- the verifier's own look at it (blender/equipmentcheck.py)

import equipmentcheck as ec  # noqa: E402


def seen(verts, back=0.0):
    """World mm to what a viewer in front sees: right, up, and towards them from the view's plane."""
    v = np.asarray(verts, float)
    return np.stack([v[:, 0], v[:, 2], -(v[:, 1]) - 5000 + back], 1)


def slab(x0, x1, y0, y1, z0, z1):
    v = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return v, f


OUTLINE = [((-500, 0), (-500, 1000)), ((500, 0), (500, 1000)), ((-500, 0), (500, 0)), ((-500, 1000), (500, 1000))]


def look(lines, extra=(), back=0.0):
    v, f = drum(48)
    parts = {"T": (seen(v, back), f), **{n: (seen(b[0], back), b[1]) for n, b in extra}}
    return ec.line_problems("T", parts, np.array(lines, float), 50)


def test_a_clean_round_tank_passes():
    assert look(OUTLINE) == []


def test_lines_between_strips_are_found():
    assert any("where its face only curves" in p for p in look([*OUTLINE, *[((x, 0), (x, 1000)) for x in range(-300, 301, 60)]]))


@pytest.mark.parametrize("lost", range(4))
def test_a_lost_outline_is_found(lost):
    assert any("has no line" in p for p in look([s for i, s in enumerate(OUTLINE) if i != lost]))


def bar(top):
    """A 600 mm long bar seen from above, its upper side the line `top` of (x, height)."""
    rim = [*top, (top[-1][0], -900.0), (top[0][0], -900.0)]
    n, v = len(rim), [(x, y, z - 100.0) for y in (0.0, 600.0) for x, z in rim]
    low, sides = n - 1, [t for i in range(n) for j in [(i + 1) % n] for t in ((i, n + j, j), (i, n + i, n + j))]
    ends = [t for i in range(n - 2) for t in ((low, i, i + 1), (n + low, n + i + 1, n + i))]
    return np.array(v), np.array(sides + ends)


def along(top, at):
    ends = [((x, 0), (x, 600)) for x in (top[0][0], top[-1][0], *at)]
    return ec.line_problems("T", {"T": bar(top)}, np.array([*ends, *(((top[0][0], y), (top[-1][0], y)) for y in (0, 600))], float), 100)


def test_a_groove_too_narrow_for_a_look_has_its_lines():
    """Two table leaves with 3 mm between them, at 1:100: looks 15 mm apart miss it, and its lines are right all the same."""
    top = [(0, 0), (501, 0), (502.5, -1.5), (504, 0), (1000, 0)]
    assert along(top, (501, 502.5, 504)) == []
    assert any("only curves" in p for p in along(top, (501, 502.5, 504, 250)))


def test_a_sheet_seen_edge_on_is_a_line():
    """A tree made of two paper sheets that cross: the one that points at the viewer has no width, and shows all the same."""
    v = [(0, 0, -500), (1000, 0, -500), (1000, 600, -500), (0, 600, -500), (507, 0, -900), (507, 600, -900), (507, 600, -100), (507, 0, -100)]
    parts = {"T": (np.array(v, float), np.array([(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7)]))}
    lines = [((x, 0), (x, 600)) for x in (0, 1000)] + [((0, y), (1000, y)) for y in (0, 600)]
    assert ec.line_problems("T", parts, np.array([*lines, ((507, 0), (507, 600))], float), 100) == []
    assert any("only curves" in p for p in ec.line_problems("T", parts, np.array([*lines, ((300, 0), (300, 600))], float), 100))
    behind = {"T": (np.array(v, float) - [(0, 0, 450 if i > 3 else 0) for i in range(8)], parts["T"][1])}
    assert any("only curves" in p for p in ec.line_problems("T", behind, np.array([*lines, ((507, 0), (507, 600))], float), 100))


def test_an_edge_rounded_over_a_few_mm_is_no_corner():
    turn = np.radians(np.arange(-40, 41, 16))
    soft = [(0, -400), *((500 + 8 * np.sin(a), 8 * np.cos(a)) for a in turn), (1000, -400)]
    assert along(soft, ()) == []
    assert any("has no line" in p for p in along([(0, -400), (500, 0), (1000, -400)], ()))  # a sharp one needs its line
    assert along([(0, -400), (500, 0), (1000, -400)], (500,)) == []


def test_what_stands_in_front_hides_the_outline():
    post = slab(300, 700, -900, -700, -100, 1100)
    lines = [((-500, 0), (-500, 1000)), ((-500, 0), (300, 0)), ((-500, 1000), (300, 1000)), ((300, -100), (300, 1100)), ((700, -100), (700, 1100))]
    assert look(lines, [("post", post)]) == []
    assert any("has no line" in p for p in look([s for i, s in enumerate(lines) if i != 3], [("post", post)]))


def test_the_material_a_view_cuts():
    v, f = drum(48)
    points = ec.material(seen(v, 5000), f, 50)
    assert len(points) > 20 and (np.abs(points[:, 0]) < 480).all() and (points[:, 1] > 20).all() and (points[:, 1] < 980).all()
    assert len(ec.material(seen(v), f, 50)) == 0, "not cut: it stands behind the plane"


def test_seams_between_cushions_are_not_a_fill():
    """Looked at exactly on two crossing 0.25 mm lines a couch is black; what is really filled is dark all around too."""
    gray = np.ones((100, 100))
    gray[49:52, :] = gray[:, 49:52] = 0.0  # 5 pixels to a mm
    gray[70:90, 70:90] = 0.0
    px = lambda p: (p[0] * 5, p[1] * 5)  # noqa: E731
    seams, fill = np.array([(10, 4), (4, 10), (10, 10), (10, 13)], float), np.array([(15, 15), (16, 16), (17, 15), (16, 14.8)], float)
    assert ec.dark_share(gray, px, seams) == 0
    assert ec.dark_share(gray, px, fill) == 1
    assert ec.dark_share(gray, px, np.concatenate([seams, fill])) == 0.5
