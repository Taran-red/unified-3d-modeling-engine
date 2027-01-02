"""The numbers behind ducts and cable trays (blender/ducting.py): the pieces along a list of points, which way up they lie, and where they hang. No Blender."""
import random
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import ducting as d  # noqa: E402

Z = np.array([0, 0, 1.0])


def run(points, width=400, height=200, radius=150, **more):
    return d.layout(points, width, height, radius, **more)


def kinds(r):
    return [p["kind"] for p in r["pieces"]]


def test_a_straight_duct_is_one_piece_lying_flat():
    r = run([[0, 0, 3000], [5000, 0, 3000]])
    (p,) = r["pieces"]
    assert p["kind"] == "straight" and np.allclose(p["start"], [0, 0, 3000]) and np.allclose(p["end"], [5000, 0, 3000])
    assert abs(p["across"] @ [0, 1, 0]) == pytest.approx(1) and abs(p["up"] @ Z) == pytest.approx(1)
    assert r["length"] == pytest.approx(5000)


def test_a_turn_on_plan_bends_round_its_width():
    r = run([[0, 0, 3000], [3000, 0, 3000], [3000, 3000, 3000]])
    assert kinds(r) == ["straight", "bend", "straight"]
    bend = r["pieces"][1]
    assert bend["radius"] == 150 + 200 and bend["angle"] == pytest.approx(90)  # to the middle: the inside radius and half the width
    assert np.allclose(r["pieces"][0]["end"], [2650, 0, 3000]) and np.allclose(r["pieces"][2]["start"], [3000, 350, 3000])
    assert np.allclose(bend["centre"], [2650, 350, 3000])
    assert r["length"] == pytest.approx(2650 * 2 + np.pi / 2 * 350)


def test_a_drop_bends_round_its_height():
    r = run([[0, 0, 3000], [3000, 0, 3000], [3000, 0, 500]])
    assert r["pieces"][1]["radius"] == 150 + 100
    assert abs(r["pieces"][2]["across"] @ [0, 1, 0]) == pytest.approx(1)


def test_points_on_one_line_make_one_piece():
    assert kinds(run([[0, 0, 0], [1000, 0, 0], [1000, 0, 0], [4000, 0, 0]])) == ["straight"]


@pytest.mark.parametrize("points,why", [
    ([[0, 0, 0]], "two points"),
    ([[0, 0, 0], [0, 0, 0]], "two points"),
    ([[0, 0, 0], [3000, 0, 0], [1000, 0, 0]], "turns back"),
    ([[0, 0, 0], [3000, 0, 0], [3000, 300, 0], [6000, 300, 0]], "bends need"),
    ([[0, 0, 3000], [3000, 0, 3000], [3000, 0, 500], [3000, 3000, 500]], "on its edge"),
    ([[0, 0, 3000], [3000, 0, 3000], [5000, 2000, 4000]], "sideways and up at once"),
])
def test_what_cannot_be_made_is_refused(points, why):
    with pytest.raises(ValueError, match=why):
        run(points)


def test_a_round_or_square_duct_has_no_edge_to_lie_on():
    points = [[0, 0, 3000], [3000, 0, 3000], [3000, 0, 500], [3000, 3000, 500]]
    assert len(run(points, 300, 300)["pieces"]) == 5


def test_a_square_duct_is_not_twisted_onto_its_corner_but_a_round_one_may_go_anywhere():
    points = [[0, 0, 3000], [3000, 0, 3000], [3000, 0, 500], [5000, 2000, 500]]
    with pytest.raises(ValueError, match="sideways and up at once"):
        run(points, 300, 300)
    assert len(run(points, 300, 300, round_=True)["pieces"]) == 5


def test_a_wide_bend_has_a_hanger_of_its_own():
    r = run([[0, 0, 3000], [6000, 0, 3000], [6000, 6000, 3000]], width=2000, spacing=1500, hang_from=4000)
    at = [h["along"] for h in r["hangers"]]
    assert max(np.diff(at)) <= 1500 + 1e-6
    (mid,) = [h for h in r["hangers"] if 0.1 < abs(h["way"][0]) < 0.9]
    assert np.allclose(mid["way"], [2 ** -0.5, 2 ** -0.5, 0]) and abs(mid["across"] @ mid["way"]) < 1e-9


def test_it_hangs_at_most_the_spacing_apart_and_close_to_its_ends():
    r = run([[0, 0, 3000], [9000, 0, 3000], [9000, 6000, 3000]], spacing=2500, hang_from=4000)
    at = [h["along"] for h in r["hangers"]]
    assert at[0] <= 600 and r["length"] - at[-1] <= 600 and max(np.diff(at)) <= 2500 + 1e-6
    assert all(h["rod"] == pytest.approx(4000 - 3000 + 100) for h in r["hangers"])  # from its underside


def test_nothing_hangs_on_a_drop_and_nothing_without_a_height_to_hang_from():
    r = run([[0, 0, 3000], [3000, 0, 3000], [3000, 0, 500]], spacing=2000, hang_from=4000)
    assert r["hangers"] and all(h["at"][2] == pytest.approx(3000) for h in r["hangers"])
    assert run([[0, 0, 3000], [3000, 0, 3000]])["hangers"] == []


def test_it_cannot_hang_from_below():
    with pytest.raises(ValueError, match="hang"):
        run([[0, 0, 3000], [3000, 0, 3000]], spacing=2000, hang_from=3050)


@pytest.mark.parametrize("seed", range(40))
def test_random_routes_join_up(seed):
    """Level legs with drops between them: every piece starts where the one before ends, in the same direction and the same way up."""
    r = random.Random(4100 + seed)
    w, h, rad = r.choice([200, 400, 800]), r.choice([100, 200, 400]), r.choice([50, 150, 300])
    p, way = np.array([0.0, 0, 5000]), r.uniform(0, 2 * np.pi)
    points = [p.copy()]
    for _ in range(r.randrange(1, 5)):
        p = p + np.array([np.cos(way), np.sin(way), 0]) * r.uniform(2500, 7000)
        points.append(p.copy())
        if r.random() < 0.4:  # down and on the same way
            p = p - Z * r.uniform(2000, 2500)
            points.append(p.copy())
        else:
            way += r.choice([-1, 1]) * r.uniform(0.3, np.pi / 2)
    points.append(p + np.array([np.cos(way), np.sin(way), 0]) * 3000)
    got = d.layout(points, w, h, rad, spacing=2500, hang_from=9000)
    last = None
    for piece in got["pieces"]:
        a, b = d.ends(piece)
        if last:
            assert all(np.allclose(x, y, atol=1e-6) for x, y in zip(last, a))
        last = b
        for _, v, across, up in (a, b):
            assert v @ across == pytest.approx(0, abs=1e-9) and v @ up == pytest.approx(0, abs=1e-9) and across @ up == pytest.approx(0, abs=1e-9)
    assert np.allclose(d.ends(got["pieces"][0])[0][0], points[0]) and np.allclose(last[0], points[-1])
    assert max(abs(piece["across"] @ Z) for piece in got["pieces"]) < 1e-9, "never on its edge"
