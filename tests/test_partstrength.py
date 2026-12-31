"""Strength of a machine part: the job, the answer against textbook formulas, and a check that finds wrong answers by its own means."""
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sidecar"))
import check_part  # noqa: E402
import make_part  # noqa: E402
import partstrength  # noqa: E402

from unified_3d_modeling_engine import partjob, system  # noqa: E402

STEEL = {"e_mpa": 210000, "poisson": 0.3, "yield_mpa": 235}
BAR = {"op": "extrude", "name": "Bar", "on": "yz", "from_mm": 0, "to_mm": 120, "shapes": [{"rect_mm": [20, 12]}]}


def job(features, held, loads, **more):
    return {"schema_version": 1, "job_id": "strong", "document_type": "part", "units": "mm", "description": "A part for a test", "parameters": {},
            "part": {"name": "Part", "material": {"name": "S235", "density_kg_m3": 7850}}, "features": features, "outputs": {"model": "part.step"},
            "strength": {"material": STEEL, "held": held, "loads": loads, **more}}


def cantilever(force=-400, **more):
    return job([BAR], [{"faces": {"x": 0}}], [{"name": "Push", "faces": {"x": 120}, "force_n": [0, 0, force]}], **more)


def solved(asked, folder):
    asked, problems = partjob.prepare(asked)
    assert problems == [], problems
    made = make_part.make(asked, folder)
    partstrength.make(asked, folder)
    return asked, made, json.loads((folder / "strength.json").read_text())


def verdict(asked, made, folder):
    out = check_part.check(asked, folder / "part.step", made)["checks"]
    return {k: out[k] for k in ("strength", "strength_answer")}


def test_the_engine_comes_with_the_project():
    assert Path(system.engine()).is_file()
    sys.path.insert(0, str(ROOT / "engine"))
    import build
    assert build.NOTE.read_text().strip() == build.source(), "the engine's source has changed: run python engine/build.py"


def test_a_cantilever_as_in_the_textbook(tmp_path):
    asked, made, got = solved(cantilever(), tmp_path)
    inertia = 20 * 12 ** 3 / 12
    assert got["move_mm"] == pytest.approx(400 * 120 ** 3 / (3 * 210000 * inertia), rel=0.02)
    near = got["clear_mm"]  # the stress is judged from here on: next to a held face it has no true value
    assert got["peak_mpa"] == pytest.approx(400 * (120 - near) * 6 / inertia, rel=0.05)
    assert got["safety"] == pytest.approx(235 / got["peak_mpa"], rel=1e-3) and got["settled"]
    assert got["held"][0]["force_n"] == pytest.approx([0, 0, 400], abs=1)
    found = verdict(asked, made, tmp_path)
    assert found["strength_answer"]["ok"], found
    assert found["strength_answer"]["cuts"] >= 2


def test_too_weak_or_too_soft_is_a_failure(tmp_path):
    asked, made, _ = solved(cantilever(-2500, safety=1.5, most_move_mm=0.5), tmp_path)
    said = " ".join(verdict(asked, made, tmp_path)["strength"]["problems"])
    assert "safety" in said and "moves" in said


@pytest.mark.parametrize("spoil", [
    lambda s: s.update(peak_mpa=s["peak_mpa"] * 0.7, safety=s["safety"] / 0.7),
    lambda s: s.update(move_mm=s["move_mm"] * 0.8),
    lambda s: s["held"][0].update(force_n=[0, 0, 300]),
    lambda s: s.update(settled=True, peaks_mpa=[50, 90]),
])
def test_a_wrong_report_is_found(tmp_path, spoil):
    asked, made, got = solved(cantilever(), tmp_path)
    spoil(got)
    (tmp_path / "strength.json").write_text(json.dumps(got))
    assert not verdict(asked, made, tmp_path)["strength_answer"]["ok"]


@pytest.mark.parametrize("fault", ["material", "force", "face", "stress", "movement"])
def test_a_wrong_calculation_is_found(tmp_path, fault, monkeypatch):
    """The maker and the check both use the engine, so it is made to lie to both: only sums of the check's own can tell."""
    import partstrengthcheck
    real = partstrength.run

    def lying(lines, folder, name):
        if fault == "material":
            lines = [x if not x.startswith("material") else "material 150000 0.3" for x in lines]
        if fault == "force":
            lines = [x if not x.startswith("force") else " ".join([*x.split()[:2], "0", "0", "-300"]) for x in lines]
        if fault == "face":
            lines = [x if not x.startswith("force") else " ".join(["force", str((int(x.split()[1]) + 2) % 6), *x.split()[2:]]) for x in lines]
        out = real(lines, folder, name)
        for row in out["skin"] + out["probes"]:
            if row is not None and fault == "stress":
                row["vm"] *= 0.8
                row["s"] = [0.8 * x for x in row["s"]]
            if row is not None and fault == "movement":
                row["u"] = [0.8 * x for x in row["u"]]
        return out
    monkeypatch.setattr(partstrength, "run", lying)
    monkeypatch.setattr(partstrengthcheck, "run", lying)
    asked, made, _ = solved(cantilever(), tmp_path)
    assert not verdict(asked, made, tmp_path)["strength_answer"]["ok"], fault


def test_holes_and_pressure(tmp_path):
    """A thick tube under inner pressure, held between its ends: Lame's formula."""
    tube = [{"op": "extrude", "name": "Tube", "on": "xy", "from_mm": 0, "to_mm": 30, "shapes": [{"circle_mm": 80}]},
            {"op": "hole", "name": "Bore", "on": "xy", "from_mm": 30, "into": "-", "at_mm": [[0, 0]], "diameter_mm": 40, "through": True}]
    asked, made, got = solved(job(tube, [{"faces": {"z": 0}, "how": "slide"}, {"faces": {"z": 30}, "how": "slide"}, {"faces": {"circle_mm": 80}, "how": "slide"}],
                                  [{"name": "Oil", "faces": {"hole": "Bore"}, "pressure_mpa": 30}]), tmp_path)
    assert got["loads"][0]["area_mm2"] == pytest.approx(math.pi * 40 * 30, rel=0.01)
    assert verdict(asked, made, tmp_path)["strength_answer"]["ok"]


@pytest.mark.parametrize("change, said", [
    ({"held": []}, "held"),
    ({"loads": [{"name": "A", "faces": {"x": 120}}]}, "force_n or pressure_mpa"),
    ({"held": [{"faces": {"hole": "Nowhere"}}]}, "no hole"),
    ({"material": {**STEEL, "poisson": 0.5}}, "poisson"),
    ({"loads": []}, "load"),
])
def test_the_job_is_checked_first(change, said):
    asked = cantilever()
    asked["strength"].update(change)
    assert any(said in p for p in partjob.prepare(asked)[1]), partjob.prepare(asked)[1]


def test_a_face_that_is_not_there_is_named(tmp_path):
    asked, _ = partjob.prepare(job([BAR], [{"faces": {"x": 5}}], [{"name": "Push", "faces": {"x": 120}, "force_n": [0, 0, -1]}]))
    make_part.make(asked, tmp_path)
    with pytest.raises(ValueError, match="x = 5"):
        partstrength.make(asked, tmp_path)


def test_a_sharp_inner_corner_is_not_called_strong(tmp_path):
    """The stress there has no limit: it grows with every finer grid, so no figure may be given as the peak."""
    angle = [{"op": "extrude", "name": "Angle", "on": "xz", "from_mm": 0, "to_mm": 30, "shapes": [{"polygon_mm": [[0, 0], [60, 0], [60, 8], [8, 8], [8, 60], [0, 60]]}]}]
    asked, made, got = solved(job(angle, [{"faces": {"x": 60}}], [{"name": "Push", "faces": {"z": 60}, "force_n": [150, 0, 0]}]), tmp_path)
    assert got["at_sharp_edge"]
    found = verdict(asked, made, tmp_path)
    assert any("sharp" in p for p in found["strength"]["problems"]) and found["strength_answer"]["ok"], found
    got["at_sharp_edge"] = False
    (tmp_path / "strength.json").write_text(json.dumps(got))
    assert not verdict(asked, made, tmp_path)["strength_answer"]["ok"], "a report that keeps quiet about it"


def test_a_rounded_corner_is_judged(tmp_path):
    angle = [{"op": "extrude", "name": "Angle", "on": "xz", "from_mm": 0, "to_mm": 30, "shapes": [{"polygon_mm": [[0, 0], [60, 0], [60, 8], [8, 8], [8, 60], [0, 60]]}]},
             {"op": "fillet", "name": "Root", "radius_mm": 4, "edges": {"along": "y", "at": {"x": 8, "z": 8}}, "count": 1}]
    asked, made, got = solved(job(angle, [{"faces": {"x": 60}}], [{"name": "Push", "faces": {"z": 60}, "force_n": [150, 0, 0]}]), tmp_path)
    found = verdict(asked, made, tmp_path)
    assert not got["at_sharp_edge"] and got["settled"] and found["strength"]["ok"] and found["strength_answer"]["ok"], found


@pytest.mark.parametrize("seed, calculix", [(34, 155.7), (33, 133.9)])
def test_a_fillet_smaller_than_the_cells(seed, calculix, tmp_path):
    """The referee's random shafts: CalculiX with 0.3 mm elements at the fillet gave these. One grid over the whole part said 184 and 145."""
    import random
    from build123d import Axis, Cylinder, Pos, fillet  # noqa: F401
    sys.path.insert(0, str(ROOT / "tests" / "engine"))
    import referee
    r = random.Random(seed)
    shape, held, pushed, force = r.choice([referee.bracket, referee.plate, referee.shaft])(r)
    asked = {"features": [], "part": {}, "strength": {"material": {"e_mpa": 210000, "poisson": 0.3, "yield_mpa": 235}, "held": [{"faces": {"xyz"[held[0]]: held[1]}}],
                                                      "loads": [{"name": "End", "faces": {"xyz"[pushed[0]]: pushed[1]}, "force_n": force}]}}
    got, _, _ = partstrength.solve(asked, shape.solids()[0], tmp_path)
    assert got["settled"] and got["peak_mpa"] == pytest.approx(calculix, rel=0.04)
