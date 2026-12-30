"""Round lines in the DXF drawings: true circles and arcs instead of short straight pieces, read back by the verifier's own reader."""
import math

import numpy as np
import pytest

from test_dxf import ISO, SHEET, dk, dxf, edited, made, minidom, on, wrong  # noqa: F401

ARC = "M" + " L".join(f"{170 + 8 * math.cos(a):.3f},{85 - 8 * math.sin(a):.3f}" for a in np.radians(np.arange(0, 91, 7.5)))
ROUND = SHEET.replace('<path d="M150,80 L150,90"/>', f'<path d="M150,80 L150,90"/><path d="{ARC}"/><circle cx="160" cy="80" r="4"/>')


def raw(tmp_path):
    import ezdxf
    return ezdxf.readfile(tmp_path / "drawing-plan.dxf").modelspace()


def test_a_circle_is_a_circle_and_a_swing_an_arc(made, tmp_path):  # noqa: F811
    made(ROUND)
    (ring,) = [e for e in raw(tmp_path) if e.dxftype() == "CIRCLE" and e.dxf.layer == "Doors"]
    assert ring.dxf.radius == pytest.approx(200, abs=0.1) and np.allclose(tuple(ring.dxf.center)[:2], (3000, 1000), atol=0.1)
    (arc,) = [e for e in raw(tmp_path) if e.dxftype() == "LWPOLYLINE" and any(abs(p[4]) > 0 for p in e)]
    assert len(arc) == 2 and abs(arc[0][4]) == pytest.approx(math.tan(math.radians(90) / 4), abs=1e-3)


def test_the_check_reads_them_where_they_are(tmp_path):
    root = minidom.parseString(ROUND).documentElement
    (tmp_path / "drawing-plan.svg").write_text(ROUND, encoding="utf-8")
    dxf.write(tmp_path)
    place = lambda q: np.array([100 + q[0] / 50, 100 - q[1] / 50])  # noqa: E731
    look = lambda edit=None: " | ".join(dk.problems(root, dk.read(change(tmp_path, edit)), place, 50))  # noqa: E731
    assert look() == ""

    def bigger(m):
        next(e for e in m if e.dxftype() == "CIRCLE").dxf.radius *= 1.05

    def other_side(m):
        e = next(e for e in m if e.dxftype() == "LWPOLYLINE" and any(abs(p[4]) > 0 for p in e))
        e.set_points([(x, y, s, w, -b) for x, y, s, w, b in e.get_points()])
    assert "wrong place" in look(bigger) and "wrong place" in look(other_side)


def change(folder, edit):
    import ezdxf
    if edit is None:
        return folder / "drawing-plan.dxf"
    doc = ezdxf.readfile(folder / "drawing-plan.dxf")
    edit(doc.modelspace())
    doc.saveas(folder / "changed.dxf")
    return folder / "changed.dxf"


@pytest.mark.parametrize("sides", [4, 6, 8, 12, 16])
def test_what_has_corners_keeps_them(sides):
    a = np.arange(sides) * 2 * np.pi / sides
    pts = np.stack([10 * np.cos(a), 10 * np.sin(a)], 1)
    got = dxf.rounded(pts, True)
    assert got["circle"] is None and len(got["points"]) == sides and not np.any(got["bulges"])


@pytest.mark.parametrize("seed", range(40))
def test_random_outlines_of_lines_and_arcs_stay_where_they_were(seed):
    rng = np.random.default_rng(seed)
    pts, way, arcs = [np.zeros(2)], 0.0, 0
    for n in range(int(rng.integers(3, 9))):
        if rng.random() < 0.5:
            turn, r = float(rng.choice([-1, 1]) * rng.uniform(0.6, 2.8)), rng.uniform(1, 12)
            steps = max(8, math.ceil(abs(turn) / 0.1))
            here = pts[-1]
            mid = here + r * np.sign(turn) * np.array([-math.sin(way), math.cos(way)])
            a = math.atan2(*(here - mid)[::-1])
            pts += [mid + r * np.array([math.cos(a + turn * k / steps), math.sin(a + turn * k / steps)]) for k in range(1, steps + 1)]
            way += turn
            arcs += 1
        else:
            way += float(rng.choice([-1, 1]) * rng.uniform(0.7, 1.5))
            pts.append(pts[-1] + rng.uniform(2, 20) * np.array([math.cos(way), math.sin(way)]))
    pts = np.round(np.array(pts), 3)
    got = dxf.rounded(pts, False)
    assert len(got["points"]) <= len(pts) - 5 * arcs
    back = dk.bent(got["points"], got["bulges"], False)
    from shapely import LineString
    assert LineString(back).hausdorff_distance(LineString(pts)) < 0.03
