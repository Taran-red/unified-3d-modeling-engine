"""The steel of a portal frame hall worked out from its sizes (blender/halls.py): plain numbers, no IFC."""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import halls  # noqa: E402
from framing import section  # noqa: E402

HALL = {"span": 24000, "bays": [6000] * 5, "eaves": 7000, "pitch": 6, "column": section("HEA400"), "rafter": section("IPE450"),
        "eaves_beam": section("HEA160"), "brace": section({"shape": "pipe", "diameter": 114.3, "wall": 5})}
T = math.tan(math.radians(6))


def made(**changes):
    return halls.layout(**{**HALL, **changes})


def kinds(h, kind):
    return [p for p in h["parts"] if p["kind"] == kind]


def test_a_single_span_has_the_parts_of_every_frame():
    h = made()
    assert h["frames"] == [0, 6000, 12000, 18000, 24000, 30000] and h["lines"] == [0, 24000]
    count = {k: len(kinds(h, k)) for k in ("column", "rafter", "eaves_haunch", "apex_haunch", "base_plate", "eaves_beam")}
    assert count == {"column": 12, "rafter": 12, "eaves_haunch": 12, "apex_haunch": 6, "base_plate": 12, "eaves_beam": 10}


def test_the_top_of_the_steel_is_at_the_eaves_height_on_the_outside():
    """The roof's plane passes through the outer top edge of the column; the ridge follows from half the width over the columns."""
    h = made()
    c, r = kinds(h, "column")[0], kinds(h, "rafter")[0]
    assert (c["base"], c["height"]) == (25, 6975)
    assert r["start"] == [0, 195] and r["top"] == pytest.approx(7000 + 390 * T)
    assert r["end"] == [0, 12000] and r["end_top"] == pytest.approx(7000 + 12195 * T) == pytest.approx(h["ridge"])


def test_the_two_rafters_of_a_frame_mirror_each_other():
    a, b = kinds(made(), "rafter")[:2]
    assert a["start"][1] + b["start"][1] == 24000 and a["end"] == b["end"] and (a["top"], a["end_top"]) == (b["top"], b["end_top"])


def test_a_haunch_is_a_tenth_of_the_span_long_and_reaches_two_hundredths_below_the_rafters_axis():
    h = kinds(made(), "eaves_haunch")[0]
    ys = [p[0] for p in h["web"] + h["flange"]]
    assert min(ys) == 195 and max(ys) == pytest.approx(195 + 2400)
    low, axis = min(p[1] for p in h["flange"]), 7000 + 390 * T - 225 / math.cos(math.radians(6))
    assert axis - low == pytest.approx(480)


def test_a_haunch_touches_the_rafters_underside_all_along():
    h = kinds(made(), "eaves_haunch")[0]
    under = lambda y: 7000 + (y + 195) * T - 450 / math.cos(math.radians(6))  # noqa: E731
    top = [p for p in h["web"] + h["flange"] if abs(p[1] - under(p[0])) < 1e-6]
    assert min(p[0] for p in top) == 195 and max(p[0] for p in top) == pytest.approx(2595)
    assert all(p[1] < under(p[0]) + 1e-6 for p in h["web"] + h["flange"])


def test_an_apex_haunch_is_level_underneath_and_left_out_where_the_roof_is_too_flat():
    a = kinds(made(), "apex_haunch")[0]
    assert len({round(z, 6) for _, z in a["flange"]}) == 2 and sum(p[0] for p in a["web"]) / 3 == pytest.approx(12000)
    assert not kinds(made(pitch=0), "apex_haunch")
    with pytest.raises(ValueError, match="apex"):
        made(pitch=1, apex_haunch=500)


def test_spans_side_by_side_share_the_columns_between_them():
    h = made(spans=3)
    assert h["lines"] == [0, 24000, 48000, 72000]
    assert len(kinds(h, "column")) == 24 and len(kinds(h, "rafter")) == 36 and len(kinds(h, "eaves_haunch")) == 36 and len(kinds(h, "eaves_beam")) == 20


def test_bracing_stands_in_the_end_bays_of_the_outer_lines_and_every_slope():
    h = made(spans=2)
    walls, roofs = kinds(h, "wall_brace"), kinds(h, "roof_brace")
    assert {p["bay"] for p in walls} == {p["bay"] for p in roofs} == {1, 5}
    assert {round(p["from"][1]) for p in walls} == {0, 48000}
    assert {p["slope"] for p in roofs} == {"1 left", "1 right", "2 left", "2 right"}
    assert {p["bay"] for p in kinds(made(braced=[3]), "wall_brace")} == {3} and not kinds(made(braced=[]), "roof_brace")


def test_a_brace_just_touches_the_webs_it_runs_between():
    """The outermost point of its round end stands on the web."""
    for p, web in [(p, 11) for p in kinds(made(), "wall_brace")] + [(p, 9.4) for p in kinds(made(), "roof_brace")]:
        run = [b - a for a, b in zip(p["from"], p["to"])]
        out = 114.3 / 2 * math.sqrt(1 - (run[0] / math.hypot(*run)) ** 2)
        x, ends = 6000 * (p["bay"] - 1), sorted((p["from"][0], p["to"][0]))
        assert ends[0] - out == pytest.approx(x + web / 2, abs=0.01) and ends[1] + out == pytest.approx(x + 6000 - web / 2, abs=0.01)


def test_braces_that_meet_at_a_web_keep_clear_of_each_other():
    zigzag = [p for p in kinds(made(eaves=13000), "wall_brace") if p["bay"] == 1 and p["from"][1] == 0]
    assert len(zigzag) == 2 and abs(zigzag[0]["to"][0] - zigzag[1]["from"][0]) < 200 and zigzag[1]["from"][2] - zigzag[0]["to"][2] > 114.3


def test_a_long_or_high_bay_gets_braces_of_about_45_degrees():
    assert len([p for p in kinds(made(), "wall_brace") if p["bay"] == 1]) == 2
    assert len([p for p in kinds(made(eaves=13000), "wall_brace") if p["bay"] == 1]) == 4


@pytest.mark.parametrize("change,said", [
    ({"span": 700}, "span"), ({"bays": []}, "bay"), ({"bays": [6000, 200]}, "bay 2"), ({"pitch": 50}, "pitch"), ({"pitch": -1}, "pitch"), ({"spans": 0}, "spans"),
    ({"eaves": 700}, "eaves"), ({"haunch_length": 12000}, "haunch"), ({"haunch_depth": 20}, "haunch"), ({"haunch_depth": 6500}, "haunch"),
    ({"eaves_beam": section("HEA400")}, "eaves beam"), ({"braced": [6]}, "bay 6"), ({"column": section({"shape": "box", "width": 300, "depth": 300, "wall": 10})}, "column"),
    ({"brace": section("HEA100")}, "brace"), ({"brace": section({"shape": "circle", "diameter": 400})}, "brace")])
def test_what_cannot_be_built_is_said(change, said):
    with pytest.raises(ValueError, match=said):
        made(**change)


def test_no_haunches_and_no_plates_when_the_job_wants_none():
    h = made(haunch_length=0, plate=0)
    assert not kinds(h, "eaves_haunch") and not kinds(h, "apex_haunch") and not kinds(h, "base_plate") and kinds(h, "column")[0]["base"] == 0
