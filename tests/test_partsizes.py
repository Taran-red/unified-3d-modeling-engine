"""Which sizes a part's drawing gives (sidecar/partsizes.py): on every axis just enough to place each face and centre, none twice."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "sidecar"), str(ROOT)]

import make_part  # noqa: E402
import partsizes  # noqa: E402
from unified_3d_modeling_engine import partjob  # noqa: E402
from build123d import import_step  # noqa: E402


def sized(tmp_path, *features, **more):
    raw = {"schema_version": 1, "job_id": "test-part", "description": "A part.", "document_type": "part", "units": "mm", "part": {"name": "P"}, "features": list(features), "outputs": {"model": "part.step"}, **more}
    job, problems = partjob.prepare(raw)
    assert problems == []
    made = make_part.make(job, tmp_path)
    return partsizes.choose(job["features"], partsizes.facts(import_step(str(tmp_path / "part.step")).solids()[0]), made["edges"])


def lines(items, axis):
    return sorted((round(i["a"], 3), round(i["b"], 3)) for i in items if i["kind"] == "linear" and i["axis"] == axis)


def said(items, kind):
    return sorted(" / ".join(i["said"]) for i in items if i["kind"] == kind)


def plate(**more):
    return {"op": "extrude", "name": "Plate", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"rect_mm": [100, 60], **more}]}


def test_a_plate_has_three_sizes(tmp_path):
    items = sized(tmp_path, plate())
    assert (lines(items, "x"), lines(items, "y"), lines(items, "z"), len(items)) == ([(-50, 50)], [(-30, 30)], [(0, 10)], 3)


def test_steps_are_measured_from_one_face_and_a_size_that_follows_is_left_out(tmp_path):
    items = sized(tmp_path, plate(), {"op": "extrude", "name": "Block", "on": "xy", "from_mm": 10, "to_mm": 25, "shapes": [{"rect_mm": [30, 60], "at_mm": [-35, 0]}]})
    assert lines(items, "z") == [(0, 10), (0, 25)]
    assert lines(items, "x") == [(-50, -20), (-50, 50)]  # the block's own 30 mm: its left side is the plate's
    assert lines(items, "y") == [(-30, 30)]


def test_holes_in_a_grid_are_noted_once_and_their_spacing_is_given(tmp_path):
    items = sized(tmp_path, plate(), {"op": "hole", "name": "Bolts", "on": "xy", "from_mm": 10, "into": "-", "grid": {"count": [2, 2], "step_mm": [80, 40]}, "for": "M8", "through": True})
    assert said(items, "hole") == ["4× Ø9 THRU"]
    assert lines(items, "x") == [(-50, 50), (-40, 40)] and lines(items, "y") == [(-30, 30), (-20, 20)]


def test_a_hole_off_the_middle_is_placed_from_an_edge(tmp_path):
    items = sized(tmp_path, plate(), {"op": "hole", "name": "Pin", "on": "xy", "from_mm": 10, "into": "-", "at_mm": [[12, -5]], "diameter_mm": 6, "depth_mm": 7})
    assert said(items, "hole") == ["Ø6, 7 DEEP"]
    assert lines(items, "x") == [(-50, 12), (-50, 50)] and lines(items, "y") == [(-30, -5), (-30, 30)]


@pytest.mark.parametrize("hole,words", [
    ({"thread": "M6", "thread_mm": 12, "depth_mm": 16}, "M6, 12 DEEP / Ø5, 16 DEEP"),
    ({"thread": "M6", "through": True}, "M6 THRU / Ø5"),
    ({"diameter_mm": 9, "through": True, "counterbore": {"diameter_mm": 15, "depth_mm": 8}}, "Ø9 THRU / C'BORE Ø15, 8 DEEP"),
    ({"diameter_mm": 9, "through": True, "countersink": {"diameter_mm": 18}}, "Ø9 THRU / CSK Ø18 × 90°"),
])
def test_what_a_hole_note_says(tmp_path, hole, words):
    block = {"op": "extrude", "name": "Block", "on": "xy", "from_mm": 0, "to_mm": 30, "shapes": [{"rect_mm": [60, 60]}]}
    assert said(sized(tmp_path, block, {"op": "hole", "name": "H", "on": "xy", "from_mm": 30, "into": "-", "at_mm": [[0, 0]], **hole}), "hole") == [words]


def test_the_bearing_housing_has_every_size_once(tmp_path):
    job = json.loads((ROOT / "jobs/examples/demo-bearing-housing-r1.json").read_text(encoding="utf-8"))
    items = sized(tmp_path, *job["features"], parameters=job["parameters"])
    assert said(items, "diameter") == ["Ø104", "Ø80"]
    assert said(items, "hole") == ["4× M6, 12 DEEP / Ø5, 16 DEEP / ON Ø92", "4× Ø13.5 THRU", "Ø62 THRU"]
    assert said(items, "radius") == ["4× R15", "R4"] and said(items, "chamfer") == ["1 × 45°"]
    assert lines(items, "x") == lines(items, "y") == [(-65, 65), (-50, 50)]
    assert lines(items, "z") == [(0, 15), (0, 22), (0, 40)]


def test_a_ring_that_starts_off_the_axis_says_its_angle(tmp_path):
    disc = {"op": "extrude", "name": "Disc", "on": "xy", "from_mm": 0, "to_mm": 8, "shapes": [{"circle_mm": 90}]}
    items = sized(tmp_path, disc, {"op": "hole", "name": "H", "on": "xy", "from_mm": 8, "into": "-", "ring": {"count": 3, "diameter_mm": 70, "start_deg": 20}, "diameter_mm": 7, "through": True})
    assert said(items, "hole") == ["3× Ø7 THRU / ON Ø70, FIRST AT 20°"] and said(items, "diameter") == ["Ø90"]
    assert lines(items, "x") == lines(items, "y") == [] and lines(items, "z") == [(0, 8)]


def test_a_slot_has_its_length_and_width_and_no_radius(tmp_path):
    items = sized(tmp_path, plate(), {"op": "extrude", "name": "Slot", "mode": "cut", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"slot_mm": [40, 12], "at_mm": [10, 0]}]})
    assert lines(items, "x") == [(-50, 10), (-50, 50), (-10, 30)] and lines(items, "y") == [(-30, 30), (-6, 6)]
    assert said(items, "radius") == []


def test_a_slanting_face_is_placed_by_its_corners(tmp_path):
    items = sized(tmp_path, {"op": "extrude", "name": "Wedge", "on": "xz", "from_mm": 0, "to_mm": 20, "shapes": [{"polygon_mm": [[0, 0], [50, 0], [50, 10], [20, 30], [0, 30]]}]})
    assert (lines(items, "x"), lines(items, "y"), lines(items, "z")) == ([(0, 20), (0, 50)], [(0, 20)], [(0, 10), (0, 30)])


def test_what_has_no_size_on_the_sheet_is_named(tmp_path):
    items = sized(tmp_path, {"op": "loft", "name": "Cone", "on": "xy", "from_mm": 0, "to_mm": 20, "start": {"circle_mm": 40}, "end": {"circle_mm": 20}})
    assert [i["feature"] for i in items if i["kind"] == "left out"] == ["Cone"]
