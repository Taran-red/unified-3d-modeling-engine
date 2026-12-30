"""Pressure lost in lines of pipe: blender/pressure.py against known answers, and its list against blender/pressurecheck.py, which measures the
solids and solves on its own. Needs IfcOpenShell 0.9 like test_elements_ifc.py; skipped otherwise."""
import csv
import math

import numpy as np
import pytest

from test_isorandom_ifc import line  # noqa: I001  (also puts blender/ on the path, and skips without IfcOpenShell 0.9)
from test_pipework_ifc import Plant, fine

import pipework  # noqa: E402
import pressure  # noqa: E402
import pressurecheck  # noqa: E402

WATER = {"density_kg_m3": 998.0, "viscosity_mpa_s": 1.0}


@pytest.mark.parametrize("re, rough", [(4e3, 0.0), (1e5, 2e-4), (1e6, 1e-3), (3e7, 0.03)])
def test_the_friction_factor_solves_colebrooks_equation(re, rough):
    f = pressure.friction(re, rough)
    assert 1 / math.sqrt(f) == pytest.approx(-2 * math.log10(rough / 3.7 + 2.51 / (re * math.sqrt(f))), rel=1e-9)
    assert pressurecheck.friction(re, rough) == pytest.approx(f, rel=1e-6)


def test_slow_flow_is_laminar():
    assert pressure.friction(1000, 0.01) == pytest.approx(0.064)


def straight(**flow):
    p = Plant()
    p.pipe("p", **{"from": {"at_mm": [0, 0, 1000], "facing": "-x"}, "to": {"at_mm": [10000, 0, 1000], "facing": "+x"}}, flow={**WATER, **flow})
    return p


def rows(p, folder):
    pipework.finish(p.ifc)
    pipework.write_pressures(p.ifc, folder / "pressure_drop.csv")
    with open(folder / "pressure_drop.csv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_ten_metres_of_straight_pipe_by_hand(tmp_path):
    (row,) = rows(straight(m3_h=50, roughness_mm=0.045), tmp_path)
    bore = (114.3 - 2 * 3.6) / 1000
    v = 50 / 3600 / (math.pi / 4 * bore ** 2)
    assert float(row["Velocity_m_s"]) == pytest.approx(v, abs=0.001) and float(row["Fittings_bar"]) == 0 and float(row["Height_bar"]) == 0
    haaland = (-1.8 * math.log10((0.045e-3 / bore / 3.7) ** 1.11 + 6.9 / (998 * v * bore / 1e-3))) ** -2
    assert float(row["Total_bar"]) == pytest.approx(haaland * 10 / bore * 998 * v * v / 2 / 1e5, rel=0.02)


def asked(flow, *valves, name="P"):
    return {"name": name, "flow": flow, "valves": {v["name"]: v.get("kv") for v in valves}}


def check(p, folder, *lines):
    return pressurecheck.check(p.ifc, folder / "pressure_drop.csv", list(lines), fine)[0]


def random_plant(seed):
    rng = np.random.default_rng(seed)
    f = line(rng)[0]
    f.pop("gauges", None)
    for v in f.get("valves", []):
        v["kind"] = str(rng.choice(["ball", "gate", "globe", "check"]))
        if rng.random() < 0.4:
            v["kv"] = float(rng.uniform(40, 400))
    flow = {"m3_h": float(rng.choice([0.05, rng.uniform(5, 90)])), "density_kg_m3": float(rng.uniform(700, 1300)), "viscosity_mpa_s": float(rng.uniform(0.3, 60)),
            "roughness_mm": float(rng.choice([0.0015, 0.045, 0.26]))}
    p = Plant()
    p.pipe("p", **f, flow=flow)
    return p, asked(flow, *f.get("valves", []))


@pytest.mark.parametrize("seed", range(900, 914))
def test_random_lines_agree_with_the_solids(tmp_path, seed):
    p, want = random_plant(seed)
    (row,) = rows(p, tmp_path)
    assert check(p, tmp_path, want) == []
    for key in ("Total_bar", "Velocity_m_s", "Fittings_bar", "Height_bar", "Pipe_m"):  # and one changed number is seen
        text = (tmp_path / "pressure_drop.csv").read_text(encoding="utf-8")
        with open(tmp_path / "pressure_drop.csv", "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, list(row))
            w.writeheader()
            w.writerow({**row, key: f"{float(row[key]) * 1.05 + 0.02:.5f}"})
        assert check(p, tmp_path, want), key
        (tmp_path / "pressure_drop.csv").write_text(text, encoding="utf-8", newline="")


def branched(way):
    p = Plant()
    p.equipment("tank", (0, 0, 1000), od=219.1, bore=206.5)
    main, side = {"m3_h": 60, **WATER}, {"m3_h": 12, **WATER}
    p.pipe("a", **{"from": {"on": "$tank", "facing": "+x", "reducer": "concentric"}, "via": [{"x_mm": 6000}, {"z_mm": 3000}], "to": {"at_mm": [6000, 3000, 3000], "facing": "+y"}}, flow=main)
    here, there = {"on": "$a", "near_mm": [2000, 0, 1000], "facing": "+y"}, {"at_mm": [2000, 2500, 1000], "facing": "+y"}
    p.pipe("b", **{"size": "DN50", "from": here if way == "out" else there, "to": there if way == "out" else here}, flow=side)
    return p, asked(main, name="A"), asked(side, name="B")


@pytest.mark.parametrize("way, after", [("out", 48), ("in", 72)])
def test_what_a_branch_takes_or_brings_changes_the_flow_after_it(tmp_path, way, after):
    p, a, b = branched(way)
    got = {r["Line"]: r for r in rows(p, tmp_path)}
    assert float(got["A"]["Flow_out_m3_h"]) == after and float(got["B"]["Flow_out_m3_h"]) == 12
    assert check(p, tmp_path, a, b) == []
    assert check(p, tmp_path, a, {**b, "flow": {**b["flow"], "m3_h": 20}})


def test_a_branch_without_a_flow_is_said_to_take_none(tmp_path):
    p = straight(m3_h=50)
    p.pipe("b", **{"size": "DN50", "from": {"on": "$p", "near_mm": [2000, 0, 1000], "facing": "+y"}, "to": {"at_mm": [2000, 2500, 1000], "facing": "+y"}})
    (row,) = rows(p, tmp_path)
    assert row["Note"] == "B counted as closed" and check(p, tmp_path, asked({"m3_h": 50, **WATER})) == []


def test_more_than_the_line_carries_cannot_leave_it(tmp_path):
    p = straight(m3_h=5)
    p.pipe("b", **{"size": "DN50", "from": {"on": "$p", "near_mm": [2000, 0, 1000], "facing": "+y"}, "to": {"at_mm": [2000, 2500, 1000], "facing": "+y"}}, flow={"m3_h": 9, **WATER})
    with pytest.raises(ValueError, match="P.*5.*B.*9"):
        rows(p, tmp_path)


@pytest.mark.parametrize("limit", [{"max_drop_bar": 0.001}, {"max_velocity_m_s": 0.5}])
def test_a_line_over_its_limit_is_a_problem(tmp_path, limit):
    p = straight(m3_h=50)
    rows(p, tmp_path)
    assert check(p, tmp_path, asked({"m3_h": 50, **WATER})) == [] and check(p, tmp_path, asked({"m3_h": 50, **WATER, **limit}))
