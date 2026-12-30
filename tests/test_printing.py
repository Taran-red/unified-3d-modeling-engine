"""Parts for a 3D printer: the STL is the solid as one closed skin, and what a printer can't make is found on it, by feature and place."""
import copy
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_parts import BLOCK, HOUSING, built, job, ready  # noqa: E402

import check_part  # noqa: E402

from unified_3d_modeling_engine import partjob  # noqa: E402

STL = {"model": "part.step", "stl": True}


def printed(tmp_path, *features, change=None, **spec):
    """The checks of a part made for printing; change: what happens to the STL before it is checked."""
    asked, made, step = built(job(*features, outputs=STL, validation={"print": spec or True}), tmp_path)
    if change:
        change(step.with_suffix(".stl"))
    return check_part.check(asked, step, made)["checks"]


def box(name, x, y, z0, z1, at=(0, 0), **more):
    return {"op": "extrude", "name": name, "on": "xy", "from_mm": z0, "to_mm": z1, "shapes": [{"rect_mm": [x, y], "at_mm": list(at)}], **more}


def triangles(file):
    raw = file.read_bytes()
    return np.frombuffer(raw[84:], dtype=np.dtype([("f", "<f4", 12), ("a", "<u2")])).copy()


def write(file, rows):
    file.write_bytes(b"\0" * 80 + struct.pack("<I", len(rows)) + rows.tobytes())


# ---- the file for the printer

def test_the_stl_of_the_example_is_the_solid(tmp_path):
    asked, made, step = built(copy.deepcopy(HOUSING), tmp_path)
    found = check_part.check(asked, step, made)["checks"]["stl"]
    assert found["ok"], found
    assert found["triangles"] > 500 and found["hole_loss_mm"] <= 0.02


def missing(file):
    write(file, triangles(file)[1:])


def turned(file):
    rows = triangles(file)
    rows["f"][0, 3:9] = rows["f"][0][[6, 7, 8, 3, 4, 5]]
    write(file, rows)


def larger(file):
    rows = triangles(file)
    rows["f"][:, 3:] *= 1.01
    write(file, rows)


def twice(file):
    rows = triangles(file)
    more = rows.copy()
    more["f"][:, 3::3] += 200
    write(file, np.concatenate([rows, more]))


@pytest.mark.parametrize("change, says", [(missing, "open"), (turned, "inside out"), (larger, "size"), (twice, "2 separate"), (lambda f: f.unlink(), "no part.stl"),
                                          (lambda f: f.write_bytes(b"solid"), "read")])
def test_a_spoilt_stl_is_found(tmp_path, change, says):
    asked, made, step = built(job(BLOCK, outputs=STL), tmp_path)
    change(step.with_suffix(".stl"))
    found = check_part.check(asked, step, made)["checks"]["stl"]
    assert not found["ok"] and says in " ".join(found["problems"]), found


# ---- what a printer can make

def test_a_plain_bracket_prints(tmp_path):
    found = printed(tmp_path, box("Base", 60, 40, 0, 4), box("Upright", 4, 40, 0, 40, (-28, 0)), {"op": "hole", "name": "Screws", "on": "xy", "from_mm": 4, "into": "-", "at_mm": [[10, 0]],
                    "for": "M4", "through": True}, bed_mm=[220, 220, 250])["print"]
    assert found["ok"] and "warnings" not in found, found
    assert found["supports_mm2"] == 0 and found["thinnest_mm"] == pytest.approx(4, abs=0.01)


@pytest.mark.parametrize("wall, material, ok, says", [(0.6, "PLA", False, "0.60"), (0.9, "PLA", True, "0.90"), (1.2, "PLA", True, None), (0.7, "TPU", True, "0.70"), (0.5, "TPU", False, "0.50")])
def test_a_thin_wall_is_named_and_measured(tmp_path, wall, material, ok, says):
    found = printed(tmp_path, box("Base", 40, 40, 0, 4), box("Rib", wall, 30, 0, 20), material=material)["print"]
    said = " ".join(found["problems"] + found.get("warnings", []))
    assert found["ok"] is ok and ("Rib" in said and says in said if says else not said), found


def test_a_thicker_nozzle_needs_a_thicker_wall(tmp_path):
    found = printed(tmp_path, box("Base", 40, 40, 0, 4), box("Rib", 1.4, 30, 0, 20), nozzle_mm=0.8)["print"]
    assert not found["ok"] and "Rib" in found["problems"][0]


def test_a_sharp_or_rounded_edge_is_no_thin_wall(tmp_path):
    found = printed(tmp_path, BLOCK, {"op": "chamfer", "name": "Edge", "size_mm": 3, "edges": {"at": {"z": 20}}, "count": 4},
                    {"op": "fillet", "name": "Corners", "radius_mm": 2, "edges": {"along": "z"}, "count": 4})["print"]
    assert found["ok"] and "warnings" not in found, found


@pytest.mark.parametrize("gap, ok", [(0.15, False), (0.6, True)])
def test_a_gap_that_would_close_is_found(tmp_path, gap, ok):
    found = printed(tmp_path, BLOCK, box("Slot", gap, 40, 5, 20, mode="cut"))["print"]
    assert found["ok"] is ok and (ok or "Slot" in found["problems"][0] and "0.15" in found["problems"][0]), found


@pytest.mark.parametrize("size, ok, says", [(0.8, False, "too small"), (2, True, "drill"), (6, True, None)])
def test_small_holes(tmp_path, size, ok, says):
    found = printed(tmp_path, BLOCK, {"op": "hole", "name": "Pilot", "on": "xy", "from_mm": 20, "into": "-", "at_mm": [[20, 0]], "diameter_mm": size, "through": True})["print"]
    said = " ".join(found["problems"] + found.get("warnings", []))
    assert found["ok"] is ok and (says in said and "Pilot" in said if says else not said), found


def test_a_lying_round_hole_sags(tmp_path):
    lying = {"op": "hole", "name": "Axle", "on": "xz", "from_mm": 30, "into": "-", "at_mm": [[0, 10]], "diameter_mm": 10, "through": True}
    assert "Axle" in " ".join(printed(tmp_path / "a", BLOCK, lying)["print"]["warnings"])
    assert "warnings" not in printed(tmp_path / "b", BLOCK, {**lying, "diameter_mm": 4})["print"]
    assert "Axle" not in " ".join(printed(tmp_path / "c", BLOCK, lying, up="y")["print"].get("warnings", []))


TABLE = (box("Leg", 10, 10, 0, 30), box("Top", 50, 40, 30, 35))


def test_what_hangs_in_the_air_is_measured_and_a_better_way_up_is_offered(tmp_path):
    found = printed(tmp_path, *TABLE)["print"]
    assert found["ok"] and found["supports_mm2"] == pytest.approx(50 * 40 - 100, abs=1)
    said = " ".join(found["warnings"])
    assert "Top" in said and "-z" in said, said
    assert found["best_up"] == "-z"


def test_no_supports_wanted_makes_it_a_failure(tmp_path):
    assert not printed(tmp_path / "a", *TABLE, supports=False)["print"]["ok"]
    assert printed(tmp_path / "b", *TABLE, supports=False, up="-z")["print"]["ok"]


def test_a_slope_of_45_degrees_carries_itself(tmp_path):
    def cone(z):
        return {"op": "loft", "name": "Cone", "on": "xy", "from_mm": 0, "to_mm": z, "start": {"rect_mm": [20, 20]}, "end": {"rect_mm": [40, 40]}}
    assert printed(tmp_path / "a", cone(10.0))["print"]["supports_mm2"] == 0
    assert printed(tmp_path / "b", cone(8.0))["print"]["supports_mm2"] > 1000


def test_a_support_on_a_fitted_face_is_said(tmp_path):
    asked, made, step = built(job(box("Body", 60, 60, 0, 40), {"op": "hole", "name": "Seat", "on": "xy", "from_mm": 0, "into": "+", "at_mm": [[0, 0]], "diameter_mm": 30, "depth_mm": 20},
                                  outputs={**STL, "drawing": {"tolerances": [{"of": "Seat", "fit": "H7"}]}}, validation={"print": True}), tmp_path)
    found = check_part.check(asked, step, made)["checks"]["print"]
    assert "Seat" in " ".join(found["warnings"]) and "fit" in " ".join(found["warnings"])


@pytest.mark.parametrize("bed, ok", [([90, 90, 100], False), ([110, 70, 100], True), ([70, 110, 100], True), ([110, 70, 15], False)])
def test_it_must_fit_the_bed(tmp_path, bed, ok):
    found = printed(tmp_path, BLOCK, bed_mm=bed)["print"]
    assert found["ok"] is ok and (ok or "100 x 60 x 20" in found["problems"][0]), found


def test_a_part_to_print_needs_its_stl():
    assert any("stl" in p for p in partjob.prepare(job(BLOCK, validation={"print": True}))[1])
    assert any("nozzle" in p for p in partjob.prepare(job(BLOCK, outputs=STL, validation={"print": {"nozzle_mm": 0}}))[1])


@pytest.mark.parametrize("seed", range(12))
def test_random_ribs_slots_and_shelves_are_measured_as_made(tmp_path, seed):
    rng = np.random.default_rng(seed)
    rib, slot, shelf = (round(float(x), 2) for x in (rng.uniform(0.3, 2.5), rng.uniform(0.08, 1.2), rng.uniform(3, 15)))
    along = float(rng.uniform(12, 30))
    found = printed(tmp_path, box("Base", 80, 40, 0, 8), box("Rib", rib, along, 0, 25, (-25, 0)), box("Post", 12, 12, 0, 30, (20, 0)),
                    box("Shelf", 12, shelf, 20, 26, (20, -6 - shelf / 2)), box("Slot", slot, 20, 3, 8, (0, 0), mode="cut"))["print"]
    said = found["problems"]
    assert any("Rib" in p for p in said) is (rib < 0.8) and any("Slot" in p for p in said) is (slot < 0.2), (rib, slot, found)
    if rib < 1.5:
        assert found["thinnest_mm"] == pytest.approx(rib, abs=0.005)
    assert found["supports_mm2"] == pytest.approx(12 * shelf, rel=0.01)
