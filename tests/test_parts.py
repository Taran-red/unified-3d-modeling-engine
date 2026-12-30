"""Machine parts: what a job may say, the solid it makes, and the check that measures the finished STEP file with maths of its own."""
import copy
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sidecar"))
import check_part  # noqa: E402
import make_part  # noqa: E402

from unified_3d_modeling_engine import partjob  # noqa: E402

HOUSING = json.loads((ROOT / "jobs/examples/demo-bearing-housing-r1.json").read_text(encoding="utf-8"))
del HOUSING["outputs"]["drawing"]  # here only the solid is made and measured, no sheet is rendered: see test_parts_job.py and test_partdrawing.py
BLOCK = {"op": "extrude", "name": "Block", "on": "xy", "from_mm": 0, "to_mm": 20, "shapes": [{"rect_mm": [100, 60]}]}


def job(*features, **more):
    return {"schema_version": 1, "job_id": "part-test", "document_type": "part", "units": "mm", "description": "A part for a test", "parameters": {}, "part": {"name": "Part"},
            "features": list(features), "outputs": {"model": "part.step"}, **more}


def ready(asked):
    out, problems = partjob.prepare(asked)
    assert problems == [], problems
    return out


def built(asked, folder):
    folder.mkdir(parents=True, exist_ok=True)
    asked = ready(asked)
    made = make_part.make(asked, folder)
    return asked, made, folder / asked["outputs"]["model"]


def verdict(asked, folder, instead=None):
    """What the check says of a part; instead: the job the file is really made from."""
    _, made, step = built(instead or asked, folder)
    return check_part.check(ready(asked), step, made)


def failed(found):
    return {k: v["problems"] for k, v in found["checks"].items() if not v["ok"]}


# ---- the job

def test_numbers_are_worked_out_from_parameters():
    out = ready(HOUSING)
    assert out["features"][1]["shapes"][0]["circle_mm"] == 104 and out["features"][3]["from_mm"] == 22 and out["parameters"]["seat"] == 80


def test_holes_get_their_drill_from_the_thread_or_the_bolt():
    out = ready(HOUSING)["features"]
    assert (out[5]["diameter_mm"], out[6]["diameter_mm"]) == (13.5, 5)


@pytest.mark.parametrize("change, says", [
    ({"to_mm": 0}, "from_mm and to_mm"), ({"shapes": [{"rect_mm": [100, 60], "corner_mm": 31}]}, "corner"), ({"to_mm": {"param": "nope"}}, "nope"),
    ({"to_mm": {"expr": "1/0"}}, "to_mm"), ({"mode": "cut"}, "first"), ({"shapes": [{"polygon_mm": [[0, 0], [10, 0], [0, 10], [10, 10]]}]}, "crosses itself"),
    ({"shapes": [{"rect_mm": [100, 60]}, {"rect_mm": [10, 10], "circle_mm": 5}]}, "shapes")])
def test_what_is_wrong_is_said_before_anything_is_made(change, says):
    problems = partjob.prepare(job({**BLOCK, **change}))[1]
    assert problems and any(says in p for p in problems), problems


@pytest.mark.parametrize("hole, says", [
    ({"diameter_mm": 8}, "depth_mm or through"), ({"diameter_mm": 8, "thread": "M8", "through": True}, "one of"), ({"thread": "M9", "through": True}, "M9"),
    ({"thread": "M8", "depth_mm": 10, "thread_mm": 12}, "thread_mm"), ({"diameter_mm": 8, "through": True, "counterbore": {"diameter_mm": 7, "depth_mm": 3}}, "counterbore")])
def test_what_is_wrong_with_a_hole(hole, says):
    problems = partjob.prepare(job(BLOCK, {"op": "hole", "name": "H", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[0, 0]], **hole}))[1]
    assert problems and any(says in p for p in problems), problems


# ---- the solid, against sums done by hand

SQ = 100 * 60 * 20
HAND = {
    "block": ([BLOCK], SQ),
    "hole through": ([BLOCK, {"op": "hole", "name": "H", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[10, 5], [-20, 5]], "diameter_mm": 10, "through": True}], SQ - 2 * math.pi * 25 * 20),
    "blind hole with its point": ([BLOCK, {"op": "hole", "name": "H", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[0, 0]], "diameter_mm": 10, "depth_mm": 12}],
                                  SQ - math.pi * 25 * (12 + 5 / math.tan(math.radians(59)) / 3)),
    "counterbore": ([BLOCK, {"op": "hole", "name": "H", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[0, 0]], "diameter_mm": 10, "through": True, "counterbore": {"diameter_mm": 18, "depth_mm": 8}}],
                    SQ - math.pi * (25 * 12 + 81 * 8)),
    "countersink": ([BLOCK, {"op": "hole", "name": "H", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[0, 0]], "diameter_mm": 10, "through": True, "countersink": {"diameter_mm": 20}}],
                    SQ - math.pi * (25 * 15 + 5 * (100 + 50 + 25) / 3)),
    "hole from the side": ([BLOCK, {"op": "hole", "name": "H", "on": "xz", "from_mm": -30, "into": "+", "at_mm": [[0, 10]], "diameter_mm": 8, "through": True}], SQ - math.pi * 16 * 60),
    "slot cut": ([BLOCK, {"op": "extrude", "name": "S", "mode": "cut", "on": "xy", "from_mm": 12, "to_mm": 20, "shapes": [{"slot_mm": [40, 10], "at_mm": [5, 0], "turn_deg": 30}]}],
                 SQ - 8 * (30 * 10 + math.pi * 25)),
    "frame": ([{**BLOCK, "shapes": [{"rect_mm": [100, 60]}, {"rect_mm": [80, 40], "cut": True}]}], 20 * (6000 - 3200)),
    "hexagon": ([{**BLOCK, "shapes": [{"hexagon_mm": 24}]}], 20 * math.sqrt(3) / 2 * 24 ** 2),
    "path with an arc": ([{**BLOCK, "on": "yz", "shapes": [{"path_mm": [[0, 0], [40, 0], [40, 20], {"through": [20, 40], "to": [0, 20]}]}]}], 20 * (800 + math.pi * 200)),
    "turned": ([{"op": "revolve", "name": "R", "on": "xz", "axis": "z", "shapes": [{"polygon_mm": [[10, 0], [30, 0], [30, 20], [10, 20]]}]}], math.pi * 800 * 20),
    "turned half": ([{"op": "revolve", "name": "R", "on": "xz", "axis": "z", "angle_deg": 180, "shapes": [{"polygon_mm": [[10, 0], [30, 0], [30, 20], [10, 20]]}]}], math.pi * 400 * 20),
    "cone": ([{"op": "loft", "name": "L", "on": "xy", "from_mm": 0, "to_mm": 30, "start": {"circle_mm": 40}, "end": {"circle_mm": 20}}], math.pi * 10 * (400 + 200 + 100)),
    "bent bar": ([{"op": "sweep", "name": "B", "path_mm": [[0, 0, 0], [100, 0, 0], [100, 80, 0]], "bend_mm": 20, "diameter_mm": 10}], math.pi * 25 * (80 + 60 + math.pi * 10)),
    "bent tube": ([{"op": "sweep", "name": "B", "path_mm": [[0, 0, 0], [100, 0, 0], [100, 80, 0]], "bend_mm": 20, "diameter_mm": 10, "bore_mm": 6}], math.pi * 16 * (80 + 60 + math.pi * 10)),
    "chamfer": ([BLOCK, {"op": "chamfer", "name": "C", "size_mm": 2, "edges": {"along": "z"}, "count": 4}], SQ - 4 * 2 * 20),
    "fillet": ([BLOCK, {"op": "fillet", "name": "F", "radius_mm": 5, "edges": {"along": "z"}, "count": 4}], SQ - (4 - math.pi) * 25 * 20),
    "open box": ([BLOCK, {"op": "shell", "name": "S", "wall_mm": 3, "open": [{"z": 20}]}], SQ - 94 * 54 * 17),
    "mirrored": ([{**BLOCK, "shapes": [{"rect_mm": [40, 20], "at_mm": [15, 0]}]}, {"op": "mirror", "name": "M", "across": "x"}], 70 * 20 * 20),
}


@pytest.mark.parametrize("what", HAND)
def test_the_solid_has_the_volume_worked_out_by_hand_and_passes(what, tmp_path):
    features, volume = HAND[what]
    found = verdict(job(*features), tmp_path)
    assert failed(found) == {}
    assert found["measured"]["volume_mm3"] == pytest.approx(volume, rel=1e-6)


# ---- the example

def test_the_housing_passes_and_changes_with_one_parameter(tmp_path):
    first = verdict(HOUSING, tmp_path / "a")
    assert failed(first) == {} and first["measured"]["size_mm"] == pytest.approx([130, 130, 40])
    assert first["measured"]["mass_kg"] == pytest.approx(first["measured"]["volume_mm3"] * 7200e-9, abs=0.001)
    bigger = copy.deepcopy(HOUSING)
    bigger["parameters"]["seat"] = 85
    second = verdict(bigger, tmp_path / "b")
    assert failed(second) == {} and 0 < second["measured"]["volume_mm3"] - first["measured"]["volume_mm3"]


def other(where, **change):
    out = copy.deepcopy(HOUSING)
    out["features"][where].update(change)
    return out


@pytest.mark.parametrize("instead, says", [
    (other(5, grid={"count": [2, 2], "step_mm": [100, 99]}), "Flange bolts"), (other(6, depth_mm=14.5), "Cover screws"), (other(4, diameter_mm=62.3), "Shaft"),
    (other(3, from_mm=21.8), "Seat"), (other(2, radius_mm=3), "Root"), (other(7, size_mm=1.5), "Lead-in"), (other(0, shapes=[{"rect_mm": [130, 130.3], "corner_mm": 15}]), "Flange"),
    (other(6, ring={"count": 4, "diameter_mm": 92, "start_deg": 5}), "Cover screws")])
def test_a_file_that_differs_from_its_job_is_caught_and_the_feature_named(instead, says, tmp_path):
    problems = failed(verdict(HOUSING, tmp_path, instead))
    assert problems and any(says in p for ps in problems.values() for p in ps), problems


def test_a_missing_feature_is_caught(tmp_path):
    less = copy.deepcopy(HOUSING)
    del less["features"][7]
    problems = failed(verdict(HOUSING, tmp_path, less))
    assert any("Lead-in" in p for ps in problems.values() for p in ps), problems


# ---- what the job asks to be checked

@pytest.mark.parametrize("asked, says", [({"size_mm": [130, 130, 41]}, "41"), ({"volume_mm3": 1000}, "volume"), ({"mass_kg": 9}, "mass"), ({"holes": {"M12": 3}}, "M12"), ({"holes": {"M8": 1}}, "M8")])
def test_what_is_asked_of_the_part(asked, says, tmp_path):
    problems = failed(verdict({**HOUSING, "validation": asked}, tmp_path))
    assert any(says in p for ps in problems.values() for p in ps), problems


# ---- what can't be made

@pytest.mark.parametrize("features, says", [
    ([BLOCK, {"op": "fillet", "name": "F", "radius_mm": 40, "edges": {"along": "z"}, "count": 4}], "F: "),
    ([BLOCK, {"op": "fillet", "name": "F", "radius_mm": 4, "edges": {"along": "z"}, "count": 3}], "4 edges"),
    ([BLOCK, {"op": "extrude", "name": "Far", "on": "xy", "from_mm": 0, "to_mm": 5, "shapes": [{"circle_mm": 5, "at_mm": [200, 0]}]}], "Far"),
    ([BLOCK, {"op": "hole", "name": "Miss", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[90, 0]], "diameter_mm": 5, "through": True}], "Miss")])
def test_what_cannot_be_made_is_said(features, says, tmp_path):
    with pytest.raises(ValueError, match=says):
        built(job(*features), tmp_path)


# ---- found by random parts

def test_a_countersink_deeper_than_its_hole_is_refused():
    hole = {"op": "hole", "name": "Shallow", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[0, 0]], "diameter_mm": 6.8, "depth_mm": 5, "countersink": {"diameter_mm": 19}}
    _, problems = partjob.prepare(job(BLOCK, hole))
    assert len(problems) == 1 and "Shallow" in problems[0] and "6.1 mm deep" in problems[0]


def test_a_countersink_nearly_as_deep_as_its_hole_passes(tmp_path):
    hole = {"op": "hole", "name": "Shallow", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[0, 0], [25, 10]], "diameter_mm": 8.2, "depth_mm": 6.9, "countersink": {"diameter_mm": 19}}
    assert failed(verdict(job(BLOCK, hole), tmp_path)) == {}  # its cone, carried on, would be wider than the drill's point


SPLINE = [
    {"op": "extrude", "name": "Base", "on": "xz", "from_mm": 0, "to_mm": 25.1, "shapes": [{"rect_mm": [61.3, 74.1], "turn_deg": 11.6}]},
    {"op": "hole", "name": "hole 0", "on": "xz", "from_mm": 25.1, "into": "-", "at_mm": [[9.0, 13.9]], "thread": "M8", "through": True, "diameter_mm": 6.8},
    {"op": "sweep", "name": "sweep 1", "mode": "add", "diameter_mm": 8, "bend_mm": 13.0, "path_mm": [[0, 0, 5], [42.4, 0, 5], [42.2, 41.8, 22.8]]},
    {"op": "revolve", "name": "rev 2", "on": "xy", "axis": "x", "mode": "add", "angle_deg": 180.0, "shapes": [{"rect_mm": [11.2, 11.5], "corner_mm": 1.6, "turn_deg": 73.6, "at_mm": [7.3, 22.2]}], "axis_at_mm": 0},
    {"op": "loft", "name": "loft 3", "on": "xz", "from_mm": 24.1, "to_mm": 50.1, "start": {"circle_mm": 21.8, "at_mm": [0, 0]}, "end": {"circle_mm": 17.7, "at_mm": [2.5, 0]}}]


def test_a_point_the_kernel_puts_on_the_wrong_side_is_asked_again(tmp_path):
    """Beside the spline face of this loft the kernel's own answer is wrong for a point or two, and not the same twice."""
    assert failed(verdict(job(*[{k: v for k, v in f.items() if k != "point_deg" and not (k == "diameter_mm" and "thread" in f)} for f in SPLINE]), tmp_path)) == {}


def test_the_side_of_a_point_by_the_nearest_face(tmp_path):
    asked, _, step = built(job(BLOCK, {"op": "hole", "name": "H", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[0, 0]], "diameter_mm": 10, "through": True}), tmp_path)
    solid = check_part.Solid(step)
    assert [solid.side(p) for p in ([20, 0, 19.99], [20, 0, 20.01], [4.99, 0, 10], [5.01, 0, 10], [49.99, 29.99, 19.99], [50.01, 30.01, 20.01])] == [True, False, False, True, True, False]


def test_an_edge_that_cannot_be_measured_is_said(tmp_path):
    """The second step works on an edge that the first one made: its shape before isn't known to the check, so how deep it is cut stays unmeasured."""
    first = {"op": "chamfer", "name": "First", "size_mm": 3, "edges": {"at": {"z": 20}}, "count": 4}
    found = verdict(job(BLOCK, first, {"op": "chamfer", "name": "Second", "size_mm": 0.5, "edges": {"at": {"z": 20}}, "count": 4}), tmp_path)
    assert found["checks"]["edges"]["not_measured"] == ["Second: 4 of 4 edges"] and failed(found) == {}
    assert "not_measured" not in verdict(job(BLOCK, first), tmp_path)["checks"]["edges"]


def test_a_closed_shell_that_the_kernel_gives_up_on_names_the_feature(tmp_path):
    hole = {"op": "hole", "name": "Holes", "on": "xz", "from_mm": 34, "into": "-", "ring": {"count": 2, "diameter_mm": 29.9, "start_deg": 40.3}, "thread": "M8", "depth_mm": 18.1,
            "countersink": {"diameter_mm": 19}}
    round_ = {"op": "extrude", "name": "Round", "on": "xz", "from_mm": 0, "to_mm": 34, "shapes": [{"circle_mm": 50.7}]}
    with pytest.raises(ValueError, match="Inside: it can't be hollowed out with a wall of 2 mm"):
        built(job(round_, hole, {"op": "shell", "name": "Inside", "wall_mm": 2, "open": []}), tmp_path)


RANDOM = json.loads((ROOT / "tests/data/random-parts.json").read_text(encoding="utf-8"))  # good parts the check once found fault with, already in plain numbers


@pytest.mark.parametrize("which", RANDOM)
def test_random_parts_that_are_right_pass(which, tmp_path):
    """Rounded edges on curved faces, edges made by an earlier chamfer, and mirrors and shells after rounding."""
    asked = {**job(*RANDOM[which])}
    made = make_part.make(asked, tmp_path)
    assert failed(check_part.check(asked, tmp_path / "part.step", made)) == {}
