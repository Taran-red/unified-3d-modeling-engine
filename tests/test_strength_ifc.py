"""strength.csv from real columns and beams, and the check that proves it. Needs IfcOpenShell 0.9 like test_elements_ifc.py; skipped otherwise."""
import copy
import csv
import math
import re

import numpy as np
import pytest

from test_pipework_ifc import Plant, Resolver  # noqa: I001  (also puts blender/ on the path, and skips without IfcOpenShell 0.9)

import common  # noqa: E402
import elements  # noqa: E402
import strength  # noqa: E402
import strengthcheck  # noqa: E402


class Steel(Plant):
    def add(self, op, name, **f):
        return getattr(elements, op)(self.ifc, Resolver(self.ifc, {}, self.aliases), self.body, {"name": name, "container": "$g", "material": "S355", **f})


def portal(depth="IPE300"):
    p = Steel()
    for n, x in (("C1", 0), ("C2", 6000)):
        p.add("column", n, at_mm=[x, 0], height_mm=4000, profile="HEB200", rotation_z_deg=90)
    p.add("beam", "B1", start_mm=[100, 0], end_mm=[5900, 0], top_mm=4000, profile=depth)
    return p


CASE = {"name": "Snow", "joints": "rigid", "feet": "fixed", "yield_mpa": 355, "loads": [{"on": ["B1"], "kn_m": [0, 0, -12]}]}


def run(p, folder, *cases):
    state = strength.write(p.ifc, list(cases), folder)
    with open(folder / "strength.csv", encoding="utf-8", newline="") as fh:
        return state, {r["Member"]: r for r in csv.DictReader(fh)}


def check(p, folder, state, *cases):
    if not hasattr(p, "meshed"):
        p.meshed = common.Measured(0.2, 0.0005)  # each bar once, however often it is checked
    return strengthcheck.check(p.ifc, folder, list(cases), state, p.meshed)[0]


def test_a_portal_carries_its_load_to_its_feet(tmp_path):
    p = portal()
    state, got = run(p, tmp_path, CASE)
    with open(tmp_path / "support_loads.csv", encoding="utf-8", newline="") as fh:
        feet = list(csv.DictReader(fh))
    assert len(feet) == 2 and len(state[0]["meets"]) == 2
    weight = (2 * 4 * 0.00781 + 5.8 * 0.00538) * 7850 * 9.81 / 1000
    assert sum(float(f["Force_z_kN"]) for f in feet) == pytest.approx(1.5 * (12 * 5.8 + weight), rel=0.005)
    assert 0.1 < float(got["B1"]["Use"]) < 1 and check(p, tmp_path, state, CASE) == []


def test_a_limit_that_is_passed_is_a_problem(tmp_path):
    p, heavy = portal("IPE160"), {**CASE, "loads": [{"on": ["B*"], "kn_m": [0, 0, -40]}]}
    state, got = run(p, tmp_path, heavy)
    assert float(got["B1"]["Use"]) > 1 and any("B1" in x and "strength" in x for x in check(p, tmp_path, state, heavy))
    for more in ({"max_use": 0.05}, {"max_deflection_ratio": 5000}, {"max_move_mm": 0.01}):
        case = {**CASE, **more}
        q = portal()
        state, _ = run(q, tmp_path, case)
        assert check(q, tmp_path, state, case), more


def test_a_beam_under_a_deck_does_not_tip_over(tmp_path):
    p = portal("IPE300")
    free, held = CASE, {**CASE, "held_sideways": ["B1"]}
    _, one = run(p, tmp_path, free)
    state, two = run(p, tmp_path, held)
    assert float(two["B1"]["Use"]) < 0.9 * float(one["B1"]["Use"]) and check(p, tmp_path, state, held) == [] and check(p, tmp_path, state, free)


def test_a_rafter_with_plumb_ends_is_as_long_as_its_middle_line(tmp_path):
    p = Steel()
    p.add("beam", "R", start_mm=[0, 0], end_mm=[4000, 0], top_mm=3000, end_top_mm=4500, kind="rafter", profile="IPE200")
    case = {**CASE, "loads": [{"on": ["R"], "kn_m": [0, 0, -3]}], "supports": [{"on": ["R"], "end": "start", "kind": "pinned"}, {"on": ["R"], "end": "end", "kind": "fixed"}]}
    state, got = run(p, tmp_path, case)
    assert float(got["R"]["Length_mm"]) == pytest.approx(math.hypot(4000, 1500), abs=1) and check(p, tmp_path, state, case) == []


@pytest.mark.parametrize("change, says", [({"loads": [{"on": ["X"], "kn_m": [0, 0, -1]}]}, "X"), ({"feet": "none"}, "held"), ({"loads": [{"on": ["B1"], "kn": [0, 0, -1], "at_mm": 9000}]}, "9000"),
                                          ({"joints": "pinned", "feet": "pinned"}, "held")])
def test_what_cannot_be_worked_out_is_said(tmp_path, change, says):
    with pytest.raises(ValueError, match=f"Snow.*{says}"):
        run(portal(), tmp_path, {**CASE, **change})


SHAPES = ["IPE200", "IPE300", "HEA200", "HEB160", {"shape": "box", "width_mm": 160, "depth_mm": 160, "wall_mm": 8}, {"shape": "pipe", "diameter_mm": 168, "wall_mm": 8},
          {"shape": "rectangle", "width_mm": 80, "depth_mm": 160}]


def random_frame(seed):
    """Bays both ways, storeys, columns through, beams between them, braces, secondary beams and overhangs, all sorts of loads."""
    rng = np.random.default_rng(seed)
    p, pick = Steel(), lambda *a: a[int(rng.integers(len(a)))]
    xs, ys = np.cumsum([0, *rng.integers(3000, 7000, int(rng.integers(1, 3)))]).tolist(), np.cumsum([0, *rng.integers(3000, 6000, int(rng.integers(1, 3)))]).tolist()
    tops = np.cumsum(rng.integers(2800, 4500, int(rng.integers(1, 3)))).tolist()
    col, main = pick("HEB200", "HEB240", "HEA260", SHAPES[4]), pick("IPE200", "IPE240", "IPE300", "HEA200")
    half = {"HEB200": 100, "HEB240": 120, "HEA260": 130}.get(col, 80) if isinstance(col, str) else 80
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            p.add("column", f"C{i}{j}", at_mm=[x, y], height_mm=tops[-1], profile=col)
    for k, top in enumerate(tops):
        for j, y in enumerate(ys):
            for i, (a, b) in enumerate(zip(xs, xs[1:])):
                p.add("beam", f"X{k}{i}{j}", start_mm=[a + half, y], end_mm=[b - half, y], top_mm=top, profile=main)
        for i, x in enumerate(xs):
            for j, (a, b) in enumerate(zip(ys, ys[1:])):
                p.add("beam", f"Y{k}{i}{j}", start_mm=[x, a + half], end_mm=[x, b - half], top_mm=top, profile=main)
        if rng.random() < 0.6:
            x = (xs[0] + xs[1]) / 2
            p.add("beam", f"S{k}", start_mm=[x, ys[0] + 10], end_mm=[x, ys[1] - 10], top_mm=top, profile="IPE160")
    if rng.random() < 0.6:
        p.add("beam", "D", start_mm=[xs[0] + half, ys[0]], end_mm=[xs[1] - half, ys[0]], top_mm=300, end_top_mm=tops[0] - 350, kind="brace", profile=pick(SHAPES[4], SHAPES[5]))
    if rng.random() < 0.5:
        p.add("beam", "O", start_mm=[xs[-1] + half, ys[0]], end_mm=[xs[-1] + half + 1200, ys[0]], top_mm=tops[0], profile=main)
    loads = [{"on": ["X*"], "kn_m": [0, 0, -float(rng.uniform(2, 15))]}, {"on": ["Y0*"], "kn_m": [float(rng.uniform(-1, 1)), 0, -float(rng.uniform(1, 8))]},
             {"on": ["C00"], "kn": rng.uniform(-8, 8, 3).round(2).tolist(), "at_mm": float(rng.uniform(100, tops[-1]))}, {"on": ["Y000"], "kn": [0, 0, -9.0]}]
    case = {"name": "All", "joints": "rigid", "pinned": ["S*"] if any(e.Name[0] == "S" for e in p.ifc.by_type("IfcBeam")) and rng.random() < 0.5 else [], "feet": pick("pinned", "fixed"), "yield_mpa": pick(235, 355),
            "load_factor": pick(1.0, 1.5), "buckling_factor": pick(1.0, 2.0), "loads": loads, "max_use": 1e9}
    return p, case, rng


@pytest.mark.parametrize("seed", range(12))
def test_random_frames_are_proved_and_changed_numbers_found(tmp_path, seed):
    p, case, rng = random_frame(seed)
    state, got = run(p, tmp_path, case)
    assert check(p, tmp_path, state, case) == []
    file = tmp_path / str(rng.choice(["strength.csv", "strength.csv", "support_loads.csv"]))
    text = file.read_text(encoding="utf-8")
    table = list(csv.reader(text.splitlines()))
    numbers = [(r, c) for r in range(1, len(table)) for c in range(3, len(table[0])) if re.fullmatch(r"-?[\d.]+", table[r][c]) and abs(float(table[r][c])) > max(0.05, 0.2 * max(abs(float(t[c])) for t in table[1:] if t[c]))]  # not what is next to nothing
    for r, c in (numbers[int(k)] for k in rng.integers(len(numbers), size=3)):
        bad = copy.deepcopy(table)
        bad[r][c] = f"{float(bad[r][c]) * 1.12:.5f}"
        file.write_text("\n".join(",".join(x) for x in bad) + "\n", encoding="utf-8")
        assert check(p, tmp_path, state, case), (table[0][c], table[r])
    file.write_text(text, encoding="utf-8")
    other = copy.deepcopy(case)
    other["loads"][0]["kn_m"][2] *= 1.2
    assert check(p, tmp_path, state, other), "worked out for other loads"
    turned = copy.deepcopy(state)
    piece = turned[0]["members"][int(rng.integers(len(turned[0]["members"])))]["pieces"][0]
    piece["moves"][1][int(rng.integers(3))] += 0.2 * max(abs(v) for m in state[0]["members"] for q in m["pieces"] for e in q["moves"] for v in e[:3])
    assert check(p, tmp_path, turned, case), "its movements don't fit together"


def random_assembly(kind, seed):
    rng = np.random.default_rng(100 + seed)
    p, n = Steel(), lambda a, b: int(rng.integers(a, b))
    if kind == "hall":
        p.add("steel_hall", "H", at_mm=[0, 0], span_mm=n(12, 26) * 1000, bays_mm=[n(5, 7) * 1000] * n(2, 4), eaves_mm=n(5, 8) * 1000, pitch_deg=n(5, 15), column="HEB300", rafter="IPE400", eaves_beam="IPE180",
              brace={"shape": "pipe", "diameter_mm": 88.9, "wall_mm": 4}, direction_deg=[0, 30, 90][n(0, 3)])
        return p, {"members": ["H"], "loads": [{"on": ["*rafter*"], "kn_m": [0, 0, -float(rng.uniform(1, 8))]}]}
    p.add("pipe_rack", "R", at_mm=[0, 0], width_mm=n(4, 9) * 1000, bays_mm=[n(4, 7) * 1000] * n(2, 4), levels_mm=[4500, 6500][:n(1, 3)], column="HEB240", beam="IPE240", stringer="HEA160",
          brace={"shape": "pipe", "diameter_mm": 88.9, "wall_mm": 4})
    return p, {"loads": [{"on": ["*beam*"], "kn_m": [float(rng.uniform(-1, 1)), 0, -float(rng.uniform(1, 9))]}]}


@pytest.mark.parametrize("kind", ["hall", "rack"])
@pytest.mark.parametrize("seed", range(4))
def test_halls_and_racks_are_worked_out_whole(tmp_path, kind, seed):
    p, more = random_assembly(kind, seed)
    case = {**CASE, "max_use": 1e9, **more}
    state, got = run(p, tmp_path, case)
    haunches = {e.Name for e in p.ifc.by_type("IfcBuildingElement") if e.ObjectType == "HAUNCH"}
    problems, said = strengthcheck.check(p.ifc, tmp_path, [case], state, common.Measured(0.05, 0.0001))
    assert problems == [] and not haunches & set(got) and set(said["Snow"]["left_out"]) == haunches and bool(haunches) == (kind == "hall")


@pytest.mark.parametrize("gap, low, feet", [(200, 0, 3), (200, 700, 3), (199.9999999, 0, 3), (210, 0, 3), (210, -900, 3), (201, 1000, 3), (0, 4000, 2)])
def test_a_column_beside_another_keeps_its_own_foot(tmp_path, gap, low, feet):
    """Beside it, also when that one starts lower; but one on top of it stands on it."""
    p = portal()
    p.add("column", "C3", at_mm=[-gap, 0], base_mm=low, height_mm=3000, profile="HEB200", rotation_z_deg=90)
    state, _ = run(p, tmp_path, CASE)
    with open(tmp_path / "support_loads.csv", encoding="utf-8", newline="") as fh:
        assert len(list(csv.DictReader(fh))) == feet
    assert check(p, tmp_path, state, CASE) == []
