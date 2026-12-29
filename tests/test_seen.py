"""Which edges of a model a view shows (blender/seen.py), on plain meshes and against a slow point-by-point answer worked out here."""
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import equipment  # noqa: E402
import seen  # noqa: E402

SOUTH = [[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]  # stands at y = 0 and looks along +y: x to the right, z up
DOWN = np.eye(4).tolist()  # cuts at z = 0 and looks down
PAGE = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def box(low, high, turn=0.0):
    lo, hi = np.array(low, float), np.array(high, float)
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float) * (hi - lo) + lo
    c, s, mid = np.cos(turn), np.sin(turn), (lo + hi) / 2
    v = (v - mid) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) + mid
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return v, np.array([t for a, b, c_, d in quads for t in ((a, b, c_), (a, c_, d))])


def tube(foot, radius, height, sides=48):
    a = np.arange(sides) * 2 * np.pi / sides
    ring = np.stack([foot[0] + radius * np.cos(a), foot[1] + radius * np.sin(a)], 1)
    v = np.concatenate([np.c_[ring, np.full(sides, foot[2])], np.c_[ring, np.full(sides, foot[2] + height)], [[*foot]], [[foot[0], foot[1], foot[2] + height]]])
    f = []
    for i in range(sides):
        j = (i + 1) % sides
        f += [(i, j, sides + j), (i, sides + j, sides + i), (2 * sides, j, i), (2 * sides + 1, sides + i, sides + j)]
    return v, np.array(f)


def length(lines, where=lambda mid: True):
    return sum(np.linalg.norm(b - a) for a, b in lines if where((a + b) / 2))


def covered(point, lines, tol=0.02):
    a, d = lines[:, 0], lines[:, 1] - lines[:, 0]
    t = np.clip(((point - a) * d).sum(1) / np.maximum((d ** 2).sum(1), 1e-12), 0, 1)
    return (np.linalg.norm(a + t[:, None] * d - point, axis=1) < tol).any()


def test_a_box_shows_its_front():
    got = seen.lines([box((0, 100, 0), (1000, 500, 2000))], SOUTH, PAGE, 10)
    assert length(got) == pytest.approx(600, abs=0.1)  # 100 x 200 mm of paper, each side once although two edges lie behind each other
    assert np.allclose([got.min((0, 1)), got.max((0, 1))], [[0, -200], [100, 0]], atol=0.01)


def test_what_stands_behind_is_hidden_as_far_as_it_is_covered():
    near, far = box((0, 100, 0), (1000, 200, 1000)), box((500, 1000, 0), (2000, 1200, 500))
    got = seen.lines([near, far], SOUTH, PAGE, 10)
    assert length(got) == pytest.approx(400 + 100 + 100 + 50, abs=0.1)
    assert not covered(np.array([75.0, -50.0]), got) and covered(np.array([125.0, -50.0]), got)


def test_a_line_right_behind_the_seam_of_two_faces_stays_hidden():
    wall = [box((0, 100, 0), (1000, 200, 1000)), box((1000, 100, 0), (2000, 200, 1000))]
    post = box((1000, 900, 200), (1500, 950, 800))
    without, with_post = (length(seen.lines(parts, SOUTH, PAGE, 10)) for parts in (wall, [*wall, post]))
    assert with_post == pytest.approx(without, abs=0.01)
    slanted = box((0, 900, 0), (1000, 901, 1000))[0], np.array([[0, 5, 1], [0, 4, 5], [0, 5, 4]])  # edges along the diagonal of the first face
    assert length(seen.lines([*wall, slanted], SOUTH, PAGE, 10)) == pytest.approx(without, abs=0.01)


def test_a_round_part_has_an_outline_and_no_strips():
    got = seen.lines([tube((500, 1000, 0), 300, 1000)], SOUTH, PAGE, 10)
    upright = [q for q in got if abs(q[0][0] - q[1][0]) < 1e-6]
    assert sorted({round(float(q[0][0]), 2) for q in upright}) == [20.0, 80.0]
    down = seen.lines([tube((500, 1000, -1500), 300, 1000)], DOWN, PAGE, 10)
    assert length(down) == pytest.approx(2 * np.pi * 30, rel=0.01)


def test_a_round_part_that_bends_in_tiny_steps_has_an_outline_too():
    """Round a nozzle a tank's mesh bends by less than half a degree at a time, which is no flat face."""
    for sides in (48, 1440):
        lines = seen.lines([tube((500, 2000, 0), 400, 1000, sides)], SOUTH, PAGE, 100)
        assert length(lines, lambda m: abs(m[0] - 1) < 0.02) == pytest.approx(10, abs=0.05) and length(lines, lambda m: abs(m[0] - 9) < 0.02) == pytest.approx(10, abs=0.05)
        assert length(lines, lambda m: 1.05 < m[0] < 8.95 and -9.9 < m[1] < -0.1) == 0


def test_a_strip_seen_almost_edge_on_does_not_hide_the_outline_beside_it():
    """A tank's side round a nozzle is a fan of triangles: those next to the outline are nearly edge on, so a hair to the side they are much nearer."""
    a = np.radians(np.linspace(-90, 90, 361))
    rim = np.stack([500 + 600 * np.cos(a), 2000 + 600 * np.sin(a)], 1)
    v = np.concatenate([np.c_[rim, np.full(361, 0.0)], np.c_[rim, np.full(361, 340.0)]])
    fan = [t for i in range(360) if not 150 <= i < 210 for t in ((i, i + 1, 361 + i), (361 + i, i + 1, 362 + i))]
    fan += [(361 + i, 180, 362 + i) for i in range(150, 210)] + [(150, 180, 511), (180, 210, 571)]  # near the outline every strip ends in one point of it
    lines = seen.lines([(v, np.array(fan))], SOUTH, PAGE, 100)
    assert length(lines, lambda m: abs(m[0] - 11) < 0.003) == pytest.approx(3.4, abs=0.02)


def test_a_flat_face_seen_edge_on_gets_no_lines_of_its_own():
    v, f = box((0, 1000, 0), (1000, 2000, 1000))
    v = v + np.random.default_rng(3).uniform(-1e-7, 1e-7, v.shape)
    assert length(seen.lines([(v, f)], SOUTH, PAGE, 100)) == pytest.approx(40, abs=0.01)


def ramp(x0, x1, y0, y1, low, high):
    """A solid with an upright side at x0 that slopes from `high` there down to `low` at x1."""
    v = np.array([(x, y, z) for y in (y0, y1) for x, z in ((x0, low), (x1, low), (x0, high))], float)
    return v, np.array([(0, 1, 2), (3, 5, 4), (0, 3, 4), (0, 4, 1), (1, 4, 5), (1, 5, 2), (2, 5, 3), (2, 3, 0)])


def together(*parts):
    first = np.cumsum([0, *(len(v) for v, _ in parts)])
    return np.concatenate([v for v, _ in parts]), np.concatenate([f + n for n, (_, f) in zip(first, parts)])


def test_two_bodies_of_one_part_meet_in_a_line():
    """A couch's arm slopes down into its seat: no edge of either, and still a line one sees."""
    seat, arm = box((0, 0, -500), (2000, 1000, -300)), ramp(320, 680, 200, 800, -480, -120)
    got = seen.lines([(*together(seat, arm), seen.meets(*together(seat, arm)))], DOWN, PAGE, 10)
    joint = np.array([50.0, -50.0])  # the slope goes through the seat's top at x = 500
    assert covered(joint, got) and length(got, lambda m: abs(m[0] - 50) < 0.1) == pytest.approx(60, abs=0.1)
    assert not covered(np.array([68.0, -50.0]), got)  # under the seat
    assert not covered(joint, seen.lines([together(seat, arm)], DOWN, PAGE, 10))


def test_bodies_that_only_touch_have_no_line_of_their_own():
    for other in (box((500, 200, -300), (900, 800, -100)), box((3000, 0, -500), (4000, 100, 0)), box((2000, 0, -500), (3000, 1000, -300))):
        assert len(seen.meets(*together(box((0, 0, -500), (2000, 1000, -300)), other))) == 0
    assert len(seen.meets(*box((0, 0, 0), (1, 1, 1)))) == 0


def test_bodies_full_of_detail_meet_in_seconds():
    a, b = tube((0, 0, 0), 500, 1000, 3000), tube((300, 0, 100), 500, 700, 3000)
    start = time.time()
    got = seen.meets(*together(a, b))
    assert len(got) and time.time() - start < 20  # every pair compared one by one takes minutes


def test_only_what_is_beyond_the_plane_counts():
    before, cut, beyond = box((0, 0, 100), (900, 900, 500)), box((0, 2000, -1000), (1000, 3000, 1000)), box((200, 2200, -800), (400, 2400, -600))
    alone = box((3000, 0, -1000), (4000, 1000, -500))
    got = seen.lines([before, cut, beyond, alone], DOWN, PAGE, 10)
    inside = lambda m: 0.05 < m[0] < 99.95 and -299.95 < m[1] < -200.05  # noqa: E731
    assert length(got, inside) == 0, "what is in or under a part that is cut can't be seen"
    assert length(got, lambda m: m[0] < 95 and m[1] > -95) == 0, "what is before the plane isn't drawn"
    assert length(got, lambda m: m[0] > 250) == pytest.approx(400, abs=0.1)


def test_an_open_surface_hides_too():
    sheet = np.array([[0, 100, 0], [1000, 100, 0], [1000, 100, 1000], [0, 100, 1000]], float)
    for faces in ([[0, 1, 2], [0, 2, 3]], [[2, 1, 0], [3, 2, 0]]):
        got = seen.lines([(sheet, np.array(faces)), box((200, 500, 200), (800, 600, 800))], SOUTH, PAGE, 10)
        assert length(got) == pytest.approx(400, abs=0.1)


@pytest.mark.parametrize("seed", range(6))
def test_the_same_as_asking_point_by_point(seed):
    rng = np.random.default_rng(seed)
    parts = []
    for _ in range(14):
        low = rng.uniform((0, 200, 0), (3000, 3000, 1500))
        v, f = box(low, low + rng.uniform(100, 1200, 3), rng.uniform(0, 3))
        tip = np.linalg.qr(rng.normal(size=(3, 3)))[0]  # tipped over, or its back edges would lie on the lines of its front ones
        tip *= np.sign(np.linalg.det(tip))
        parts.append(((v - v.mean(0)) @ tip + v.mean(0) + (0, 900, 0), f))
    v, f = tube((0, 0, -450), 400, 900, 24)
    parts.append((v @ np.linalg.qr(rng.normal(size=(3, 3)))[0] + (1500, 2200, 700), f))  # may turn it inside out: that must not matter
    got = seen.lines(parts, SOUTH, PAGE, 10)
    tris = np.concatenate([v[f] for v, f in parts])
    a, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]

    def first_hit(x, z):  # how far along +y the first face is, straight ahead
        det = e1[:, 0] * e2[:, 2] - e1[:, 2] * e2[:, 0]
        ok = abs(det) > 1e-6
        dx, dz = x - a[ok, 0], z - a[ok, 2]
        s, t = (dx * e2[ok, 2] - dz * e2[ok, 0]) / det[ok], (e1[ok, 0] * dz - e1[ok, 2] * dx) / det[ok]
        inside = (s > 0) & (t > 0) & (s + t < 1)
        return (a[ok, 1] + s * e1[ok, 1] + t * e2[ok, 1])[inside].min(initial=np.inf)
    import equipment
    wrong = []
    for v, f in parts:
        ends, normals, soft = equipment.edges(v, f)
        side = normals @ np.array([0, -1.0, 0])
        real = ~soft | (side[:, 0] * side[:, 1] <= 0)
        for p, q in ends[real]:
            for t in rng.uniform(0.05, 0.95, 4):
                at = p + t * (q - p)
                near = [first_hit(at[0] + dx, at[2] + dz) for dx, dz in ((6, 0), (-6, 0), (0, 6), (0, -6), (4, 4), (-4, -4), (4, -4), (-4, 4))]
                flat = np.array([at[0] / 10, -at[2] / 10])
                if all(n < at[1] - 60 for n in near) and covered(flat, got, 0.001):
                    wrong.append(("shown though hidden", at.round(0)))
                if any(n > at[1] + 60 for n in near) and all(n > at[1] - 1 for n in near) and not covered(flat, got):
                    wrong.append(("missing", at.round(0)))
    assert not wrong[:5]


def test_a_house_full_of_detailed_furniture_takes_seconds():
    """Office chairs come with 24,000 faces each; the drawing engine never finishes a view with a few of them."""
    a, b = np.meshgrid(np.linspace(0, np.pi, 111), np.linspace(0, 2 * np.pi, 111), indexing="ij")
    r = 300 + 20 * np.sin(9 * a) * np.sin(11 * b)
    v = np.stack([r * np.sin(a) * np.cos(b), r * np.sin(a) * np.sin(b), r * np.cos(a)], -1).reshape(-1, 3)
    i = np.arange(110 * 111).reshape(110, 111)[:, :110].ravel()
    f = np.concatenate([np.stack([i, i + 111, i + 112], 1), np.stack([i, i + 112, i + 1], 1)])
    chairs = [(v + (900 * k, 2000 + 700 * m, 500), f) for k in range(4) for m in range(2)]
    start = time.time()
    open_view = seen.lines(chairs, SOUTH, PAGE, 100)
    behind = seen.lines([box((-1000, 100, -100), (5000, 300, 2500)), *chairs], SOUTH, PAGE, 100)
    assert len(open_view) > 100 and len(behind) == 4
    assert time.time() - start < 20


def test_a_cut_through_open_ground_hides_nothing():
    """The ground is a sheet without an inside: what stands on either side of the line where the plan cuts it stays on the drawing."""
    high = lambda x, y: (x, y, (x + abs(y) * 2 / 3 - 3000) / 3)  # noqa: E731  (a valley: the cut runs from the west to x = 3000 and back)
    corners = np.array([high(x, y) for y in (-9000, 0, 9000) for x in (-9000, 9000)], float)
    ground = (corners, np.array([(0, 1, 3), (0, 3, 2), (2, 3, 5), (2, 5, 4)]))
    seat = box((0, 500, -300), (1000, 1500, -100))
    on_it = lambda mid: -1 < mid[0] < 11 and -16 < mid[1] < -4  # noqa: E731
    assert length(seen.lines([seat], DOWN, PAGE, 100), on_it) == pytest.approx(40)
    assert length(seen.lines([seat, ground], DOWN, PAGE, 100), on_it) >= 40 - 1e-6


def test_a_cut_through_a_shell_without_a_bottom_still_hides_what_is_in_it():
    verts, faces = box((0, 0, -2000), (4000, 4000, 1000))
    low = verts[faces][:, :, 2].max(1) < -1999
    assert low.sum() == 2
    inner = box((1000, 1000, -1500), (2000, 2000, -500))
    assert length(seen.lines([inner, (verts, faces[~low])], DOWN, PAGE, 100), lambda m: 5 < m[0] < 35 and -35 < m[1] < -5) == 0


def test_a_section_steps_off_a_joint_and_off_the_face_of_a_wall():
    import engine

    def box(x0, x1, y0=0, y1=4000):
        v = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (0, 100)], float)
        return v, np.array([[0, 1, 2], [1, 3, 2], [4, 6, 5], [5, 6, 7], [0, 4, 1], [1, 4, 5], [2, 3, 6], [3, 7, 6]])
    joint = [box(0, 2997.5), box(3002.5, 6000)]
    at = engine.off_faces([3000, 1900], joint)
    assert 20 < abs(at[0] - 3000) <= 140 and at[1] == 1900
    assert engine.off_faces([3000, 1900], [box(0, 3000), box(3200, 6000)])[0] != 3000
    assert engine.off_faces([3000, 1900], [box(0, 6000)]) == [3000, 1900]  # nothing there: it stays in the middle
    assert engine.off_faces([3000, 1900], [box(0, 2990), box(3010, 6000)])[0] == 3000  # a gap wide enough to show is one
    row = [box(3000 + d, 3100 + d) for d in range(-400, 400, 1)]  # a face everywhere: the middle is as good as any
    assert engine.off_faces([3000, 1900], row)[0] == 3000


def test_the_edges_of_a_part_are_found_once_for_all_views(monkeypatch):
    done = []
    was = equipment.edges
    monkeypatch.setattr(equipment, "edges", lambda *a, **k: done.append(1) or was(*a, **k))
    beyond = object.__new__(seen.Beyond)
    v, f = box((0, 100, -500), (100, 200, -400))
    beyond.parts, beyond.views, beyond.edges = [(v, f, []), (np.array(v) + (300, 0, 0), f, [])], {}, {}
    first = beyond.lines(SOUTH, 50)
    second = beyond.lines(DOWN, 50)
    assert len(done) == 2 and len(first) == len(second) == 8
