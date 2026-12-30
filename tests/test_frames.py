"""blender/frames.py: steel frames worked out, against textbook answers. Plain numbers, no Blender."""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import frames  # noqa: E402
import framing  # noqa: E402

E, FY = 210000.0, 355.0


def member(name, a, b, profile="IPE300", **more):
    a, b = np.array(a, float), np.array(b, float)
    along = (b - a) / np.linalg.norm(b - a)
    side = np.array([0, 1.0, 0]) if abs(along[2]) > 0.99 else np.cross([0, 0, 1.0], along)
    side = side / np.linalg.norm(side)
    return {"name": name, "start": a, "length": float(np.linalg.norm(b - a)), "axes": np.stack([side, np.cross(along, side), along], 1),
            "section": framing.section(profile), "pinned": False, "supports": {}, "loads": [], **more}


def solve(members, joints=(), **more):
    return frames.solve(members, list(joints), {"e_mpa": E, "yield_mpa": FY, "density": 0.0, "factor": 1.0, "buckling": 1.0, **more})


def test_section_values_match_the_tables():
    p = frames.properties(framing.section("IPE300"))  # EN 10365 tables: 53.8 cm2, 8356 cm4, 604 cm4, 20.1 cm4
    assert (p["area"], p["strong"], p["weak"]) == (pytest.approx(5381, rel=2e-3), pytest.approx(83.56e6, rel=2e-3), pytest.approx(6.04e6, rel=3e-3))
    assert 0.7 * 20.1e4 < p["twist"] <= 20.1e4
    b = frames.properties(framing.section({"shape": "pipe", "diameter": 100, "wall": 10}))
    assert b["strong"] == pytest.approx(math.pi / 64 * (100**4 - 80**4)) and b["twist"] == pytest.approx(2 * b["strong"], rel=1e-6)


def test_a_simple_beam():
    L, w = 6000.0, 10.0  # N/mm = kN/m
    m = member("B", (0, 0, 0), (L, 0, 0), supports={"start": "pinned", "end": "sliding"}, loads=[{"per_mm": (0, 0, -w)}])
    (r,) = solve([m])["members"]
    assert r["moment_strong"] == pytest.approx(w * L * L / 8, rel=1e-6) and r["shear"] == pytest.approx(w * L / 2, rel=1e-6)
    assert r["deflection"] == pytest.approx(5 * w * L**4 / (384 * E * frames.properties(m["section"])["strong"]), rel=1e-4)


def test_a_beam_built_in_at_both_ends_with_a_load_off_its_middle():
    L, a, P = 5000.0, 1500.0, 20000.0
    b = L - a
    m = member("B", (0, 0, 0), (0, L, 0), supports={"start": "fixed", "end": "fixed"}, loads=[{"force": (0, 0, -P), "at": a}])
    out = solve([m])
    assert out["members"][0]["moment_strong"] == pytest.approx(P * a * b * b / L**2, rel=1e-6)
    assert sum(r["force"][2] for r in out["reactions"]) == pytest.approx(P)


def test_a_cantilever_is_measured_from_where_it_is_held():
    m = member("B", (0, 0, 0), (2000, 0, 0), supports={"start": "fixed"}, loads=[{"force": (0, 0, -1000), "at": 2000}])
    (r,) = solve([m])["members"]
    assert r["deflection"] == pytest.approx(1000 * 2000**3 / (3 * E * frames.properties(m["section"])["strong"]), rel=1e-6)


def test_its_own_weight_is_a_load():
    m = member("B", (0, 0, 0), (6000, 0, 0), supports={"start": "pinned", "end": "sliding"})
    out = solve([m], density=7850.0, factor=1.5)
    assert sum(r["force"][2] for r in out["reactions"]) == pytest.approx(1.5 * 6000 * frames.properties(m["section"])["area"] * 7850e-9 * 9.81, rel=1e-6)


def test_a_portal_with_pinned_feet():
    h, L, w = 4000.0, 8000.0, 15.0  # Kleinlogel: H = wL2 / (4h(2k+3)), k = (Ib/Ic)(h/L)
    sec = {"shape": "i", "depth": 300, "width": 300, "web": 10, "flange": 20, "radius": 0}
    cols = [member(f"C{i}", (x, 0, 0), (x, 0, h), sec, supports={"start": "pinned"}) for i, x in enumerate((0, L))]
    for c in cols:
        c["axes"] = np.array([[0, 1.0, 0], [-1.0, 0, 0], [0, 0, 1.0]]).T  # strong way in the frame's plane
    beam = member("B", (0, 0, h), (L, 0, h), sec, loads=[{"per_mm": (0, 0, -w)}])
    held = member("T", (0, 0, h), (0, 3000, h), "HEB300", supports={"end": "pinned"}, pinned=True)  # keeps it from falling over sideways
    out = solve([*cols, beam, held], [("C0", "B"), ("C1", "B"), ("C0", "T")])
    k = h / L
    assert out["members"][0]["moment_strong"] == pytest.approx(w * L * L / (4 * (2 * k + 3)), rel=0.01)


def test_a_beam_beside_a_column_bends_it_by_the_offset():
    col = member("C", (0, 0, 0), (0, 0, 3000), "HEB200", supports={"start": "fixed"})
    beam = member("B", (100, 0, 1500), (4100, 0, 1500), supports={"end": "pinned"}, pinned=True, loads=[{"per_mm": (0, 0, -10)}])
    out = solve([col, beam], [("C", "B")])
    assert max(out["members"][0]["moment_strong"], out["members"][0]["moment_weak"]) == pytest.approx(20000 * 100, rel=0.02)


def test_a_slender_column_may_carry_less_than_eulers_load():
    L = 6000.0
    sec = {"shape": "box", "width": 100, "depth": 100, "wall": 5}
    euler = math.pi**2 * E * frames.properties(framing.section(sec))["strong"] / L**2
    top = {"force": (0, 0, -euler), "at": L}
    (r,) = solve([member("C", (0, 0, 0), (0, 0, L), sec, supports={"start": "pinned", "end": "sliding"}, loads=[top])])["members"]
    assert 1.2 < r["use"] < 1.7 and "buckling" in r["governs"]
    (free,) = solve([member("C", (0, 0, 0), (0, 0, L), sec, supports={"start": "fixed"}, loads=[top])])["members"]
    assert free["use"] > 4  # its own Euler load is a quarter


def test_a_long_beam_without_side_support_may_tip_over():
    use = [solve([member("B", (0, 0, 0), (L, 0, 0), "IPE400", supports={"start": "pinned", "end": "sliding"}, loads=[{"per_mm": (0, 0, -1e9 / L**2)}])])["members"][0] for L in (1000.0, 12000.0)]
    assert use[0]["moment_strong"] == pytest.approx(use[1]["moment_strong"]) and use[1]["use"] > 2 * use[0]["use"]


@pytest.mark.parametrize("supports", [{}, {"start": "pinned"}])
def test_what_would_fall_down_is_said(supports):
    with pytest.raises(ValueError, match="B.*held"):
        solve([member("B", (0, 0, 0), (6000, 0, 0), supports=supports, loads=[{"per_mm": (0, 0, -1)}])])


@pytest.mark.parametrize("seed", range(20))
def test_members_are_joined_where_they_come_closest(seed):
    rng = np.random.default_rng(seed)
    a, b = (member(n, rng.uniform(-3000, 3000, 3), rng.uniform(-3000, 3000, 3)) for n in "AB")
    s, t = frames._nearest(a, b)
    points = [m["start"] + np.linspace(0, m["length"], 400)[:, None] * m["axes"][:, 2] for m in (a, b)]
    least = np.linalg.norm(points[0][:, None] - points[1][None], axis=2).min()
    assert np.linalg.norm(a["start"] + s * a["axes"][:, 2] - b["start"] - t * b["axes"][:, 2]) <= least + 1e-6
