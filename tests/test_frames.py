"""Welded frames (document_type "welded_frame"): where each bar is cut, what is refused, and the cut list. The sizes are worked out by hand."""
import copy
import math

import pytest

from unified_3d_modeling_engine import framejob

TUBE = {"shape": "box", "width_mm": 50, "depth_mm": 50, "wall_mm": 3}


def bar(name, a, b, start="square", end="square", profile="tube", **more):
    return {"name": name, "profile": profile, "from_mm": list(a), "to_mm": list(b), "start": start, "end": end, **more}


def job(members, profiles=None, **more):
    return {"schema_version": 1, "job_id": "frame-r1", "document_type": "welded_frame", "units": "mm", "description": "A frame for the tests",
            "frame": {"name": "Frame", "material": {"name": "S235JRH", "density_kg_m3": 7850}}, "profiles": profiles or {"tube": TUBE},
            "members": members, "outputs": {"model": "frame.step"}, **more}


def ring(w=950, h=550, **more):
    """A rectangle of tubes, mitred at its four corners: 1000 x 600 outside."""
    at = [(0, 0, 0), (w, 0, 0), (w, h, 0), (0, h, 0)]
    names = ["Front", "Right", "Back", "Left"]
    return [bar(names[i], at[i], at[(i + 1) % 4], {"mitre": names[i - 1]}, {"mitre": names[(i + 1) % 4]}, **more) for i in range(4)]


def ready(members, *a, **k):
    out, problems = framejob.prepare(job(members, *a, **k))
    assert problems == []
    return out


def refused(members, *a, **k):
    return " / ".join(framejob.prepare(job(members, *a, **k))[1])


def pieces(out):
    return {p["mark"]: (p["qty"], round(p["length_mm"], 3), [round(d, 3) for d in p["cuts_deg"]]) for p in out["pieces"]}


def test_a_mitred_rectangle_is_cut_to_its_outside_lengths():
    assert pieces(ready(ring())) == {"1": (2, 1000, [45, 45]), "2": (2, 600, [45, 45])}


def test_a_metre_of_tube_weighs_what_the_table_says():
    """EN 10219: 50 x 50 x 3 weighs 4.25 kg/m. Its corners are round: 2T outside and T inside up to 6 mm of wall."""
    s = framejob.section(TUBE)
    assert s["area_mm2"] * 7.85e-3 == pytest.approx(4.25, abs=0.01)
    assert (s["corner"], framejob.section({**TUBE, "wall_mm": 8, "width_mm": 100, "depth_mm": 100})["corner"]) == (6, 20)


def test_a_bar_against_another_ends_on_its_face():
    out = ready([bar("Post", (0, 0, 0), (0, 0, 900)), bar("Rail", (0, 0, 400), (700, 0, 400), {"against": "Post"})])
    assert pieces(out)["2"] == (1, 675, [0, 0])
    rail = out["members"][1]
    assert rail["cuts"][0]["at"] == pytest.approx([25, 0, 400])


def test_the_face_is_the_one_the_bar_comes_out_of():
    """A flat post, 50 across x and 200 along y. A bar leaving at 0.6, 0.8 looks more along y, but comes out of the narrow post through its x face."""
    out = ready([bar("Post", (0, 0, 0), (0, 0, 900), profile="flat"), bar("Arm", (0, 0, 400), (600, 800, 400), {"against": "Post"})],
                {"tube": TUBE, "flat": {**TUBE, "depth_mm": 200}})
    assert out["members"][1]["cuts"][0]["at"] == pytest.approx([25, 100 / 3, 400])


def test_a_brace_is_cut_at_both_its_angles():
    """From post to rail at 45 degrees: 500 on the middle lines, less 25 mm of each at 45 degrees, plus half its own width on both ends."""
    out = ready([bar("Post", (0, 0, 0), (0, 0, 900)), bar("Foot", (0, 0, 0), (900, 0, 0), {"against": "Post"}),
                 bar("Brace", (0, 0, 500), (500, 0, 0), {"against": "Post"}, {"against": "Foot"})])
    assert pieces(out)["3"] == (1, pytest.approx(math.hypot(450, 450) + 50, abs=1e-3), [45, 45])


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_the_same_bar_the_other_way_round_is_the_same_piece(turn):
    out = ready([bar("A", (0, 0, 0), (800, 0, 0)), bar("B", (800, 300, 0), (0, 300, 0), turn_deg=turn)])
    assert pieces(out) == {"1": (2, 800, [0, 0])}


def test_left_and_right_hand_pieces_are_two_marks():
    """A square cut and a mitre on a flat bar: turned over it is the same piece. An angle iron isn't."""
    def pair(profile):
        out = []
        for i, y in enumerate((0, 1000)):
            way = 1 if i == 0 else -1
            out += [bar(f"Long {i}", (0, y, 0), (600, y, 0), "square", {"mitre": f"Short {i}"}, "p"),
                    bar(f"Short {i}", (600, y, 0), (600, y + 300 * way, 0), {"mitre": f"Long {i}"}, "square", "p")]
        return framejob.prepare(job(out, {"p": profile}))
    flat, problems = pair({"shape": "rectangle", "width_mm": 40, "depth_mm": 10})
    assert problems == [] and [p["qty"] for p in flat["pieces"]] == [2, 2]
    iron, problems = pair({"shape": "angle", "width_mm": 40, "depth_mm": 40, "wall_mm": 4})
    assert problems == [] and [p["qty"] for p in iron["pieces"]] == [1, 1, 1, 1]
    assert len({p["part"] for p in iron["pieces"]}) == 4


def test_plates_have_their_place_and_holes():
    out = ready(ring(), plates=[{"name": "Foot plate", "thickness_mm": 8, "at_mm": [0, 0, -25], "faces": "z-", "along": "x+",
                                 "outline_mm": [[-50, -50], [50, -50], [50, 50], [-50, 50]], "holes": [{"at_mm": [30, 30], "diameter_mm": 11}]}])
    p = out["plates"][0]
    assert p["area_mm2"] == pytest.approx(10000 - math.pi * 5.5**2)
    assert out["pieces"][-1]["mark"] == "3" and out["pieces"][-1]["size"] == "Plate 8 x 100 x 100"


def test_parameters_and_repeats_of_numbers():
    asked = job([bar("A", (0, 0, 0), (0, 0, 0))])
    asked["parameters"] = {"long": 750}
    asked["members"][0]["to_mm"] = [{"expr": "long*2"}, 0, 0]
    assert framejob.prepare(asked)[0]["pieces"][0]["length_mm"] == 1500


@pytest.mark.parametrize("members, said", [
    ([bar("A", (0, 0, 0), (0, 0, 0))], "A: it has no length"),
    ([bar("A", (0, 0, 0), (9, 0, 0)), bar("A", (0, 9, 0), (9, 9, 0))], "two items are called 'A'"),
    ([bar("A", (0, 0, 0), (500, 0, 0), profile="rail")], "A: there is no profile 'rail'"),
    ([bar("A", (0, 0, 0), (500, 0, 0), {"against": "B"})], "A: there is no member 'B'"),
    ([bar("A", (0, 0, 0), (500, 0, 0), {"mitre": "A"})], "A: it can't be cut against itself"),
    ([bar("A", (0, 0, 0), (500, 0, 0), end={"mitre": "B"}), bar("B", (520, 0, 0), (520, 500, 0), {"mitre": "A"})], "A: its end and B don't meet in one point"),
    ([bar("A", (0, 0, 0), (500, 0, 0), end={"mitre": "B"}), bar("B", (500, 0, 0), (500, 500, 0))], "A is mitred with B, and B isn't with A"),
    ([bar("A", (0, 0, 0), (500, 0, 0), end={"mitre": "B"}), bar("B", (500, 0, 0), (900, 0, 0), {"mitre": "A"})], "A and B are in one line"),
    ([bar("A", (0, 0, 0), (500, 0, 0), end={"mitre": "B"}), bar("B", (500, 0, 0), (0, 60, 0), {"mitre": "A"})], "A and B: the corner is too sharp to mitre"),
    ([bar("A", (0, 0, 0), (0, 0, 900)), bar("B", (0, 0, 100), (0, 0, 700), {"against": "A"})], "B runs along A"),
    ([bar("A", (0, 0, 0), (0, 0, 900)), bar("B", (60, 0, 100), (700, 0, 100), {"against": "A"})], "B: its start is 35.0 mm away from A"),
    ([bar("A", (0, 0, 0), (0, 0, 900)), bar("B", (0, 0, 100), (20, 0, 100), {"against": "A"})], "B: nothing is left of it"),
])
def test_what_cant_be_cut_is_refused(members, said):
    assert said in refused(members)


def test_a_mitre_needs_sections_that_meet():
    two = {"tube": TUBE, "big": {**TUBE, "depth_mm": 80}}
    a = [bar("A", (0, 0, 0), (500, 0, 0), end={"mitre": "B"}), bar("B", (500, 0, 0), (500, 500, 0), {"mitre": "A"}, profile="big")]
    assert "A and B: their sections don't meet in the mitre" in refused(a, two)


@pytest.mark.parametrize("profile, said", [
    ({**TUBE, "wall_mm": 25}, "leaves no hollow"), ({**TUBE, "corner_mm": 26}, "corner"), ({"shape": "box", "width_mm": 50, "wall_mm": 3}, "depth_mm"), ("IPE105", "nearest"),
])
def test_impossible_profiles_are_refused(profile, said):
    assert said in refused([bar("A", (0, 0, 0), (500, 0, 0))], {"tube": profile})


def test_the_side_of_an_i_beam_needs_a_notch_and_a_round_pipe_a_saddle():
    for profile, way, said in (("IPE100", (0, 700, 0), "notch"), ({"shape": "pipe", "diameter_mm": 48.3, "wall_mm": 3}, (0, 0, 700), "saddle")):
        a = [bar("A", (0, 0, 0), (900, 0, 0), profile="a"), bar("B", (400, 0, 0), (400, way[1], way[2]), {"against": "A"})]
        assert said in refused(a, {"tube": TUBE, "a": profile})


def test_a_bar_that_comes_out_at_a_round_corner_is_refused():
    """Its middle line leaves the post 1 mm from the edge, where the tube is already round: half of it would stand in the air."""
    said = refused([bar("Post", (0, 0, 0), (0, 0, 900)), bar("Arm", (0, 0, 400), (250, 240, 400), {"against": "Post"})])
    assert "Arm comes out of Post at its round corner" in said


def test_a_little_way_into_the_round_corner_is_no_harm():
    """A thick tube is round over most of its face: 2 mm into a corner of 20 the face lies 0.1 mm lower, and the bar still rests on the flat part."""
    thick = {"tube": TUBE, "thick": {"shape": "box", "width_mm": 60, "depth_mm": 60, "wall_mm": 8}}
    assert ready([bar("Post", (0, 0, 0), (0, 0, 900), profile="thick"), bar("Arm", (0, 12, 400), (400, 12, 400), {"against": "Post"})], thick)
    narrow = {**thick, "rod": {"shape": "circle", "diameter_mm": 3}}
    assert "round corner" in refused([bar("Post", (0, 0, 0), (0, 0, 900), profile="thick"), bar("Arm", (0, 12, 400), (400, 12, 400), {"against": "Post"}, profile="rod")], narrow)


def test_a_part_says_how_it_is_cut():
    assert [p["part"] for p in ready(ring())["pieces"]] == ["Box 50 x 50 x 3 x 1000, 45\u00b0/45\u00b0", "Box 50 x 50 x 3 x 600, 45\u00b0/45\u00b0"]


def test_nothing_the_caller_gave_is_changed():
    asked = job(ring())
    before = copy.deepcopy(asked)
    framejob.prepare(asked)
    assert asked == before
