"""weights.csv on IFC models: blender/weights.py against known answers, and its list against blender/weightcheck.py, which finds the groups, bores and densities on its own.
Needs IfcOpenShell 0.9 like test_elements_ifc.py; skipped otherwise."""
import csv
import math

import numpy as np
import pytest

from test_pipework_ifc import Plant, model  # noqa: I001  (also puts blender/ on the path, and skips without IfcOpenShell 0.9)
from test_elements_ifc import model as frame_model  # noqa: E402
from test_isorandom_ifc import line  # noqa: E402

import pipework  # noqa: E402
import weightcheck  # noqa: E402
import weights  # noqa: E402

STRAIGHT = {"from": {"at_mm": [0, 0, 1000], "facing": "-x"}, "to": {"at_mm": [10000, 0, 1000], "facing": "+x"}}


def listed(ifc, folder, **asked):
    weights.write(ifc, folder / "weights.csv", asked)
    with open(folder / "weights.csv", encoding="utf-8", newline="") as fh:
        return {(r["Group"], r["Material"]): r for r in csv.DictReader(fh)}


def judged(ifc, folder, **asked):
    return weightcheck.check(ifc, folder / "weights.csv", asked)


def centre(row, full=False):
    return [float(row[f"{'Full_' if full else ''}{c}_mm"]) for c in "XYZ"]


def with_line(**f):
    p = Plant()
    p.pipe("p", **{**STRAIGHT, **f})
    pipework.finish(p.ifc)
    return p


def test_ten_metres_of_pipe_weigh_what_the_table_says(tmp_path):
    p = with_line()
    row = listed(p.ifc, tmp_path)["P", "Steel (assumed)"]
    assert float(row["Empty_kg"]) == pytest.approx(98.3, rel=0.004)  # EN 10220: 114.3 x 3.6 weighs 9.83 kg/m
    assert float(row["Full_kg"]) - float(row["Empty_kg"]) == pytest.approx(math.pi / 4 * 0.1071 ** 2 * 10 * 1000, rel=0.004)
    assert centre(row) == pytest.approx([5000, 0, 1000], abs=1) and row["Kind"] == "line"
    assert judged(p.ifc, tmp_path)[0] == []


def test_lines_with_corners_and_a_tee(tmp_path):
    p = Plant()
    p.equipment("a", (0, 0, 1000), 180, flanged=(220, 180, 8, 18))
    p.pipe("main", **{"from": {"at_mm": [0, 0, 1000], "facing": "-x"}, "to": {"at_mm": [3000, 2000, 2500], "facing": "+z"}})
    p.pipe("off", size="DN50", **{"from": {"on": "$main", "near_mm": [1200, 0, 1000], "facing": "+z"}, "to": {"at_mm": [1200, 1500, 2500], "facing": "+y"}})
    pipework.finish(p.ifc)
    listed(p.ifc, tmp_path)
    assert judged(p.ifc, tmp_path)[0] == []


def vessel(**more):
    ifc, make = model("IFC4", "MILLI")
    el = make("vessel", "T-1", container="$g", at_mm=[5000, 4000], kind="vessel", diameter_mm=1800, shell_mm=3000, wall_mm=8, bottom="dished", top="dished",
              support={"legs": 4, "height_mm": 900}, nozzles=[{"name": "N1", "size": "DN100", "on": "shell", "at_mm": 2500, "angle_deg": 0}], **more)
    return ifc, el


def test_a_vessel_empty_and_full(tmp_path):
    ifc, _ = vessel(material="S235")
    row = listed(ifc, tmp_path)["T-1", "S235"]
    shell = math.pi * 1.792 * 0.008 * 3 * 7850
    assert row["Kind"] == "equipment" and shell < float(row["Empty_kg"]) < 1.8 * shell
    held = float(row["Full_kg"]) - float(row["Empty_kg"])
    assert math.pi / 4 * 1.784 ** 2 * 3000 < held < math.pi / 4 * 1.784 ** 2 * 3700
    assert centre(row, True)[:2] == pytest.approx([5000, 4000], abs=15)
    assert judged(ifc, tmp_path)[0] == []


SHAPES = {
    "on a skirt": {"support": {"skirt": True, "height_mm": 1700}, "bottom": "dished"},
    "a silo with a cone": {"kind": "silo", "bottom": "cone", "cone_deg": 60, "outlet_mm": 300, "top": "cone", "support": {"skirt": True, "height_mm": 3200}},
    "lying on saddles": {"support": {"saddles": True, "height_mm": 1500}, "bottom": "elliptical", "top": "elliptical"},
    "open and flat": {"kind": "tank", "bottom": "flat", "top": "open", "support": None},
    "a cone on top": {"kind": "tank", "bottom": "flat", "top": "cone", "support": None},
}


def test_a_vessel_made_under_the_projects_old_name_is_filled_too(tmp_path):
    ifc, _ = vessel(material="S235")
    new = listed(ifc, tmp_path)["T-1", "S235"]
    for pset in ifc.by_type("IfcPropertySet"):
        pset.Name = pset.Name.replace("Unified3D_", "BlenderMCP_")
    assert listed(ifc, tmp_path)["T-1", "S235"] == new and judged(ifc, tmp_path)[0] == []
    weights.write(ifc, tmp_path / "weights.csv", {})
    emptied = (tmp_path / "weights.csv").read_text(encoding="utf-8").replace(new["Full_kg"], new["Empty_kg"])
    (tmp_path / "weights.csv").write_text(emptied, encoding="utf-8")
    assert judged(ifc, tmp_path)[0] != []


@pytest.mark.parametrize("shape", SHAPES)
def test_the_middle_of_what_a_vessel_holds(shape, tmp_path):
    """The room inside a skirt under the vessel once counted as contents too, and pulled the middle down by 680 mm."""
    f = {k: v for k, v in {"kind": "vessel", "top": "dished", "nozzles": [{"name": "N1", "size": "DN100", "on": "shell", "at_mm": 900, "angle_deg": 90}], **SHAPES[shape]}.items() if v is not None}
    ifc, make = model("IFC4", "MILLI")
    make("vessel", "T-1", container="$g", at_mm=[5000, 4000], diameter_mm=1800, shell_mm=3000, wall_mm=8, material="S235", direction_deg=30, **f)
    listed(ifc, tmp_path)
    assert judged(ifc, tmp_path)[0] == []


def test_what_it_is_filled_with_can_be_said(tmp_path):
    ifc, _ = vessel(material="S235")
    water, oil = (listed(ifc, tmp_path, **a)["T-1", "S235"] for a in ({}, {"items": {"T-1": {"contents_kg_m3": 850}}}))
    held = [float(r["Full_kg"]) - float(r["Empty_kg"]) for r in (water, oil)]
    assert held[1] == pytest.approx(0.85 * held[0], rel=1e-4)
    assert judged(ifc, tmp_path, items={"T-1": {"contents_kg_m3": 850}})[0] == []


def test_what_has_no_material_is_named_and_not_guessed(tmp_path):
    ifc, _ = vessel()
    row = next(r for r in listed(ifc, tmp_path).values() if r["Group"] == "T-1")
    assert row["Not_weighed"] == "T-1" and row["Empty_kg"] == ""
    problems, warnings, _ = judged(ifc, tmp_path)
    assert problems == [] and "T-1" in warnings[0]


def test_a_weight_from_the_makers_data_sheet(tmp_path):
    ifc, _ = vessel()
    row = next(r for r in listed(ifc, tmp_path, items={"T-1": {"empty_kg": 900, "full_kg": 9300}}).values() if r["Group"] == "T-1")
    assert (float(row["Empty_kg"]), float(row["Full_kg"]), row["Not_weighed"]) == (900, 9300, "")
    assert judged(ifc, tmp_path, items={"T-1": {"empty_kg": 900, "full_kg": 9300}})[:2] == ([], [])


def test_a_weight_for_something_that_is_not_there():
    ifc, _ = vessel()
    with pytest.raises(ValueError, match="P-9"):
        weights.rows(ifc, {"items": {"P-9": 400}})


def frame():
    ifc, make = frame_model()
    for x in (0, 6000):
        make("column", container="$g", at_mm=[x, 0], height_mm=4000, profile="HEB200", material="S355")
    return ifc


@pytest.mark.parametrize("version", ["IFC4", "IFC2X3"])
def test_steel_without_a_material_is_named_and_not_guessed(version, tmp_path):
    ifc, make = frame_model(version)
    make("column", container="$g", name="C1", at_mm=[0, 0], height_mm=4000, profile="HEB200")
    (row, *_) = listed(ifc, tmp_path).values()
    assert row["Not_weighed"] == "C1" and row["Empty_kg"] == "" and row["Material"] == ""
    assert judged(ifc, tmp_path)[0] == []


def test_steel_weighs_what_the_profile_table_says(tmp_path):
    ifc = frame()
    row = listed(ifc, tmp_path)["Loose parts", "S355"]
    assert float(row["Empty_kg"]) == pytest.approx(2 * 4 * 61.3, rel=0.005)  # HEB 200: 61.3 kg/m
    assert centre(row) == pytest.approx([3000, 0, 2000], abs=1) and row["Parts"] == "2"
    assert judged(ifc, tmp_path)[0] == []


FAULTS = {
    "a wrong density": lambda r: r.update(Empty_kg=f"{float(r['Empty_kg']) * 7850 / 7600:.1f}"),
    "too much inside": lambda r: r.update(Full_kg=f"{float(r['Full_kg']) * 1.03:.1f}"),
    "a centre 50 mm off": lambda r: r.update(Z_mm=str(float(r["Z_mm"]) + 50)),
    "a full centre 50 mm off": lambda r: r.update(Full_X_mm=str(float(r["Full_X_mm"]) + 50)),
    "a part too many": lambda r: r.update(Parts=str(int(r["Parts"]) + 1)),
    "another name": lambda r: r.update(Group="Q"),
    "another material": lambda r: r.update(Material="S355"),
    "another kind": lambda r: r.update(Kind="structure"),
    "something said to be left out": lambda r: r.update(Not_weighed="HV-1"),
    "no weight at all": lambda r: r.update(Empty_kg=""),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_a_fault_in_the_list_is_found(fault, tmp_path):
    p = with_line()
    listed(p.ifc, tmp_path)
    file = tmp_path / "weights.csv"
    rows = list(csv.DictReader(file.open(encoding="utf-8", newline="")))
    FAULTS[fault](rows[0])
    with file.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, weights.HEAD)
        w.writeheader()
        w.writerows(rows)
    assert judged(p.ifc, tmp_path)[0]


@pytest.mark.parametrize("which", [0, -1])
def test_a_row_that_is_gone_is_found(which, tmp_path):
    p = with_line()
    listed(p.ifc, tmp_path)
    file = tmp_path / "weights.csv"
    lines = file.read_text(encoding="utf-8").splitlines()
    del lines[1 if which == 0 else -1]
    file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert judged(p.ifc, tmp_path)[0]


def test_the_total_is_of_everything(tmp_path):
    ifc = with_line(**{"from": {"at_mm": [0, -0.3, 1000], "facing": "-x"}, "to": {"at_mm": [10000, -0.3, 1000], "facing": "+x"}}).ifc
    rows = list(listed(ifc, tmp_path).values())
    assert rows[-1]["Group"] == "Total" and float(rows[-1]["Full_kg"]) == pytest.approx(sum(float(r["Full_kg"]) for r in rows[:-1]), abs=0.2)
    assert np.isfinite(centre(rows[-1])).all() and not any(c == "-0" for r in rows for c in r.values())


@pytest.mark.parametrize("version, prefix", [("IFC4", None), ("IFC4X3_ADD2", "MILLI"), ("IFC2X3", "MILLI")])
def test_other_units_and_versions(version, prefix, tmp_path):
    p = Plant(version, prefix)
    p.pipe("p", **STRAIGHT)
    pipework.finish(p.ifc)
    row = listed(p.ifc, tmp_path)["P", "Steel (assumed)"]
    assert float(row["Empty_kg"]) == pytest.approx(98.3, rel=0.004) and centre(row) == pytest.approx([5000, 0, 1000], abs=1)
    assert judged(p.ifc, tmp_path)[0] == []


@pytest.mark.parametrize("seed", range(6))
def test_random_lines(seed, tmp_path):
    p = Plant()
    p.pipe("p", **line(np.random.default_rng(seed))[0])
    pipework.finish(p.ifc)
    listed(p.ifc, tmp_path)
    assert judged(p.ifc, tmp_path)[0] == []


@pytest.mark.parametrize("version", ["IFC4", "IFC2X3"])
@pytest.mark.parametrize("op, sizes, kg", [("duct", {"width_mm": 400, "height_mm": 200, "sheet_mm": 1}, 4 * (2 * 0.4 + 2 * 0.198) * 0.001 * 7850), ("duct", {"diameter_mm": 400, "sheet_mm": 1}, 4 * np.pi * 0.399 * 0.001 * 7850),
                                           ("cable_tray", {"width_mm": 300}, None)])
def test_ducts_and_cable_trays_hold_no_water(version, op, sizes, kg, tmp_path):
    import ductwork
    from common import Resolver
    p = Plant(version)
    getattr(ductwork, op)(p.ifc, Resolver(p.ifc, {}, p.aliases), p.body, {"name": "D-1", "container": "$g", "path_mm": [[0, 0, 3000], [4000, 0, 3000]], "material": "S235", **sizes})
    row = next(r for (group, _), r in listed(p.ifc, tmp_path).items() if group == "D-1")
    assert row["Kind"] == "duct" and row["Empty_kg"] == row["Full_kg"]
    assert kg is None or float(row["Empty_kg"]) == pytest.approx(kg, rel=0.005)
    assert judged(p.ifc, tmp_path)[0] == []
