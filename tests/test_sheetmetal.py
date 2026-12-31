"""Bent sheet metal: the part, its flat pattern, and the check that one folds into the other."""
import copy
import json
import math
import random
import sys

import ezdxf
import pytest

from unified_3d_modeling_engine import schema, sheetjob
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import check_sheet  # noqa: E402
import make_sheet  # noqa: E402


def job(panels, thickness=2, bend=2, **more):
    return {"schema_version": 1, "job_id": "t-sheet", "document_type": "sheet_metal", "units": "mm", "description": "test", "part": {"name": "Bracket"},
            "sheet": {"thickness_mm": thickness, "bend_mm": bend, **more}, "panels": panels, "outputs": {"model": "part.step"}}


def flange(name, on, edge, length, **more):
    return {"name": name, "on": on, "edge": edge, "length_mm": length, **more}


ANGLE = [{"name": "Base", "rect_mm": [100, 30]}, flange("Wall", "Base", "top", 34)]
BOX = [{"name": "Base", "rect_mm": [120, 80], "cuts": [{"circle_mm": 12, "at_mm": [60, 40]}]},
       *(flange(e, "Base", e, 25) for e in ("left", "right", "top")), flange("bottom", "Base", "bottom", 25, cuts=[{"slot_mm": [20, 6], "at_mm": [60, 15]}]),
       flange("Lip", "bottom", "top", 12)]
CLIP = [{"name": "Base", "outline_mm": [[0, 0], [90, 0], [90, 50], [60, 70], [0, 70]]}, flange("Tab", "Base", 1, 30, from_mm=20, to_mm=50, angle_deg=60, turn="down"),
        flange("Side", "Base", 5, 20, bend_mm=4, angle_deg=120), flange("Slant", "Base", 3, 18)]
ALL = {"angle": ANGLE, "box": BOX, "clip": CLIP}


def ready(asked):
    out, problems = schema.prepare(copy.deepcopy(asked))
    assert problems == []
    return out


def made(asked, folder):
    asked = ready(asked)
    folder.mkdir(exist_ok=True)
    (folder / "job.json").write_text(json.dumps(asked), encoding="utf-8")
    assert make_sheet.main(folder) == 0, (folder / "native.json").read_text(encoding="utf-8")
    return folder


def failed(folder, asked=None):
    out = check_sheet.check(ready(asked) if asked else json.loads((folder / "job.json").read_text(encoding="utf-8")), folder)
    return {k: c["problems"] for k, c in out["checks"].items() if not c["ok"]}


def refused(asked, *words):
    problems = schema.prepare(copy.deepcopy(asked))[1]
    assert problems and all(w in " ".join(problems) for w in words), problems


def test_the_flat_length_is_the_published_one(tmp_path):
    """2 mm sheet, 2 mm radius, legs of 30 and 34 mm outside: DIN 6935 takes 3.84 mm off, 60.16 mm is cut."""
    folder = made(job(ANGLE), tmp_path / "a")
    out = check_sheet.check(json.loads((folder / "job.json").read_text(encoding="utf-8")), folder)
    assert out["status"] == "PASS", out["checks"]
    assert out["measured"]["flat_mm"] == [100, pytest.approx(60.16, abs=0.005)] and out["measured"]["size_mm"] == pytest.approx([100, 30, 34], abs=1e-3)


def test_a_k_factor_of_ones_own(tmp_path):
    out = ready(job(ANGLE, k_factor=0.5))
    assert out["panels"][1]["allowance_mm"] == pytest.approx(math.pi / 2 * 3) and ready(job(ANGLE, bend=12))["panels"][1]["allowance_mm"] == pytest.approx(math.pi / 2 * 13)


@pytest.mark.parametrize("name", ALL)
def test_parts_are_made_and_fold_from_their_flat_pattern(name, tmp_path):
    folder = made(job(ALL[name]), tmp_path / "a")
    assert failed(folder) == {}
    doc = ezdxf.readfile(folder / "part-flat.dxf")
    assert {e.dxf.layer for e in doc.modelspace()} <= {"CUT", "BEND UP", "BEND DOWN"} and doc.header["$INSUNITS"] == 4
    assert len([e for e in doc.modelspace() if e.dxf.layer.startswith("BEND")]) == len(ALL[name]) - 1


def test_a_round_hole_stays_a_circle_in_the_flat_pattern(tmp_path):
    folder = made(job(BOX), tmp_path / "a")
    assert [round(2 * c.dxf.radius, 6) for c in ezdxf.readfile(folder / "part-flat.dxf").modelspace().query("CIRCLE")] == [12]


FAULTS = {"a hole elsewhere": lambda j: j["panels"][0]["cuts"][0].update(at_mm=[60.1, 40]), "a hole too wide": lambda j: j["panels"][0]["cuts"][0].update(circle_mm=12.1),
          "a longer wall": lambda j: j["panels"][2].update(length_mm=25.1), "a wall not upright": lambda j: j["panels"][3].update(angle_deg=89.5),
          "another radius": lambda j: j["panels"][1].update(bend_mm=2.1), "a wall missing": lambda j: j["panels"].pop(1), "the other way": lambda j: j["panels"][5].update(turn="down"),
          "thicker": lambda j: j["sheet"].update(thickness_mm=2.05), "a slot moved up its wall": lambda j: j["panels"][4]["cuts"][0].update(at_mm=[60, 15.1])}


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    return made(job(BOX), tmp_path_factory.mktemp("box") / "a")


@pytest.mark.parametrize("name", FAULTS)
def test_a_part_that_differs_from_its_job_is_noticed(name, box):
    asked = job(copy.deepcopy(BOX))
    FAULTS[name](asked)
    assert set(failed(box, asked)) & {"faces", "features"}


def _dxf(change):
    def do(folder):
        doc = ezdxf.readfile(folder / "part-flat.dxf")
        change(doc.modelspace())
        doc.saveas(folder / "part-flat.dxf")
    return do


FLAT = {"a hole left out": _dxf(lambda m: m.delete_entity(m.query("CIRCLE")[0])), "a hole moved": _dxf(lambda m: m.query("CIRCLE")[0].translate(0.1, 0, 0)),
        "a bend line moved": _dxf(lambda m: m.query("LINE")[2].translate(0.1, 0.1, 0)), "a bend the other way": _dxf(lambda m: setattr(m.query("LINE")[0].dxf, "layer", "BEND DOWN")),
        "a bend line left out": _dxf(lambda m: m.delete_entity(m.query("LINE")[0])), "a bit larger": _dxf(lambda m: [e.scale(1.001, 1.001, 1) for e in m]),
        "an outline left open": _dxf(lambda m: [e.close(False) for e in m.query("LWPOLYLINE")]), "a scratch": _dxf(lambda m: m.add_line((50, 50), (52, 50), dxfattribs={"layer": "CUT"})),
        "a corner moved": _dxf(lambda m: next(e for e in m.query("LWPOLYLINE") if len(e) > 8).__setitem__(3, (0.2, 0.2)))}


@pytest.mark.parametrize("name", FLAT)
def test_a_flat_pattern_that_is_wrong_is_noticed(name, box, tmp_path):
    import shutil
    folder = shutil.copytree(box, tmp_path / "a")
    FLAT[name](folder)
    assert "flat" in failed(folder)


def test_a_wrong_bend_list_is_noticed(box, tmp_path):
    import shutil
    folder = shutil.copytree(box, tmp_path / "a")
    text = (folder / "bends.csv").read_text(encoding="utf-8")
    assert text.count("\n") == 6 and ",90," in text
    (folder / "bends.csv").write_text(text.replace(",90,", ",91,", 1), encoding="utf-8")
    assert set(failed(folder)) == {"bends"}


def test_what_the_user_asked_for_is_measured(tmp_path):
    asked = {**job(ANGLE), "validation": {"size_mm": [100, 30, 34], "flat_mm": [100, 60.16]}}
    asked["part"]["material"] = {"name": "S235", "density_kg_m3": 7850}
    folder = made(asked, tmp_path / "a")
    assert failed(folder) == {}
    asked["validation"] = {"size_mm": [100, 30, 35], "flat_mm": [100, 61], "mass_kg": 1}
    assert len(failed(folder, asked)["asked"]) == 3


def test_what_cant_be_made_is_refused():
    refused(job([*ANGLE, flange("Wall", "Base", "left", 20)]), "Wall")
    refused(job([*ANGLE, flange("B", "Nowhere", "left", 20)]), "Nowhere")
    refused(job([*ANGLE, flange("B", "Base", "top", 20)]), "top")
    refused(job([{"name": "Base", "outline_mm": [[0, 0], [9, 0], [0, 9]]}, flange("B", "Base", 4, 20)]), "4")
    refused(job([ANGLE[0], flange("B", "Base", "top", 3.5)]), "length_mm")
    refused(job([ANGLE[0], flange("B", "Base", "top", 30, from_mm=50, to_mm=120)]), "from_mm")
    refused(job([{**ANGLE[0], "cuts": [{"circle_mm": 5, "at_mm": [50, 28]}]}, ANGLE[1]]), "bend")
    refused(job([{**ANGLE[0], "cuts": [{"circle_mm": 5, "at_mm": [0, 10]}]}, ANGLE[1]]), "edge")
    refused(job([{**ANGLE[0], "cuts": [{"circle_mm": 5, "at_mm": [20, 10]}, {"circle_mm": 5, "at_mm": [22, 10]}]}, ANGLE[1]]), "each other")
    refused(job([{"name": "Base", "outline_mm": [[0, 0], [100, 0], [100, 100], [60, 100], [60, 30], [40, 30], [40, 100], [0, 100]]}, flange("A", "Base", 4, 30), flange("B", "Base", 6, 30)]), "one sheet")


def test_walls_that_meet_are_refused(tmp_path):
    asked = ready(job([{"name": "Base", "rect_mm": [40, 60]}, flange("A", "Base", "left", 60, angle_deg=120), flange("B", "Base", "right", 60, angle_deg=120)]))
    (tmp_path / "job.json").write_text(json.dumps(asked), encoding="utf-8")
    assert make_sheet.main(tmp_path) == 1 and "A" in (said := json.loads((tmp_path / "native.json").read_text(encoding="utf-8"))["error"]) and "B" in said


def test_a_hole_near_a_bend_and_a_short_wall_are_warned_of(tmp_path):
    panels = [{**ANGLE[0], "cuts": [{"circle_mm": 5, "at_mm": [50, 21]}]}, flange("Wall", "Base", "top", 7)]
    folder = made(job(panels), tmp_path / "a")
    said = " ".join(check_sheet.check(json.loads((folder / "job.json").read_text(encoding="utf-8")), folder)["checks"]["making"]["warnings"])
    assert "Base" in said and "Wall" in said


def random_job(seed):
    r = random.Random(seed)
    t, bend = r.choice([1, 1.5, 2, 3]), r.choice([1, 2, 3, 5])
    w, h = r.randint(80, 300), r.randint(80, 300)
    panels = [{"name": "Base", "rect_mm": [w, h], "cuts": [{"circle_mm": r.randint(3, 14), "at_mm": [w / 2 + r.uniform(-8, 8), h / 2 + r.uniform(-8, 8)]}]}]
    for k, edge in enumerate(r.sample(["left", "right", "top", "bottom"], r.randint(1, 4))):
        long, more = h if edge in ("left", "right") else w, {}
        if r.random() < 0.4:
            more = {"from_mm": round(r.uniform(0.2, 0.35) * long, 2), "to_mm": round(r.uniform(0.6, 0.8) * long, 2)}
        length = r.randint(22, 38)
        if r.random() < 0.5:
            more["cuts"] = [r.choice([{"circle_mm": 4}, {"slot_mm": [9, 4], "turn_deg": r.randint(0, 180)}, {"rect_mm": [8, 4], "corner_mm": 1}])
                            | {"at_mm": [((more["from_mm"] + more["to_mm"]) / 2 if "from_mm" in more else long / 2), length - 6.5]}]
        panels.append(flange(f"F{k}", "Base", edge, length, angle_deg=r.choice([90, 90, 90, 30, 45, 100, 120]), turn=r.choice(["up", "up", "down"]), **more))
        if r.random() < 0.4 and "cuts" not in more:
            panels.append(flange(f"G{k}", f"F{k}", "top", r.randint(18, 24), angle_deg=r.choice([90, 45, 80]), turn=r.choice(["up", "down"])))
    return job(panels, t, bend)


@pytest.mark.parametrize("seed", range(6))
def test_random_parts(seed, tmp_path):
    asked = random_job(seed)
    assert failed(made(asked, tmp_path / "a")) == {}
