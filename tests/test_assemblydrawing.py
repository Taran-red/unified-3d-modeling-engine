"""The drawing of an assembly (sidecar/asmsheet.py) held against its STEP file (sidecar/asmdrawingcheck.py)."""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sidecar"))

import asmdrawingcheck  # noqa: E402
import check_assembly  # noqa: E402
import make_assembly  # noqa: E402

from blender_mcp import schema  # noqa: E402

UNIT = json.loads((ROOT / "jobs/examples/demo-bearing-unit-r1.json").read_text(encoding="utf-8"))
for gone in ("Cover", "Cover screw", "M12 washer", "M12 nut"):  # a smaller one, for speed: test_assembly_job.py draws and checks the whole unit
    del UNIT["parts"][gone]
UNIT["steps"] = [s for s in UNIT["steps"] if s["name"] not in ("Cover", "Cover screw")]
del UNIT["validation"]
for more in ("washer", "nut"):
    del UNIT["steps"][-1][more]
for part, hole in (("Base plate", "Floor bolts"), ("Housing", "Cover screws")):
    UNIT["parts"][part]["features"] = [f for f in UNIT["parts"][part]["features"] if f["name"] != hole]


def drawn(job, folder):
    out, problems = schema.prepare(copy.deepcopy(job))
    assert problems == []
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "job.json").write_text(json.dumps(out), encoding="utf-8")
    make_assembly.main(folder)
    native = json.loads((folder / "native.json").read_text(encoding="utf-8"))
    assert native.get("error") is None, native["error"]
    _, items = check_assembly.read(folder / out["outputs"]["model"])
    return (folder / "drawing-assembly.svg").read_text(encoding="utf-8"), out, items, native


KEPT = {}


def problems(sheet, svg=None, native=None):
    text, job, items, said = sheet
    return asmdrawingcheck.check(svg or text, items, job, native or said, KEPT.setdefault(id(items), {}))["problems"]


@pytest.fixture(scope="module")
def unit(tmp_path_factory):
    return drawn(UNIT, tmp_path_factory.mktemp("sheet"))


def test_the_sheet_agrees_with_the_file(unit):
    found = asmdrawingcheck.check(unit[0], unit[2], unit[1], unit[3], KEPT.setdefault(id(unit[2]), {}))
    assert found["problems"] == [] and found["balloons"] == 5 and found["rows"] == 5
    assert found["views"] == ["A", "top"]


def test_bolts_and_the_shaft_are_not_cut(unit):
    cut = set(re.findall(r'class="blender-mcp-part-hatch" data-part="([^"]+)"', unit[0]))
    assert cut == {"Base plate", "Housing", "Bearing"}


def swap(old, new):
    def do(svg):
        assert old in svg, old
        return svg.replace(old, new, 1)
    return do


def patch(pattern, put):
    def do(svg):
        out, n = re.subn(pattern, put, svg, count=1, flags=re.S)
        assert n == 1, pattern
        return out
    return do


BALLOON = r'<g class="blender-mcp-part-balloon" data-pos="%s">.*?</g>'
FAULTS = {
    "a wrong count in the list": (patch(r'(data-pos="5"[^>]*><text[^>]*>5</text><text data-col="qty"[^>]*>)4<', r"\g<1>6<"), "Housing bolt: qty"),
    "a row gone": (patch(r'<g class="blender-mcp-parts-row" data-pos="4">.*?</g>', ""), "4"),
    "a wrong number": (swap("ISO 4014 - M12 x 55", "ISO 4014 - M12 x 50"), "ISO 4014"),
    "a wrong mass": (patch(r'(parts-row" data-pos="2".*?data-col="mass"[^>]*>)[\d.]+', r"\g<1>9.9"), "Housing"),
    "a balloon gone": (patch(BALLOON % 3, ""), "3"),
    "two balloons with their numbers swapped": (lambda svg: re.sub(r'(blender-mcp-part-balloon" data-pos=")([14])(">)(.*?>)([14])(</text>)', lambda m: m[1] + "41"["14".index(m[2])] + m[3] + m[4] + "41"["14".index(m[5])] + m[6], svg, flags=re.S), "points at"),
    "a size that is wrong": (swap(">220<", ">230<"), "230"),
    "a size gone": (patch(r'<g class="blender-mcp-part-dim">(?:(?!</g>).)*?>160</text></g>', ""), "160"),
    "no hatching on the housing": (patch(r'<g class="blender-mcp-part-hatch" data-part="Housing">.*?</g>', ""), "hatch"),
    "a line gone": (patch(r'(?<=class="blender-mcp-part-lines">)<path [^>]*/>', ""), "missing"),
    "a line too many": (swap('class="blender-mcp-part-lines">', 'class="blender-mcp-part-lines"><path d="M60,60 L90,66"/>'), "no edge"),
    "another name in the title block": (swap(">Bearing unit<", ">Bearing<"), "Bearing unit"),
}


@pytest.mark.parametrize("what", FAULTS)
def test_a_fault_on_the_sheet_is_named(unit, what):
    change, word = FAULTS[what]
    found = problems(unit, change(unit[0]))
    assert any(word in p for p in found), found


def test_an_exploded_view_that_isn_t_apart_is_named(unit):
    native = copy.deepcopy(unit[3])
    native["exploded"]["Bearing"] = native["exploded"]["Housing"]
    assert any("Bearing isn't drawn apart from Housing" in p for p in problems(unit, native=native))


def test_a_part_nobody_can_see_needs_another_view(tmp_path):
    job = copy.deepcopy(UNIT)
    job["outputs"]["drawing"] = {"views": ["front"], "exploded": False}
    out, _ = schema.prepare(job)
    (tmp_path / "job.json").write_text(json.dumps(out), encoding="utf-8")
    assert make_assembly.main(tmp_path) == 1
    error = json.loads((tmp_path / "native.json").read_text(encoding="utf-8"))["error"]
    assert "Bearing" in error and "section" in error


def test_without_the_exploded_view_the_section_carries_the_numbers(tmp_path):
    job = copy.deepcopy(UNIT)
    job["outputs"]["drawing"] = {"views": ["top"], "sections": [{"name": "A", "across": "y", "at_mm": 0, "whole": ["Shaft"]}, {"name": "B", "across": "y", "at_mm": 50}], "exploded": False}
    sheet = drawn(job, tmp_path)
    assert problems(sheet) == []


def test_an_item_between_two_others_is_lifted_out():
    import asmsheet
    from build123d import Box, Pos
    things = [asmsheet.Thing(n, n, Pos(*at) * Box(*size)) for n, at, size in (("Motor", (0, 0, 0), (200, 100, 100)), ("Gearbox", (300, 0, 0), (200, 100, 100)), ("Hub", (120, 0, 0), (40, 40, 40)), ("Ring", (150, 0, 0), (20, 40, 40)))]
    moved = asmsheet.apart(things, {"Motor": None, "Gearbox": None, "Hub": ("Motor", (1, 0, 0)), "Ring": ("Hub", (1, 0, 0))})
    assert moved["Motor"] == moved["Gearbox"] == [0, 0, 0]
    assert moved["Hub"][:2] == [0, 0] and 70 < moved["Hub"][2] < 150  # up, not through the gearbox
    assert moved["Ring"][2] == moved["Hub"][2] and moved["Ring"][0] > 0


def test_a_screw_beside_a_high_case_comes_straight_up():
    import asmsheet
    from build123d import Box, Pos
    case = Pos(0, 0, 5) * Box(200, 200, 10) + Pos(0, 0, 100) * Box(100, 100, 200)  # a wide foot, a high case on it
    things = [asmsheet.Thing("Case", "Case", case), asmsheet.Thing("Screw", "Screw", Pos(80, 80, 15) * Box(10, 10, 10))]
    moved = asmsheet.apart(things, {"Case": None, "Screw": ("Case", (0, 0, 1))})
    assert moved["Screw"][:2] == [0, 0] and 0 < moved["Screw"][2] < 40  # the case doesn't stand above it


def test_a_shaft_in_a_hole_is_drawn_out_of_it():
    import asmsheet
    from build123d import Cylinder, Pos
    ring = Cylinder(50, 40) - Cylinder(30, 40)
    moved = asmsheet.apart([asmsheet.Thing("Ring", "Ring", ring), asmsheet.Thing("Shaft", "Shaft", Pos(0, 0, 40) * Cylinder(20, 120))], {"Ring": None, "Shaft": ("Ring", (0, 0, -1))})
    assert moved["Shaft"][:2] == [0, 0] and moved["Shaft"][2] < -120  # though nothing touches it


def test_nuts_under_a_plate_are_pulled_into_sight():
    import asmsheet
    from build123d import Box, Pos
    things = [asmsheet.Thing("Plate", "Plate", Box(200, 200, 20)), asmsheet.Thing("Nut", "Nut", Pos(-40, 40, -15) * Box(16, 16, 10))]
    moved = asmsheet.in_sight(things, {"Plate": None, "Nut": ("Plate", (0, 0, -1))}, True)
    look = asmsheet.partviews.aslant(True)
    gone = [asmsheet.Thing(t.name, t.of, Pos(*moved[t.name]) * t.shape) for t in things]
    assert "Nut" in asmsheet.tips(gone, look, 0.4) and moved["Nut"][:2] == [0, 0]


def test_a_screw_in_its_thread_is_drawn_over_the_hole():
    import asmsheet
    from build123d import Box, Cylinder
    plate, screw = asmsheet.Thing("Plate", "Plate", Box(60, 60, 20) - Cylinder(3.4, 20)), asmsheet.Thing("Screw", "Screw", Cylinder(4, 30), (0, 0, 1), (0, 0, 0))
    seen = asmsheet.section([plate, screw], {"name": "A", "across": "z", "at_mm": 1})
    import numpy as np
    assert not [p for p in seen.shown if np.allclose(np.linalg.norm(p, axis=1), 3.4, atol=0.05)]  # the hole is full of screw
    assert [p for p in seen.shown if np.allclose(np.linalg.norm(p, axis=1), 4, atol=0.05)]
    assert abs(sum(a.area for _, a in seen.areas) - 3600) < 5


def test_the_check_follows_round_edges_closely_enough_to_see_beside_them():
    """Between two of its points an edge is taken as straight. On a wide round foot that line ran inside the metal, and the foot seen through a washer's hole counted as hidden."""
    import drawingcheck as dc
    import numpy as np
    from build123d import Box, Cylinder, Pos
    body = dc.Body(Box(160, 160, 20) + Pos(0, 0, 30) * Cylinder(57.5, 40))
    for points, _ in body.edges():
        middles = (points[:-1] + points[1:]) / 2
        r = np.linalg.norm(points[:, :2], axis=1)
        if np.ptp(r) < 1e-6:  # a circle about z
            assert (r[0] - np.linalg.norm(middles[:, :2], axis=1)).max() < body.eps / 2
