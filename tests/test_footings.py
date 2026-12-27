"""What stands under a steel hall, worked out from its sizes (blender/footings.py): plain numbers, no IFC."""
import pytest

from test_cladding import hall, made  # noqa: I001

import footings

PAD, BEAM = {"size": [1800, 2400], "depth": 600}, {"width": 300, "depth": 500, "top": 0}


def under(of=None, skin=None, **changes):
    return footings.layout(of or hall(), **{"pad": PAD, "skin": skin, **changes})


def kinds(parts, kind):
    return [p for p in parts if p["kind"] == kind]


def test_a_pad_under_every_column():
    pads = kinds(under(top=-200), "pad")
    assert len(pads) == 12 and {tuple(p["at"]) for p in pads} == {(6000.0 * i, y) for i in range(6) for y in (0, 24000)}
    assert all(p["size"] == [1800, 2400] and p["top"] == -200 and p["depth"] == 600 for p in pads)
    assert pads[0]["of"] == "column 1.1" and pads[-1]["of"] == "column 6.2"


def test_and_under_every_gable_post_when_there_is_a_skin():
    pads = kinds(under(skin=made(), post_pad={"size": [1000, 1000], "depth": 500}), "pad")
    posts = [p for p in pads if p["of"].startswith("post")]
    assert len(pads) == 12 + 6 and {p["at"][1] for p in posts} == {6000, 12000, 18000} and all(p["size"] == [1000, 1000] and p["depth"] == 500 for p in posts)


def test_a_pedestal_stands_on_the_pad_and_ends_where_the_column_starts():
    p = under(top=0, pedestal={"size": [600, 700], "height": 800})[0]
    assert p["top"] == 0 and p["pedestal"] == {"size": [600, 700], "height": 800} and p["depth"] == 600


def test_ground_beams_run_from_pad_to_pad_all_round_with_their_outer_face_under_the_wall():
    beams = kinds(under(beam=BEAM), "beam")
    assert len(beams) == 2 * 5 + 2 * 1
    front = [b for b in beams if b["wall"] == "first_line"]
    assert [(b["from"][0], b["to"][0]) for b in front] == [(900 + 6000 * i, 5100 + 6000 * i) for i in range(5)]
    assert {b["from"][1] for b in front} == {-195 + 150} and all(b["top"] == 0 and b["depth"] == 500 for b in beams)
    with_skin = kinds(under(skin=made(), beam=BEAM), "beam")
    assert {b["from"][1] for b in with_skin if b["wall"] == "first_line"} == {-(195 + 200 + 80) + 150}
    assert len([b for b in with_skin if b["wall"] == "start"]) == 4


def test_a_beam_above_the_pad_ends_at_the_pedestal():
    beams = kinds(under(beam={"width": 300, "depth": 500, "top": 0}, pedestal={"size": [600, 700], "height": 800}), "beam")
    assert (beams[0]["from"][0], beams[0]["to"][0]) == (300, 5700)
    low = kinds(under(beam={"width": 300, "depth": 500, "top": -500}, pedestal={"size": [600, 700], "height": 800}), "beam")
    assert (low[0]["from"][0], low[0]["to"][0]) == (900, 5100), "one that reaches down beside the pad ends at the pad"


@pytest.mark.parametrize("change,said", [
    ({"pad": {"size": [390, 2400], "depth": 600}}, "narrower than the base plate"), ({"pad": {"size": [1800, 0], "depth": 600}}, "more than 0"),
    ({"pad": {"size": [6100, 2400], "depth": 600}}, "column 1.1 and column 2.1"), ({"pedestal": {"size": [300, 700], "height": 800}}, "narrower than the base plate"),
    ({"pedestal": {"size": [1900, 700], "height": 800}}, "wider than its pad"), ({"beam": {**BEAM, "depth": 0}}, "more than 0"), ({"beam": {**BEAM, "top": 800}}, "would pass over"),
    ({"beam": {**BEAM, "top": -2000}}, "would pass under"), ({"beam": BEAM, "pedestal": {"size": [600, 560], "height": 800}, "skin": True}, "would pass beside")])
def test_what_cant_be_built_is_refused(change, said):
    if change.get("skin"):
        change = {**change, "skin": made()}
    with pytest.raises(ValueError, match=said):
        under(**change)


def test_the_height_of_a_column_that_doesnt_reach_its_footing_is_refused():
    with pytest.raises(ValueError, match="above the hall's base"):
        under(top=50)
