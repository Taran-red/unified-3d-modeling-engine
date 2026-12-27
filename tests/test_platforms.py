"""Platforms and walkways (blender/platforms.py): where columns, beams, joists, deck, railings and ladders go. Plain numbers, no Blender."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import framing  # noqa: E402
import platforms  # noqa: E402

S = {"column": framing.section("HEB 140"), "beam": framing.section("IPE 160"), "joist": framing.section("IPE 120")}


def made(length=6000, width=3000, top=3000, **kw):
    return platforms.layout(length, width, top, **{**S, **kw})


def of(r, kind):
    return [p for p in r["parts"] if p["kind"] == kind]


def test_columns_stand_flush_with_the_deck_s_edge_no_further_apart_than_asked():
    r = made(length=9000, bay=4000)
    at = sorted({p["at"][0] for p in of(r, "column")})
    assert at == pytest.approx([70, 70 + 8860 / 3, 70 + 2 * 8860 / 3, 8930]) and {p["at"][1] for p in of(r, "column")} == {70, 2930}
    assert all(p["base"] == 20 and p["base"] + p["height"] == 3000 - 30 for p in of(r, "column"))


def test_the_steel_is_level_with_the_columns_and_carries_the_deck():
    r = made()
    assert {p["top"] for kind in ("beam", "edge", "joist") for p in of(r, kind)} == {2970}
    (deck,) = of(r, "deck")
    assert deck["size"] == [6000, 3000, 30] and deck["base"] == 2970


def test_joists_are_no_further_apart_than_the_deck_can_span():
    r = made(joists=1000)
    x = sorted([0, 6000, *(p["start"][0] for p in of(r, "joist")), *(p["start"][0] for p in of(r, "beam"))])
    assert max(b - a for a, b in zip(x, x[1:])) <= 1000


def test_a_mezzanine_has_rows_of_columns_no_further_apart_than_asked():
    r = made(length=18000, width=12000, span=5000)
    rows = sorted({p["at"][1] for p in of(r, "column")})
    assert rows == pytest.approx([70, 70 + 11860 / 3, 70 + 2 * 11860 / 3, 11930])
    joists = [p for p in of(r, "joist") if p["bay"] == 1 and p["number"] == 1]
    assert [p["field"] for p in joists] == [1, 2, 3] and all(p["end"][1] - p["start"][1] == pytest.approx(11860 / 3 - 82) for p in joists)
    assert {p["line"] for p in of(r, "edge")} == {1, 2, 3, 4} and {p["field"] for p in of(r, "beam")} == {1, 2, 3}


def test_a_railing_goes_all_round_with_a_knee_rail_and_a_toe_plate():
    r = made()
    runs = r["railings"]
    assert [q["side"] for q in runs] == ["left", "right", "start", "end"] and all(q["height"] == 1100 for q in runs)
    for q in runs:
        x = sorted({q["from"] + 26, *(p["at"] for p in q["posts"]), q["to"] - 26})  # the corner posts belong to the long sides
        assert max(b - a for a, b in zip(x, x[1:])) <= 1500
        rails = sorted((b["low"], b["high"]) for b in q["bars"])
        assert rails[0][0] == 0 and rails[0][1] >= 100 and rails[-1][1] == 1100
        assert max(b[0] - a[1] for a, b in zip(rails, rails[1:])) <= 480


def test_a_ladder_has_its_opening_and_reaches_past_the_deck():
    r = made(ladders=[{"side": "end", "at": 1500}])
    (lad,) = r["ladders"]
    steps = [b - a for a, b in zip([0, *lad["rungs"]], lad["rungs"])]
    assert max(steps) - min(steps) < 1e-6 and 250 <= steps[0] <= 300 and lad["rungs"][-1] == pytest.approx(3000)
    assert lad["top"] == 3000 + 1100 and lad["clear"] >= 410 and 610 <= lad["clear_above"] <= 760 and 180 <= lad["off"] <= 300
    ends = [q for q in r["railings"] if q["side"] == "end"]
    assert len(ends) == 2 and ends[1]["from"] - ends[0]["to"] == pytest.approx(lad["opening"])


def test_a_ladder_higher_than_three_metres_gets_a_cage():
    assert not made(ladders=[{"side": "end", "at": 1500}])["ladders"][0]["hoops"]
    lad = made(top=5000, ladders=[{"side": "end", "at": 1500}])["ladders"][0]
    assert 2200 <= lad["hoops"][0] <= 3000 and lad["hoops"][-1] >= 5000 + 1000
    assert max(b - a for a, b in zip(lad["hoops"], lad["hoops"][1:])) <= 1500
    assert not made(top=5000, ladders=[{"side": "end", "at": 1500, "cage": False}])["ladders"][0]["hoops"]


def test_an_opening_leaves_the_railing_out_for_a_stair():
    r = made(openings=[{"side": "left", "at": 1000, "width": 900}])
    left = [q for q in r["railings"] if q["side"] == "left"]
    assert [(q["from"], q["to"]) for q in left] == [(0, 550), (1450, 6000)]


def test_an_opening_at_a_corner_leaves_no_stump_of_railing():
    left = [q for q in made(openings=[{"side": "left", "at": 450, "width": 900}])["railings"] if q["side"] == "left"]
    assert [(q["from"], q["to"]) for q in left] == [(900, 6000)]


@pytest.mark.parametrize("change, says", [
    ({"width": 500}, "too narrow"),
    ({"width": 7000}, "longer of the two"),
    ({"span": 900}, "span_mm"),
    ({"top": 300}, "too low"),
    ({"top": 700, "ladders": [{"side": "end", "at": 1500}]}, "use a stair"),
    ({"openings": [{"side": "left", "at": 550, "width": 900}]}, "would be left"),
    ({"joist": framing.section("IPE 240")}, "deeper than the beam"),
    ({"openings": [{"side": "left", "at": 300, "width": 900}]}, "past the end"),
    ({"ladders": [{"side": "end", "at": 1500}], "openings": [{"side": "end", "at": 1800, "width": 900}]}, "overlap"),
    ({"ladders": [{"side": "north", "at": 1500}]}, "side"),
    ({"railing": 800}, "railing"),
])
def test_what_can_t_be_built_is_refused(change, says):
    with pytest.raises(ValueError, match=says):
        made(**change)


def test_a_hoop_goes_round_the_climber_and_its_straps_leave_no_wide_gap():
    line, straps = platforms.hoop(200, 700)
    x, y = [p[0] for p in line], [p[1] for p in line]
    assert (min(x), max(x)) == pytest.approx((-350, 350)) and max(y) == pytest.approx(900, abs=2) and line[0][1] == line[-1][1] == 200
    walk = [p for p in straps]
    assert len(walk) % 2 == 0 and max(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(walk, walk[1:])) <= 241
