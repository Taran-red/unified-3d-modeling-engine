"""The skin of a steel hall worked out from its sizes (blender/cladding.py): plain numbers, no IFC."""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import cladding  # noqa: E402
import halls  # noqa: E402
from framing import section  # noqa: E402

COLUMN, RAFTER = section("HEA400"), section("IPE450")
BAR = section({"shape": "box", "width": 80, "depth": 200, "wall": 4})
T, C = math.tan(math.radians(6)), math.cos(math.radians(6))


def hall(**changes):
    return halls.layout(**{"span": 24000, "bays": [6000] * 5, "eaves": 7000, "pitch": 6, "column": COLUMN, "rafter": RAFTER, "eaves_beam": section("HEA160"),
                           "brace": section({"shape": "pipe", "diameter": 114.3, "wall": 5}), **changes})


def made(of=None, **changes):
    return cladding.layout(of or hall(), **{"purlin": BAR, "rail": BAR, "post": section("IPE300"), "roof": 100, "wall": 80, **changes})


def kinds(c, kind):
    return [p for p in c["parts"] if p["kind"] == kind]


def rows(c, wall):
    return sorted({round(p["from"][2], 3) for p in kinds(c, "rail") if p["wall"] == wall})


def test_purlins_lie_on_the_rafters_square_to_the_slope_and_no_further_apart_than_asked():
    c = made(purlin_spacing=1500)
    left = sorted({(round(p["from"][1], 4), round(p["from"][2], 4)) for p in kinds(c, "purlin") if p["slope"] == "1 left"})
    apart = [math.dist(a, b) for a, b in zip(left, left[1:])]
    assert max(apart) <= 1500 and max(apart) - min(apart) < 0.01 and max(apart) > 1200
    for y, z in left:  # the middle of its top is its depth above the plane of the steel, measured square to it
        assert (z - (7000 + (y + 195) * T)) * C == pytest.approx(200)
    assert kinds(c, "purlin")[0]["up"] == pytest.approx([0, -math.sin(math.radians(6)), C])


def test_a_purlin_spans_one_bay_and_the_outer_ones_reach_the_gable_panels():
    c = made()
    ends = sorted({(p["from"][0], p["to"][0]) for p in kinds(c, "purlin")})
    assert ends == [(-150 - 200, 6000), (6000, 12000), (12000, 18000), (18000, 24000), (24000, 30000 + 150 + 200)]


def test_rails_stand_on_the_outside_of_the_columns():
    c = made(rail_spacing=1800)
    first = [p for p in kinds(c, "rail") if p["wall"] == "first_line"]
    assert {p["from"][1] for p in first} == {-195 - 200} and first[0]["up"] == [0, -1, 0]
    assert {p["from"][1] for p in kinds(c, "rail") if p["wall"] == "last_line"} == {24000 + 195 + 200}
    heights = rows(c, "first_line")
    assert heights[0] < 200 and max(b - a for a, b in zip(heights, heights[1:])) <= 1800


def test_the_gable_rails_stay_under_the_purlins():
    c = made()
    gable = [p for p in kinds(c, "rail") if p["wall"] == "start"]
    assert {p["from"][0] for p in gable} == {-150 - 200} and max(p["from"][2] for p in gable) > 7000
    for p in gable:
        for y in (p["from"][1], p["to"][1]):
            assert p["from"][2] + 40 <= 7000 + (min(y, 24000 - y) + 195) * T + 1e-6


def test_gable_posts_stand_under_the_end_rafters():
    c = made(post_spacing=6000)
    posts = [p for p in kinds(c, "post") if p["wall"] == "start"]
    assert [p["at"][1] for p in posts] == [6000, 12000, 18000] and {p["at"][0] for p in posts} == {-150 + 150}
    assert posts[0]["height"] == pytest.approx(7000 + (6000 - 75 + 195) * T - 450 / C)
    apex = 1200  # the haunch at the ridge comes down as far as the rafter's underside does there
    assert posts[1]["height"] == pytest.approx(7000 + (12000 - apex + 195) * T - 450 / C)


def test_a_post_in_a_haunch_is_shorter():
    c = made(post_spacing=2000)
    p = kinds(c, "post")[0]
    under = lambda y: 7000 + (y + 195) * T - 450 / C  # noqa: E731
    deep = 480 - 225 / C
    assert p["at"][1] == 2000 and p["height"] == pytest.approx(under(1925) - deep * (1 - (1925 - 195) / 2400), abs=0.5)


def test_the_panels_close_the_hall_all_round():
    c = made()
    walls = {w["wall"]: w for w in c["walls"]}
    assert list(walls) == ["first_line", "last_line", "start", "end"]
    a, g = walls["first_line"], walls["start"]
    assert a["origin"] == [-150 - 200 - 80, -195 - 200 - 80] and a["turn"] == 0 and max(u for u, _ in a["outline"]) == 30000 + 2 * 430
    assert g["origin"] == [-350, -395] and g["turn"] == 90 and max(u for u, _ in g["outline"]) == 24000 + 2 * 395
    under = lambda y: 7000 + (y + 195) * T + 200 / C  # the roof panel's underside  # noqa: E731
    assert max(z for _, z in a["outline"]) == pytest.approx(under(-475))
    assert max(z for _, z in g["outline"]) == pytest.approx(under(12000)) and [z for u, z in g["outline"] if u == 0] == pytest.approx([0, under(-395)])
    r = c["roof"][0]
    assert r["slope"] == "1 left" and r["vertical"] == pytest.approx(100 / C) and min(p[1] for p in r["outline"]) == -475
    assert min(r["z"]) == pytest.approx(under(-475)) and max(r["z"]) == pytest.approx(under(12000))


def test_two_spans_meet_in_a_valley():
    c = made(hall(spans=2))
    assert [r["slope"] for r in c["roof"]] == ["1 left", "1 right", "2 left", "2 right"]
    assert max(p[1] for p in c["roof"][1]["outline"]) == 24000 == min(p[1] for p in c["roof"][2]["outline"])
    top = [z for u, z in c["walls"][2]["outline"] if abs(u - 24395) < 1e-6]
    assert top == pytest.approx([7000 + 195 * T + 200 / C])
    near = [p for p in kinds(c, "purlin") if abs(p["from"][1] - 24000) < 400]
    assert len({p["slope"] for p in near}) == 2
    low = [p for p in kinds(c, "rail") if p["wall"] == "start" and p["from"][2] > 7020]
    assert low and not any(p["from"][1] < 24000 < p["to"][1] for p in low)


DOOR = {"wall": "first_line", "name": "Gate", "offset": 7000, "width": 4000, "height": 4500, "sill": 0}


def boxes(c, wall):
    """Every rail and trimmer of a long wall as (x0, x1, z0, z1)."""
    out = []
    for p in c["parts"]:
        if p.get("wall") == wall and p["kind"] != "post":
            (x0, _, z0), (x1, _, z1) = p["from"], p["to"]
            out.append((x0 - 40, x1 + 40, z0, z1) if x0 == x1 else (x0, x1, z0 - 40, z0 + 40))
    return out


def test_a_door_is_framed_and_the_rails_stop_at_its_frame():
    c = made(openings=[DOOR])
    frame = kinds(c, "jamb") + kinds(c, "head")
    assert len(kinds(c, "jamb")) == 2 and len(kinds(c, "head")) == 1 and not kinds(c, "sill")
    assert sorted(p["from"][0] for p in kinds(c, "jamb")) == [6960, 11040] and {p["from"][2] for p in kinds(c, "jamb")} == {0}
    assert kinds(c, "head")[0]["from"] == [7000, -395, 4540] and min(abs(frame[0]["to"][2] - z + 40) for z in rows(c, "last_line")) < 0.01
    all_ = boxes(c, "first_line")
    assert not any(x1 > 7000 + 1e-6 and x0 < 11000 - 1e-6 and z0 < 4500 - 1e-6 for x0, x1, z0, z1 in all_)
    for i, a in enumerate(all_):
        for b in all_[i + 1:]:
            assert min(a[1], b[1]) - max(a[0], b[0]) < 1e-6 or min(a[3], b[3]) - max(a[2], b[2]) < 1e-6, (a, b)


def test_a_window_gets_a_sill_and_the_rails_under_it_run_through():
    c = made(openings=[{"wall": "first_line", "name": "Window", "offset": 12500, "width": 5000, "height": 1000, "sill": 2400}])
    assert len(kinds(c, "sill")) == 1 and kinds(c, "sill")[0]["from"] == [12500, -395, 2360]
    assert min(p["from"][2] for p in kinds(c, "jamb")) > 0
    assert any(p["from"][2] < 2000 and p["from"][0] == 12000 and p["to"][0] == 18000 for p in kinds(c, "rail") if p["wall"] == "first_line")


def test_where_an_opening_is_in_its_panel():
    c = made(openings=[DOOR, {**DOOR, "wall": "start", "name": "End gate", "offset": 7000}])
    assert c["openings"][0]["along"] == 7000 + 430 and c["openings"][1]["along"] == 7000 + 395


@pytest.mark.parametrize("change,said", [
    ({"offset": 1000}, "bay 1 is braced"), ({"offset": 5000, "width": 2000}, "column of frame 2"), ({"height": 7200}, "too high"), ({"offset": 29000}, "past the end"),
    ({"wall": "start", "offset": 5000}, "post"), ({"wall": "start", "offset": 200, "width": 3000, "height": 6960}, "too high"), ({"width": 0}, "positive"),
    ({"wall": "end", "offset": -400}, "past the end")])
def test_openings_that_dont_work_are_refused(change, said):
    with pytest.raises(ValueError, match=said):
        made(openings=[{**DOOR, **change}])


def test_a_window_may_run_in_front_of_a_column():
    assert made(openings=[{**DOOR, "sill": 2000, "height": 1500, "offset": 4000, "width": 8000}])["openings"]


def test_a_gate_goes_down_to_the_floor_through_the_plinth():
    c = made(base=600, openings=[DOOR])
    assert c["openings"][0]["door"] and c["openings"][0]["sill"] == 0 and {p["from"][2] for p in kinds(c, "jamb")} == {0}
    assert all(p["to"][0] <= 7000 - 80 or p["from"][0] >= 11000 + 80 for p in kinds(c, "rail") if p["wall"] == "first_line" and p["from"][2] < 4500)
    with pytest.raises(ValueError, match="column of frame 2"):
        made(base=600, openings=[{**DOOR, "offset": 5000, "width": 2000}])
    with pytest.raises(ValueError, match="below the floor"):
        made(openings=[{**DOOR, "sill": -100}])
    with pytest.raises(ValueError, match="above the panels"):
        made(base=3000, openings=[{**DOOR, "height": 2900}])


def test_openings_too_close_together_are_refused():
    with pytest.raises(ValueError, match="Gate.*Second|Second.*Gate"):
        made(openings=[DOOR, {**DOOR, "name": "Second", "offset": 11050, "width": 800}])


@pytest.mark.parametrize("change,said", [({"roof": 0}, "roof"), ({"wall": -5}, "wall"), ({"purlin_spacing": 100}, "300"), ({"rail_spacing": 0}, "300"), ({"base": 6950}, "base"),
                                         ({"overhang": -1}, "overhang"), ({"post": BAR}, "I section"), ({"purlin": section({"shape": "pipe", "diameter": 100, "wall": 5})}, "purlin")])
def test_sizes_that_cant_work_are_refused(change, said):
    with pytest.raises(ValueError, match=said):
        made(**change)


@pytest.mark.parametrize("pitch", [0, 20, 45])
def test_other_pitches(pitch):
    c = made(hall(pitch=pitch))
    assert kinds(c, "purlin") and kinds(c, "post") and all(p["height"] > 5000 for p in kinds(c, "post"))
