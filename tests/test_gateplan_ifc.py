"""What a floor plan shows of sectional, roller and sliding doors: dashed, where they open to. Real IFC models drawn with ifcopenshell.draw, read back
with the verifier's code (blender/gatecheck.py). Needs IfcOpenShell 0.9 like test_pipework_ifc.py; skipped otherwise."""
import pytest

from test_pipeplan_ifc import plans  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_pipework_ifc import Plant

import elements  # noqa: E402
import gatecheck as gc  # noqa: E402
import gateplan  # noqa: E402
import schedule  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
from common import Resolver  # noqa: E402

DOORS = {"up": ("south", 1000, {"kind": "sectional"}, [(1000, 100, 4000, 3600)]), "roll": ("south", 6000, {"kind": "roller", "opens_to": "right"}, [(5875, -600, 9125, -100)]),
         "slide": ("south", 14000, {"kind": "sliding", "slides_to": "start"}, [(11000, 100, 14000, 200)]),
         "pair": ("north", 4000, {"kind": "sliding", "slides_to": "both"}, [(16000, 14800, 17500, 14900), (11500, 14800, 13000, 14900)])}  # its wall runs back


def shed(sill=0, version="IFC4", prefix="MILLI"):
    p = Plant(version, prefix)
    res = Resolver(p.ifc, {}, p.aliases)
    for name, a, b in (("south", (0, 0), (20000, 0)), ("north", (20000, 15000), (0, 15000))):
        p.aliases[name] = elements.wall(p.ifc, res, p.body, {"name": name, "container": "$g", "start_mm": list(a), "end_mm": list(b), "height_mm": 7000, "thickness_mm": 200})
    for name, (wall, along, fill, _) in DOORS.items():
        p.aliases[name] = elements.opening(p.ifc, res, p.body, {"name": name, "host": "$" + wall, "offset_mm": along, "sill_mm": sill, "width_mm": 3000, "height_mm": 3000,
                                                                "fill": {"ifc_class": "IfcDoor", **fill}})
    return p


def corners(p, name):
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1]] for x0, y0, x1, y1 in DOORS[name][3]]


@pytest.mark.parametrize("version,prefix", [("IFC4", "MILLI"), ("IFC2X3", None), ("IFC4X3", "CENTI")])
def test_where_each_opens_to_is_dashed(tmp_path, version, prefix):
    p = shed(version=version, prefix=prefix)
    root, _, place = plans(p, tmp_path)[0]
    found = gc.symbols(root)
    assert set(found) == {p.aliases[n].GlobalId for n in DOORS}
    for name in DOORS:
        assert gc.symbol_off(found[p.aliases[name].GlobalId], corners(p, name), place) == [], name
    assert gc.symbol_off(found[p.aliases["pair"].GlobalId][:1], corners(p, "pair"), place)
    wrong = [[[x + 60, y] for x, y in c] for c in corners(p, "up")]
    assert gc.symbol_off(found[p.aliases["up"].GlobalId], wrong, place)
    assert gc.symbol_off([], corners(p, "up"), place)
    assert gateplan.NOTE in root.ownerDocument.toxml()


def test_a_door_above_the_cut_has_none(tmp_path):
    p = shed(sill=2500)
    root, _, _ = plans(p, tmp_path)[0]
    assert gc.symbols(root) == {} and gateplan.NOTE not in root.ownerDocument.toxml()


def test_the_schedule_says_what_they_are():
    p = shed()
    said = {n: schedule.words(p.aliases[n], ue.get_type(p.aliases[n])) for n in DOORS}
    assert said == {"up": "Sectional door", "roll": "Roller door", "slide": "Sliding door, to the left", "pair": "Sliding door, two leaves"}
