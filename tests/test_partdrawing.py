"""The drawing of a part, read back and measured against its STEP file (sidecar/drawingcheck.py), and the same with faults planted on the sheet."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "sidecar"), str(ROOT)]

import drawingcheck  # noqa: E402
import make_part  # noqa: E402
import partsheet  # noqa: E402
from blender_mcp import partjob  # noqa: E402
from build123d import import_step  # noqa: E402

SHAFT = [
    {"op": "revolve", "name": "Body", "on": "xz", "axis": "x",
     "shapes": [{"polygon_mm": [[0, 0], [0, 15], [40, 15], [40, 20], [110, 20], [110, 17.5], [160, 17.5], [160, 12.5], [200, 12.5], [200, 0]]}]},
    {"op": "extrude", "name": "Keyway", "mode": "cut", "on": "xy", "from_mm": 12.5, "to_mm": 30, "shapes": [{"slot_mm": [36, 8], "at_mm": [75, 0]}]},
    {"op": "hole", "name": "Centre", "on": "yz", "from_mm": 200, "into": "-", "at_mm": [[0, 0]], "thread": "M8", "thread_mm": 16, "depth_mm": 20},
    {"op": "chamfer", "name": "Ends", "size_mm": 1, "edges": {"circle_mm": 30, "at": {"x": 0}}, "count": 1}]
BRACKET = [
    {"op": "extrude", "name": "Foot", "on": "xy", "from_mm": 0, "to_mm": 12, "shapes": [{"rect_mm": [120, 70], "at_mm": [60, 0]}]},
    {"op": "extrude", "name": "Back", "on": "xy", "from_mm": 12, "to_mm": 80, "shapes": [{"rect_mm": [14, 70], "at_mm": [7, 0]}]},
    {"op": "hole", "name": "Foot bolts", "on": "xy", "from_mm": 12, "into": "-", "at_mm": [[45, 20], [45, -20], [100, 20], [100, -20]], "for": "M10", "through": True,
     "counterbore": {"diameter_mm": 18, "depth_mm": 5}},
    {"op": "hole", "name": "Back bolts", "on": "yz", "from_mm": 14, "into": "-", "at_mm": [[20, 60], [-20, 60]], "diameter_mm": 9, "through": True, "countersink": {"diameter_mm": 17}},
    {"op": "fillet", "name": "Inner corner", "radius_mm": 6, "edges": {"along": "y", "at": {"x": 14, "z": 12}}, "count": 1}]


def part(features, drawing, folder, **more):
    raw = {"schema_version": 1, "job_id": "test-part", "description": "A part.", "document_type": "part", "units": "mm", "part": {"name": "Part", "number": "P-1"},
           "features": features, "outputs": {"model": "part.step"}, **more}
    job, problems = partjob.prepare(raw)
    assert problems == []
    job["outputs"]["drawing"] = drawing
    made = make_part.make(job, folder)
    solid = import_step(str(folder / "part.step")).solids()[0]
    svg, left, _ = partsheet.sheet(solid, job, made["edges"])
    return svg, solid, job, left


@pytest.fixture(scope="module")
def housing(tmp_path_factory):
    job = json.loads((ROOT / "jobs/examples/demo-bearing-housing-r1.json").read_text(encoding="utf-8"))
    made = part(job["features"], {"views": ["top"], "sections": [{"name": "A", "across": "y", "at_mm": 0}], "tolerances": [{"of": "Seat", "fit": "H7", "ra_um": 1.6}]},
                tmp_path_factory.mktemp("housing"), parameters=job["parameters"])
    return *made, drawingcheck.Body(made[1])


def problems(made, svg=None):
    return drawingcheck.check(svg or made[0], *made[1:3], *made[4:])["problems"]


def test_the_housing_passes_with_every_place_tied(housing):
    out = drawingcheck.check(*housing[:3])
    assert out["problems"] == [] and housing[3] == []
    assert out["sizes"] >= 9 and out["notes"] == 6


@pytest.mark.parametrize("features,drawing", [
    (SHAFT, {"views": ["front", "top", "right"], "sections": [{"name": "A", "across": "x", "at_mm": 75}]}),
    (BRACKET, {"views": ["front", "top", "right"]}),
    (BRACKET, {"views": ["top", "left"], "projection": "third", "sections": [{"name": "B", "across": "y", "at_mm": 20}]}),
])
def test_other_parts_pass(features, drawing, tmp_path):
    made = part(features, drawing, tmp_path)
    assert problems(made) == [] and made[3] == []


def test_a_counterbore_says_its_depth_only_in_its_note(tmp_path):
    svg, *_ = part(BRACKET, {"views": ["front", "top", "right"]}, tmp_path)
    assert "C'BORE Ø18, 5 DEEP" in svg and ">7<" not in svg


def test_a_note_points_at_something_that_is_drawn(housing):
    there = re.search(r'(<g class="blender-mcp-part-note"><path class="l" d="M[^"]*"/>)(<path class="a" d="M)(-?[\d.]+),(-?[\d.]+)', housing[0])
    moved = housing[0][:there.start(3)] + f"{float(there[3]) + 1.5:.3f}" + housing[0][there.end(3):]
    assert "nothing is drawn" in " | ".join(problems(housing, moved))


def swap(old, new, count=1):
    def do(svg):
        assert old in svg, old
        return svg.replace(old, new, count)
    return do


def drop(pattern):
    def do(svg):
        out, n = re.subn(pattern, "", svg, count=1, flags=re.S)
        assert n == 1, pattern
        return out
    return do


def twice(pattern):
    def do(svg):
        found = re.search(pattern, svg, flags=re.S)
        return svg[:found.end()] + found.group() + svg[found.end():]
    return do


DIM = r'<g class="blender-mcp-part-dim">(?:(?!</g>).)*?>%s</text></g>'
NOTE = r'<g class="blender-mcp-part-note">(?:(?!</g>).)*?>%s</text>(?:(?!</g>).)*?</g>'


@pytest.mark.parametrize("fault,says", [
    (swap(">22<", ">23<"), "23"), (swap(">Ø104<", ">Ø105<"), "Ø105"), (swap("4× Ø13.5 THRU", "3× Ø13.5 THRU"), "Ø13.5"), (swap("4× Ø13.5 THRU", "4× Ø13 THRU"), "Ø13"),
    (swap("4× M6, 12 DEEP", "4× M6, 14 DEEP"), "14"), (swap("Ø5, 16 DEEP", "Ø5, 20 DEEP"), "20"), (swap("ON Ø92", "ON Ø90"), "Ø90"), (swap(">R4<", ">R5<"), "R5"),
    (swap(">1 × 45°<", ">2 × 45°<"), "2 × 45°"), (swap("Ø80 H7", "Ø80 H8"), "H7"), (swap(">1:2<", ">1:5<"), ""),
    (drop(DIM % "22"), "z"), (drop(DIM % "40"), "z"), (drop(DIM % "Ø104"), "Ø104"), (drop(NOTE % "Ø62 THRU"), "Ø62"), (drop(NOTE % "4× R15"), "R15"), (drop(NOTE % "R4"), "R4"),
    (twice(DIM % "22"), "twice"),
    (swap('class="blender-mcp-part-hatch"', 'class="none"'), "hatch"),
    (drop(r'(?<=class="blender-mcp-part-lines">)<path [^>]*/>'), "missing"),
    (swap('class="blender-mcp-part-lines">', 'class="blender-mcp-part-lines"><path d="M150,150 L190,145"/>'), "no edge"),
])
def test_a_fault_on_the_sheet_is_named(housing, fault, says):
    out = problems(housing, fault(housing[0]))
    assert out and says in " | ".join(out), out


RANDOM = json.loads((ROOT / "tests/data/random-drawings.json").read_text(encoding="utf-8"))  # odd parts whose sheet, or the check of it, once went wrong


@pytest.mark.parametrize("which", RANDOM)
def test_random_parts_get_a_drawing_without_faults(which, tmp_path):
    job = {"part": {"name": "Part"}, "features": RANDOM[which]["features"], "outputs": {"model": "part.step", "drawing": RANDOM[which]["drawing"]}}
    made = make_part.make(job, tmp_path)
    solid = import_step(str(tmp_path / "part.step")).solids()[0]
    svg, *_ = partsheet.sheet(solid, job, made["edges"])
    assert drawingcheck.check(svg, solid, job)["problems"] == []


def test_smooth_seams_are_not_drawn():
    """Where a flat side runs over into a round one nothing is seen, so nothing is drawn."""
    from build123d import SlotOverall, extrude

    import partviews
    seen = partviews.view(extrude(SlotOverall(60, 20), 10), "front")
    upright = {round(float(p[0][0]), 3) for p in seen.shown if abs(p[0][0] - p[-1][0]) < 1e-6 and abs(p[0][1] - p[-1][1]) > 1}
    assert upright == {-30.0, 30.0}


BENT = {"rod": [[0, 0, 0], [0, 0, 40], [50, 0, 40], [50, 30, 40]], "arm": [[0, 0, 0], [0, 0, 40], [60, 0, 40]], "hook": [[0, 0, 0], [60, 0, 0], [60, 40, 20]]}


@pytest.mark.parametrize("which", BENT)
@pytest.mark.parametrize("projection", ["first", "third"])
def test_bent_rods_seen_end_on(which, projection, tmp_path):
    """The CAD kernel takes the hidden half of a rod's end for visible where the bend covers it."""
    svg, solid, job, _ = part([{"op": "sweep", "name": "Rod", "diameter_mm": 8, "bend_mm": 10, "path_mm": BENT[which]}],
                              {"views": ["front", "left", "top"] if projection == "first" else ["back", "right", "bottom"], "projection": projection}, tmp_path)
    assert drawingcheck.check(svg, solid, job)["problems"] == []


def test_a_section_along_a_flat_face_is_refused(tmp_path):
    """Whether that face is cut or only looked at would be a guess."""
    with pytest.raises(ValueError, match="runs along a flat face"):
        part([{"op": "extrude", "name": "Low", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"rect_mm": [40, 20], "at_mm": [0, 10]}]},
              {"op": "extrude", "name": "High", "on": "xy", "from_mm": 10, "to_mm": 20, "shapes": [{"rect_mm": [40, 40]}]}],
             {"views": ["front", "top"], "sections": [{"name": "A", "across": "y", "at_mm": 0}]}, tmp_path)


def test_the_bottom_of_a_steep_valley_is_in_sight(tmp_path):
    svg, solid, job, _ = part([{"op": "extrude", "name": "Block", "on": "xz", "from_mm": 0, "to_mm": 30, "shapes": [{"polygon_mm": [[-20, 0], [20, 0], [20, 30], [6, 30], [0, 8], [-6, 30], [-20, 30]]}]}],
                              {"views": ["front", "top"]}, tmp_path)
    assert drawingcheck.check(svg, solid, job)["problems"] == []


def test_holes_of_one_drill_size_with_different_heads(tmp_path):
    """Plain, countersunk and counterbored holes for the same screw are three notes, each with its own number of holes."""
    hole = lambda name, at, **k: {"op": "hole", "name": name, "on": "xy", "from_mm": 10, "into": "-", "at_mm": at, "diameter_mm": 6.6, "through": True, **k}  # noqa: E731
    svg, solid, job, left = part([{"op": "extrude", "name": "Plate", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"rect_mm": [100, 60]}]},
                                  hole("Plain", [[-40, 20], [40, 20]]), hole("Sunk", [[-20, 0], [0, 0], [20, 0]], countersink={"diameter_mm": 13, "angle_deg": 90}),
                                  hole("Bored", [[0, -20]], counterbore={"diameter_mm": 11, "depth_mm": 4})],
                                 {"views": ["top"], "sections": [{"name": "A", "across": "y", "at_mm": 0}]}, tmp_path)
    assert left == [] and drawingcheck.check(svg, solid, job)["problems"] == []
    wrong = svg.replace("3× Ø6.6 THRU", "2× Ø6.6 THRU")
    assert wrong != svg and any("noted for 2 holes, the part has 3" in p for p in drawingcheck.check(wrong, solid, job)["problems"])


def test_a_ring_with_a_hole_outside_the_part(tmp_path):
    """Its middle is no place of the part any more, so no size may run to it."""
    svg, solid, job, left = part([{"op": "extrude", "name": "Plate", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"polygon_mm": [[-30, -25], [35, -20], [30, 10], [-20, 25]]}]},
                                  {"op": "hole", "name": "Ring", "on": "xy", "from_mm": 10, "into": "-", "ring": {"count": 4, "diameter_mm": 50, "start_deg": 60}, "diameter_mm": 5, "through": True}],
                                 {"views": ["top", "front"]}, tmp_path)
    assert "Ring" in left and drawingcheck.check(svg, solid, job)["problems"] == []
