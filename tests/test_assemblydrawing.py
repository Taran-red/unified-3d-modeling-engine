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
    plate, screw = asmsheet.Thing("Plate", "Plate", Box(60, 60, 20) - Cylinder(3.4, 20)), asmsheet.Thing("Screw", "Screw", Cylinder(4, 30), (0, 0, 1), (0, 0, 0), True)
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


SCREWED = {"schema_version": 1, "job_id": "screwed-r1", "document_type": "assembly", "units": "mm", "description": "A plate on a tapped one", "assembly": {"name": "Screwed"},
           "parts": {"Base": {"features": [{"op": "extrude", "name": "Plate", "on": "xy", "from_mm": 0, "to_mm": 20, "shapes": [{"rect_mm": [90, 60]}]},
                                           {"op": "hole", "name": "Thread", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[-25, 0], [25, 0]], "thread": "M12", "through": True}]},
                     "Lid": {"features": [{"op": "extrude", "name": "Plate", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"rect_mm": [90, 60]}]},
                                          {"op": "hole", "name": "Holes", "on": "xy", "from_mm": 10, "into": "-", "at_mm": [[-25, 0], [25, 0]], "for": "M12", "through": True}]},
                     "Screw": {"standard": "ISO 4017", "thread": "M12", "length_mm": 30}},
           "steps": [{"op": "place", "name": "Base", "of": "Base"}, {"op": "place", "name": "Lid", "of": "Lid", "at_mm": [0, 0, 20]},
                     {"op": "bolt", "name": "Screws", "screw": "Screw", "holes": {"item": "Lid", "along": "z", "diameter_mm": 13.5, "count": 2}, "head_on": {"item": "Lid", "face": {"z": 10}}}],
           "outputs": {"model": "t.step", "drawing": {"views": ["top"], "sections": [{"name": "A", "across": "z", "at_mm": 5}], "exploded": False}}}


def test_the_check_knows_that_a_screw_fills_its_thread(tmp_path):
    sheet = drawn(SCREWED, tmp_path / "a")
    assert problems(sheet) == []


def test_a_hidden_line_that_the_kernel_shows_is_taken_out():
    import asmsheet
    import numpy as np
    from build123d import Compound, Cylinder, Pos
    shaft = asmsheet.Thing("Shaft", "Shaft", Cylinder(20, 100) + Pos(0, 0, 10) * Cylinder(26, 20))
    look = asmsheet.partviews.aslant(True)
    look.shown, _ = asmsheet.partviews._seen(Compound([shaft.shape]), look.stand, (0, 0, 1), (0, 0, 0))
    turns = np.linspace(0, 2 * np.pi, 181)
    collar = np.stack([20 * np.cos(turns), 20 * np.sin(turns), np.full(181, 20.0)], 1)  # where the shaft leaves the collar's upper side
    away = collar[(collar @ look.stand) < 20 * look.stand[2] - 3]  # its far half
    away = away[np.argsort(look.flat(away)[:, 0])]
    behind = look.flat(away)
    look.shown = [*look.shown, behind]
    asmsheet.mend(look, [shaft])
    assert not any(len(q) == len(behind) and np.allclose(q, behind) for q in look.shown)


def test_a_nut_is_cut_where_the_screw_isn_t(tmp_path):
    job = copy.deepcopy(SCREWED)
    job["parts"]["Base"]["features"][1].pop("thread")
    job["parts"]["Base"]["features"][1]["for"] = "M12"
    job["parts"]["Nut"] = {"standard": "ISO 4032", "thread": "M12"}
    job["parts"]["Screw"]["length_mm"] = 45
    job["steps"][2]["nut"] = {"part": "Nut", "item": "Base", "face": {"z": 0}}
    job["outputs"]["drawing"] |= {"views": ["front"], "sections": [{"name": "A", "across": "z", "at_mm": -4}]}
    assert problems(drawn(job, tmp_path / "a")) == []


@pytest.mark.parametrize("turn", (0, 30, 45, 75))
def test_the_foot_of_a_hub_keeps_its_line(turn):
    import asmsheet
    from build123d import Box, Compound, Pos, Rot
    hub = asmsheet.Thing("Hub", "Hub", Rot(0, 0, turn) * (Box(210, 100, 12) + Pos(0, 0, 25) * Box(40, 40, 50)))
    look = asmsheet.partviews.aslant(True)
    look.shown, _ = asmsheet.partviews._seen(Compound([hub.shape]), look.stand, (0, 0, 1), (0, 0, 0))
    before = len(look.shown)
    asmsheet.mend(look, [hub])
    assert len(look.shown) >= before
