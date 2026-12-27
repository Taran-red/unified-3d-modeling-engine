"""The layout of a pipe rack (blender/racks.py), plain numbers: x along the rack from its first frame, y across it from its first line of columns, z from its foot."""
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import framing  # noqa: E402
import racks  # noqa: E402

RACK = {"width": 6000, "bays": [6000, 6000, 6000], "levels": [4500, 6000], "column": framing.section("HEB240"), "beam": framing.section("HEA240"),
        "stringer": framing.section("HEA160"), "brace": framing.section({"shape": "pipe", "diameter": 88.9, "wall": 4})}


def of(rack, kind):
    return [p for p in rack["parts"] if p["kind"] == kind]


def test_every_part_is_there():
    r = racks.layout(**RACK)
    assert r["frames"] == [0, 6000, 12000, 18000]
    count = Counter(p["kind"] for p in r["parts"])
    assert count["column"] == count["base_plate"] == 8 and count["beam"] == 8 and count["stringer"] == 12 and count["between"] == 6
    assert {p["bay"] for p in of(r, "brace")} == {2} and {p["line"] for p in of(r, "brace")} == {1, 2}  # the middle bay unless told otherwise


def test_beams_run_between_the_columns_and_stringers_between_the_webs():
    r = racks.layout(**RACK)
    b, s, m = of(r, "beam")[0], of(r, "stringer")[0], of(r, "between")[0]
    assert (b["start"], b["end"], b["top"]) == ([0, 120], [0, 5880], 4500)
    assert (s["start"], s["end"], s["top"]) == ([5, 0], [5995, 0], 4500)  # half of the column's 10 mm web
    assert (m["start"], m["end"], m["top"]) == ([3000, 80], [3000, 5920], 4500)  # from flange tip to flange tip of the stringers
    c = of(r, "column")[0]
    assert (c["at"], c["base"], c["height"]) == ([0, 0], 25, 5975)


def test_what_is_free_under_it():
    assert racks.layout(**RACK)["under"] == 4500 - 230  # an HEA240 is 230 deep


def test_more_or_fewer_beams_between_and_other_braces():
    r = racks.layout(**{**RACK, "between": 2, "braced": [1, 3]})
    assert sorted({p["start"][0] for p in of(r, "between")}) == [2000, 4000, 8000, 10000, 14000, 16000] and {p["bay"] for p in of(r, "brace")} == {1, 3}
    assert not of(racks.layout(**{**RACK, "between": 0, "braced": []}), "between") and not of(racks.layout(**{**RACK, "braced": []}), "brace")


@pytest.mark.parametrize("change,words", [
    ({"levels": []}, "level"), ({"levels": [6000, 4500]}, "from the lowest"), ({"levels": [4500, 4700]}, "apart"), ({"levels": [300]}, "too low"), ({"width": 400}, "wide"),
    ({"bays": []}, "bay"), ({"bays": [500]}, "bay 1"), ({"braced": [4]}, "no bay 4"), ({"between": -1}, "between"), ({"stringer": framing.section("HEA300")}, "stringer"),
    ({"column": framing.section({"shape": "box", "width": 200, "depth": 200, "wall": 8})}, "I section")])
def test_what_cant_be_built_is_refused(change, words):
    with pytest.raises(ValueError, match=words):
        racks.layout(**{**RACK, **change})


def test_lines_lie_side_by_side_with_room_for_their_flanges():
    at = racks.lanes([(114.3, 220), (60.3, 165), (168.3, 285)], room=5760)
    # half the first pipe's flange from the column, then the bigger of flange to pipe either way, 25 mm more each time, rounded up to 10 mm
    assert at == [140, 140 + 170, 140 + 170 + 200]
    assert racks.lanes([(114.3, 220)], room=5760, first=1000) == [1000] and racks.lanes([(114.3, 220)] * 2, room=5760, spacing=300) == [140, 440]


def test_lines_that_dont_fit_are_refused():
    with pytest.raises(ValueError, match="room for"):
        racks.lanes([(323.9, 460)] * 20, room=5760)
    with pytest.raises(ValueError, match="193 mm"):
        racks.lanes([(114.3, 220)] * 2, room=5760, spacing=150)
