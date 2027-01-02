"""Names of pipes and valves on elevations and sections: what a view shows of them (pipeviews.py), where the names go, and the verifier's
own picture of the view (pipeplancheck.py). Plain geometry, no Blender. A view looks down its third axis: right, up, towards the viewer."""
import math
import random
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
pytest.importorskip("shapely")
import pipecheck as pc  # noqa: E402
import pipeplan as pp  # noqa: E402
import pipeplancheck as pk  # noqa: E402
import pipeviews as pv  # noqa: E402
from pipemesh import tube  # noqa: E402

PIPE = tube((0, 1000, -2000), (1, 0, 0), 4000, 114.3, 107.1)  # across the view, 2 m behind its plane
END_ON = tube((500, 2000, -3000), (0, 0, 1), 1000, 114.3, 107.1)
at50 = lambda q: np.array([100 + q[0] / 50, 80 - q[1] / 50])  # noqa: E731


def box(x0, y0, z0, x1, y1, z1):
    v = np.array([(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], float)
    return v, np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])


def line(mesh, straight=True):
    return {"guid": "a", "text": "P-1 DN100", "parts": [(*mesh, straight)], "ids": ["pipe"], "valves": []}


def shown(mesh, *others, hi=0.0, straight=True):
    blockers = pv.Blockers([("pipe", *mesh), *((f"other {i}", *o) for i, o in enumerate(others))])
    return pv.places(line(mesh, straight), blockers, at50, hi)


# ---- what a view shows

def test_a_pipe_in_plain_view_can_be_named_all_along():
    (a, b, half), = shown(PIPE)["straights"]
    assert {round(a[0]), round(b[0])} == {100, 180} and half == pytest.approx(1.143, abs=0.02)


def test_only_what_shows_beside_a_tank_can_be_named():
    got = sorted(sorted((a[0], b[0])) for a, b, _ in shown(PIPE, box(1000, 0, -1000, 2500, 2000, -500))["straights"])
    assert np.allclose(got, [(100, 120), (150, 180)], atol=0.6)


def test_a_pipe_behind_a_wall_has_no_place_for_a_name():
    assert shown(PIPE, box(-500, 0, -1000, 5000, 3000, -800)) == {"straights": [], "spots": []}


def test_what_a_section_cuts_away_hides_nothing():
    wall = box(-500, 0, 800, 5000, 3000, 1000)
    assert len(shown(PIPE, wall)["straights"]) == 1
    assert shown(PIPE, wall, hi=np.inf) == {"straights": [], "spots": []}, "an elevation cuts nothing away"


def test_a_pipe_in_front_of_the_section_isn_t_there():
    assert shown((PIPE[0] + (0, 0, 4000), PIPE[1])) == {"straights": [], "spots": []}


def test_a_pipe_that_the_section_cuts_lengthwise_shows():
    assert len(shown((PIPE[0] + (0, 0, 2000), PIPE[1]))["straights"]) == 1


def test_a_pipe_seen_on_its_end_is_a_spot():
    got = shown(END_ON)
    (at, half), = got["spots"]
    assert np.allclose(at, (110, 40), atol=0.1) and not got["straights"]


def test_a_line_of_which_only_a_bend_shows_can_be_named_there():
    got = shown(PIPE, box(300, 0, -1000, 5000, 3000, -800), straight=False)
    (at, _), = got["spots"]
    assert 100 <= at[0] <= 106


def test_a_valve_s_place_is_what_shows_of_it():
    valve = box(0, 0, -2000, 300, 300, -1800)
    see = lambda *others: pv.box_of("v", valve, pv.Blockers([("v", *valve), *others]), at50, 0.0)  # noqa: E731
    box_, on = see()
    assert np.allclose(box_, (100, 74, 106, 80), atol=0.01) and 100 <= on[0] <= 106 and 74 <= on[1] <= 80
    assert see(("wall", *box(-100, -100, -1000, 400, 400, -900))) is None


def finer(mesh, times):
    """The same surface in 4 ** times as many triangles."""
    verts, faces = mesh
    tri = np.asarray(verts, float)[np.asarray(faces)]
    for _ in range(times):
        a, b, c = tri.transpose(1, 0, 2)
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        tri = np.concatenate([np.stack(t, 1) for t in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))])
    return tri.reshape(-1, 3), np.arange(3 * len(tri)).reshape(-1, 3)


def together(*meshes):
    verts, faces, n = [], [], 0
    for v, f in meshes:
        verts.append(np.asarray(v, float))
        faces.append(np.asarray(f) + n)
        n += len(v)
    return np.concatenate(verts), np.concatenate(faces)


def test_small_hidden_parts_with_many_triangles_don_t_outweigh_what_shows():
    girder, wheel = box(0, 0, -2000, 19000, 900, -1500), finer(box(0, -300, -2000, 200, -100, -1800), 3)
    other = (wheel[0] + (18800, 0, 0), wheel[1])
    beams = [(f"beam {x}", *box(x - 50, -400, -1000, x + 250, -50, -900)) for x in (0, 18800)]
    crane = together(girder, wheel, other)
    got = pv.box_of("c", crane, pv.Blockers([("c", *crane), *beams]), at50, math.inf)
    assert got is not None
    (x0, y0), (x1, y1) = at50((0, 900, 0)), at50((19000, 0, 0))
    assert np.allclose(got[0], (x0, y0, x1, y1), atol=0.06 * (x1 - x0))


@pytest.mark.parametrize("seed", range(25))
def test_how_much_shows_doesn_t_depend_on_the_triangles(seed):
    r = random.Random(6100 + seed)
    wide, high, split = r.uniform(1000, 9000), r.uniform(300, 3000), r.uniform(0.2, 0.8)
    left, right = box(0, 0, -2000, wide * split, high, -1500), box(wide * split, 0, -2000, wide, high, -1500)
    shows = r.choice([r.uniform(0.02, 0.13), r.uniform(0.3, 0.95)])
    screen = [("screen", *box(wide * shows, -100, -1000, wide + 100, high + 100, -900))]
    for a, b in ((0, 0), (0, 4), (4, 0), (2, 3)):
        mesh = together(finer(left, a), finer(right, b))
        got = pv.box_of("m", mesh, pv.Blockers([("m", *mesh), *screen]), at50, math.inf)
        assert (got is not None) == (shows > 0.2), (shows, a, b)
        if got:
            assert got[0][2] - got[0][0] == pytest.approx(wide * shows / 50, rel=0.12)


# ---- where a valve's name goes

def valve(name, x0, y0, x1, y1):
    return {"text": name, "line": "a", "straights": [], "spots": [], "boxes": [(x0, y0, x1, y1)]}


def test_a_valve_s_name_stands_right_beside_it_and_level():
    got, = pp.place([valve("V-1", 40, 40, 46, 44)], [], [], [])
    assert got["leader"] is None and got["way"] == pytest.approx((1, 0))
    dx = max(40 - got["at"][0], got["at"][0] - 46, 0) - pp.wide("V-1") / 2
    dy = max(40 - got["at"][1], got["at"][1] - 44, 0) - pp.HIGH
    assert max(dx, dy) == pytest.approx(pp.GAP, abs=0.8)


@pytest.mark.parametrize("name", ["V-1", "FV-201-1", "FV-201-1-BYPASS"])
def test_the_middle_of_a_long_name_stays_near_its_valve_or_a_line_points_at_it(name):
    box, wall = (40, 40, 43, 44), [(0, 46.2), (90, 46.2), (90, 60), (0, 60)]  # no room under it, nor right over it
    got, = pp.place([valve(name, *box)], [], [], [wall, [(0, 30), (90, 30), (90, 38.4), (0, 38.4)]])
    (x, y), (x0, y0, x1, y1) = got["at"], box
    assert got["leader"] or math.hypot(max(x0 - x, x - x1, 0), max(y0 - y, y - y1, 0)) <= 4.5


def test_the_name_of_a_short_pipe_stays_near_it():
    stub = {"text": "FV-201 bypass DN80", "guid": "b", "straights": [((40, 40), (43, 40), 0.5)], "spots": []}
    got, = pp.place([stub], [], [], [[(43.5, 20), (90, 20), (90, 60), (43.5, 60)]])  # the only room is to its left
    assert got["leader"] or 40 - got["at"][0] <= 4.5


def test_a_pipe_s_name_isn_t_put_under_a_valve_of_another_line():
    pipe = {"text": "P-2 DN80", "guid": "p2", "straights": [((40, 40), (56, 40), 0.5)], "spots": []}
    theirs = {**valve("FV-1", 45, 37, 51, 43), "line": "p1"}  # it stands behind the pipe and shows above and below it
    got = pp.place([pipe, theirs], [], [], [])[0]
    x, y = got["at"]
    assert got["leader"] or math.hypot(max(45 - x, x - 51, 0), max(37 - y, y - 43, 0)) > abs(y - 40) - 0.5
    own = pp.place([pipe, {**theirs, "line": "p2"}], [], [], [])[0]  # its own valve is no matter
    assert abs(own["at"][0] - 48) < 3


def test_the_names_of_two_valves_on_a_riser_can_t_be_mixed_up():
    boxes = [(40, 40, 46, 44), (40, 45.5, 46, 49.5)]
    got = pp.place([valve(f"V-{i}", *b) for i, b in enumerate(boxes)], [], [((43, 0), (43, 40)), ((43, 49.5), (43, 90))], [])
    away = lambda at, b: np.hypot(max(b[0] - at[0], at[0] - b[2], 0), max(b[1] - at[1], at[1] - b[3], 0))  # noqa: E731
    for i, t in enumerate(got):
        assert t["leader"] or away(t["at"], boxes[i]) + 0.2 < away(t["at"], boxes[1 - i])


# ---- the check's own picture

def picture(*others, hi=0.0):
    return pk.sight({"pipe": PIPE, **{f"other {i}": o for i, o in enumerate(others)}}, at50, hi)


def test_the_check_sees_what_is_in_front():
    whole, part = picture(), picture(box(1000, 0, -1000, 2500, 2000, -500))
    assert np.allclose(np.concatenate([whole["pipe"].min((0, 1)), whole["pipe"].max((0, 1))]), (100, 58.86, 180, 61.14), atol=0.2)
    assert pk.area(part["pipe"]) == pytest.approx(pk.area(whole["pipe"]) * 50 / 80, rel=0.02)
    assert "pipe" not in picture(box(-500, 0, -1000, 5000, 3000, -800))
    assert "pipe" in picture(box(-500, 0, 800, 5000, 3000, 1000)) and "pipe" not in picture(box(-500, 0, 800, 5000, 3000, 1000), hi=np.inf)


def said(text, x, y, leader=None):
    return {"text": text, "box": (np.array([x, y], float), 6.0, 0.8, np.array([1.0, 0.0])), "points_at": None if leader is None else np.array(leader, float)}


def wrong(found, *others):
    seen = picture(*others)
    return " ".join(pk.label_problems(found, {"a": {"text": "P-1 DN100", "seen": seen.get("pipe"), "wanted": "pipe" in seen}}, None, None, None, []))


def test_the_check_of_names_in_a_view():
    tank = box(1000, 0, -1000, 2500, 2000, -500)
    assert wrong([said("P-1 DN100", 140, 57)]) == "" and wrong([said("P-1 DN100", 165, 57)], tank) == ""
    assert "no label at P-1" in wrong([])
    assert "beside nothing" in wrong([said("P-1 DN100", 135, 57)], tank), "it stands where the tank hides the pipe"
    assert "beside nothing" in wrong([said("P-1 DN100", 140, 57)], box(-500, 0, -1000, 5000, 3000, -800))
    assert "no label" not in wrong([], box(-500, 0, -1000, 5000, 3000, -800))


def test_a_valve_s_name_isn_t_written_on_a_pipe():
    circle = [(43 + 12 * np.cos(a), 42 + 12 * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 60)]  # a tank under the valve
    pipe = {"text": "P-1 DN50", "guid": "a", "straights": [((0, 42), (90, 42), 0.6)], "spots": []}
    lines = [*zip(circle, circle[1:]), ((0, 41.4), (90, 41.4)), ((0, 42.6), (90, 42.6))]
    _, got = pp.place([pipe, valve("V-1", 30, 41, 33, 43)], [], lines, [])
    assert abs(got["at"][1] - 42) >= 0.6 + pp.HIGH


def test_the_name_of_a_short_stub_keeps_off_the_wall_it_comes_out_of():
    stub = {"text": "P-1 DN50", "straights": [((40, 42), (44, 42), 0.6)], "spots": []}
    wall = [((44, 0), (44, 90))]
    got, = pp.place([stub], [], wall, [])
    assert got["leader"] is None and got["at"][0] + pp.wide("P-1 DN50") / 2 <= 44.4


def test_a_line_glimpsed_through_a_gap_has_no_name():
    left, right = box(-500, 0, -1000, 950, 3000, -800), box(1050, 0, -1000, 5000, 3000, -800)  # a gap of 2 mm of paper
    assert shown(PIPE, left, right) == {"straights": [], "spots": []}
    assert shown(PIPE, left, right, straight=False) == {"straights": [], "spots": []}


def test_the_dot_of_a_name_lands_inside_its_pipe_not_on_the_edge_another_shows_behind():
    behind = tube((500, 0, -5000), (0, 1, 0), 4000, 114.3, 107.1)
    bend = box(450, 1950, -3300, 550, 2050, -3010)  # what the line goes on with, seen down its bore
    seen = pk.sight({"end on": (np.vstack([END_ON[0], bend[0]]), np.vstack([END_ON[1], bend[1] + len(END_ON[0])])), "behind": behind}, at50, 0.0)
    runs = {k: {"text": t, "seen": seen[k], "wanted": False} for k, t in (("end on", "P-1 DN100"), ("behind", "P-2 DN100"))}
    for turn in np.radians(np.arange(0, 360, 30)):  # whichever side the words stand on
        far = np.array([110, 40]) + 9 * np.array([np.cos(turn), np.sin(turn)])
        keep = [[(x - 1, y - 1), (x + 1, y - 1), (x + 1, y + 1), (x - 1, y + 1)] for x, y in
                (np.array([110, 40]) + 6 * np.array([np.cos(t), np.sin(t)]) for t in np.radians(np.arange(0, 360, 30))) if np.hypot(x - far[0], y - far[1]) > 4]
        got, = pp.place([{"text": "P-1 DN100", **shown(END_ON)}], [], [], keep)
        if got and got["leader"]:
            assert np.linalg.norm(np.subtract(got["leader"][1], (110, 40))) < 0.9 * 1.143
            assert pk.label_problems([said("P-1 DN100", *got["at"], leader=got["leader"][1])], runs, None, None, None, []) == []


def test_a_thick_pipe_behind_a_narrow_gap_is_named_as_the_check_wants():
    thick = tube((0, 1000, -2000), (1, 0, 0), 4000, 168.3, 160.0)
    walls = box(-500, 0, -1000, 950, 3000, -800), box(1050, 0, -1000, 5000, 3000, -800)
    seen = pk.sight({"pipe": thick, "left": walls[0], "right": walls[1]}, at50, 0.0)["pipe"]
    assert np.ptp(seen.reshape(-1, 2), axis=0).max() >= 3, "the check asks for a name here"
    got = shown(thick, *walls)
    assert got["straights"] or got["spots"]


# ---- pipes side by side on a rack, seen from the side: one stands in front of the other, so only a strip of each shows

at100 = lambda q: np.array([100 + q[0] / 100, 80 - q[1] / 100])  # noqa: E731
RACKED = {"P-104 DN100": tube((0, 57.2, -1000), (1, 0, 0), 9000, 114.3, 107.1), "P-102 DN150": tube((0, 84.2, -1500), (1, 0, 0), 9000, 168.3, 159),
          "P-101 DN200": tube((0, 109.6, -2000), (1, 0, 0), 9000, 219.1, 210)}


def racked(at, meshes=None):
    meshes = meshes or RACKED
    blockers = pv.Blockers([(k, *m) for k, m in meshes.items()])
    return {k: pv.places({"guid": k, "text": k, "parts": [(*m, True)], "ids": [k], "valves": []}, blockers, at, np.inf) for k, m in meshes.items()}


def test_a_strip_too_thin_to_point_at_has_no_name_but_is_known():
    got = racked(at100)
    assert len(got["P-104 DN100"]["straights"]) == 1 and "slivers" not in got["P-104 DN100"]
    for k, strip in (("P-102 DN150", 0.54), ("P-101 DN200", 0.51)):
        assert not got[k]["straights"] and not got[k]["spots"]
        (a, b, half), = got[k]["slivers"]
        assert 2 * half == pytest.approx(strip, abs=0.1) and abs(b[0] - a[0]) > 85


def test_a_strip_wide_enough_is_named_where_it_shows():
    got = racked(lambda q: at100(np.asarray(q, float) * 4))["P-101 DN200"]  # 1:25: 2 mm of it stand above the others
    (a, b, half), = got["straights"]
    assert 2 * half == pytest.approx(2.03, abs=0.3) and a[1] == pytest.approx(80 - 4 * 1.937, abs=0.2)


def test_a_thin_pipe_in_plain_view_keeps_its_name():
    got = racked(at100, {"P-105 DN50": tube((0, 30, 0), (1, 0, 0), 9000, 60.3, 54), **RACKED})
    assert len(got["P-105 DN50"]["straights"]) == 1 and not got["P-104 DN100"]["straights"]


def test_beside_strips_of_other_pipes_a_name_has_a_line_to_its_own():
    got = racked(at100)
    runs = [{"text": k, "guid": k, **v} for k, v in got.items()]
    solids = [[((100, 80), (190, 80)), ((100, 82.4), (190, 82.4))]]  # the steel beam below them
    placed = pp.place(runs, solids, [], [[(100, 80.1), (190, 80.1), (190, 90), (100, 90)]])  # and no room for words under it
    assert [bool(t) for t in placed] == [True, False, False] and placed[0]["leader"]
    y = placed[0]["leader"][1][1]
    assert 80 - 1.143 < y < 80


def test_the_height_of_a_pipe_isn_t_written_beside_the_strip_of_another():
    runs = [{"text": f"CL {i}", "guid": k, **v} for i, (k, v) in enumerate(racked(at100).items())]
    placed, left_out = pp.heights(runs, [], [], [], [[(100, 80.1), (190, 80.1), (190, 90), (100, 90)]])
    (one,) = placed
    assert one["text"] == "CL 0" and one["leader"] and not left_out


def test_a_line_that_ends_in_the_mouth_of_a_pipe_means_that_pipe():
    end = tube((600, 84, -1000), (0, 0, 1), 900, 168.3, 164.1)  # its wall is thinner on paper than a pixel of the check's picture
    run = {"text": "P-102 DN150", "guid": "a", **racked(at100, {"P-102 DN150": end})["P-102 DN150"]}
    (t,) = pp.place([run], [], [], [])
    other = tube((600, 84, -5000), (0, 0, 1), 900, 60.3, 54)  # seen down the bore of the first
    parts = {"a": pk.closed_mouths(end, pc.mouths(*end)), "b": pk.closed_mouths(other, pc.mouths(*other))}
    seen = pk.sight(parts, at100, np.inf)
    runs = {k: {"text": x, "seen": seen.get(k), "wanted": k == "a"} for k, x in (("a", "P-102 DN150"), ("b", "P-105 DN50"))}
    assert "b" not in seen
    assert pk.label_problems([said("P-102 DN150", *t["at"], leader=t["leader"][1])], runs, None, None, None, []) == []


def test_a_strip_on_either_side_of_a_thinner_pipe_is_known():
    thin = tube((0, 57.2, 0), (1, 0, 0), 9000, 60.3, 54)
    got = racked(at100, {"P-113 DN50": thin, "P-111 DN100": RACKED["P-104 DN100"]})
    assert not got["P-111 DN100"]["straights"]
    (a, b, half), = got["P-111 DN100"]["slivers"]
    assert half == pytest.approx(0.57, abs=0.02) and a[1] == pytest.approx(80 - 0.572, abs=0.02)
    runs = [{"text": k, "guid": k, **v} for k, v in got.items()]
    placed = pp.place(runs, [], [], [])
    assert placed[0]["leader"] and not placed[1]


def test_a_line_of_which_a_bend_and_a_stub_show_together_is_named():
    up, bend = tube((0, 0, -1000), (0, 1, 0), 180, 114.3, 107.1), box(-57, 180, -1057, 57, 400, -943)
    ln = {"guid": "a", "text": "P-111 DN100", "ids": ["up", "bend"], "valves": [], "parts": [(*up, False), (*bend, False)]}
    cover = box(-200, 350, 0, 200, 500, 10)
    blockers = pv.Blockers([("up", *up), ("bend", *bend), ("cover", *cover), ("low", *box(-200, -100, 0, 200, 20, 10))])
    got = pv.places(ln, blockers, at100, np.inf)
    assert len(got["spots"]) == 1


def test_the_check_wants_a_name_only_where_a_pipe_can_be_told_apart():
    def wants(at, meshes):
        seen = pk.sight(meshes, at, np.inf)
        return {k: pk.told_apart([seen.get(k)], [m], at, np.inf) for k, m in meshes.items()}
    small = {"P-105 DN50": tube((0, 30, 0), (1, 0, 0), 9000, 60.3, 54), **RACKED}
    got = wants(at100, RACKED)
    assert got["P-104 DN100"] > 85 and got["P-102 DN150"] == got["P-101 DN200"] == 0
    got = wants(at100, small)
    assert got["P-105 DN50"] > 85 and got["P-104 DN100"] == 0
    assert wants(lambda q: at100(np.asarray(q, float) * 4), RACKED)["P-101 DN200"] > 300


def test_a_short_riser_that_shows_with_its_bend_is_named_on_the_riser():
    up, bend = tube((0, 0, -1000), (0, 1, 0), 230, 114.3, 107.1), box(-57, 230, -1057, 57, 440, -943)
    ln = {"guid": "a", "text": "P-111 DN100", "ids": ["up", "bend"], "valves": [], "parts": [(*up, True), (*bend, False)]}
    blockers = pv.Blockers([("up", *up), ("bend", *bend), ("pipe in front", *box(-200, 350, 0, 200, 410, 10)), ("low", *box(-200, -100, 0, 200, 60, 10))])
    (at, half), = pv.places(ln, blockers, at100, np.inf)["spots"]
    assert at == pytest.approx((100, 80 - 1.45), abs=0.2) and half == pytest.approx(0.57, abs=0.02)


def test_one_height_beside_two_pipes_of_that_height_belongs_to_the_one_that_needs_it():
    behind, front = tube((0, 57.2, -900), (1, 0, 0), 9000, 114.3, 107.1), tube((0, 57.2, 0), (1, 0, 0), 9000, 60.3, 54)
    seen = pk.sight({"behind": behind, "front": front}, at100, np.inf)
    runs = {k: {"text": "CL 5450", "seen": seen[k], "wanted": k == "front"} for k in ("behind", "front")}
    dot = at100((4000, 57.2 + 30))
    assert pk.label_problems([said("CL 5450", 140, 70, leader=dot)], runs, None, None, None, []) == []
    runs["front"]["text"] = "CL 5451"
    assert len(pk.label_problems([said("CL 5452", 140, 70, leader=dot)], runs, None, None, None, [])) == 2


def test_what_hides_a_pipe_is_found_quickly_among_many_finely_meshed_parts():  # 0.4 s for one call before whole parts were left out first
    v, f = tube((0, 0, 0), (0, 0, 1), 900, 500, 400)
    parts = [(str(n), v + (n % 40 * 1000.0, n // 40 * 1000.0, 0), f) for n in range(1600)]
    blockers = pv.Blockers(parts)
    points = np.array([(x, 225.0, -500.0) for x in np.linspace(-400, 400, 41)])
    start = time.perf_counter()
    for _ in range(50):
        got = blockers.hidden(points, {"1"}, np.inf)
    assert time.perf_counter() - start < 3
    assert got.tolist() == [abs(x) < np.sqrt(250**2 - 225**2) for x in points[:, 0]]
    assert not blockers.hidden(points, {"0"}, np.inf).any()
