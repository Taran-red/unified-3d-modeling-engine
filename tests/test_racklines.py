"""The verifier's own look at lines on a rack (blender/rackcheck.lines), on plain boxes and tubes: no Blender."""
import copy
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import rackcheck as rc  # noqa: E402

ASKED = {"level": 4500, "lines": [{"name": "A", "size": "DN100", "from": -500, "to": 12500}, {"name": "B", "size": "DN50", "from": -500, "to": 12500}]}


def box(x0, x1, y0, y1, z0, z1):
    return np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], float)


def tube(x0, x1, y, z, od):
    a = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    return np.array([[x, y + od / 2 * np.cos(t), z + od / 2 * np.sin(t)] for x in (x0, x1) for t in a])


def rack():
    columns = [box(x - 120, x + 120, y - 120, y + 120, 25, 6000) for x in (0, 6000, 12000) for y in (0, 6000)]
    beams = [box(x - 120, x + 120, 120, 5880, z - 230, z) for x in (0, 3000, 6000, 9000, 12000) for z in (4500, 6000)]
    return columns, beams, {"A": tube(-500, 12500, 260, 4557.15, 114.3), "B": tube(-500, 12500, 430, 4530.15, 60.3)}


def found(columns, beams, pipes, **asked):
    return rc.lines(columns, beams, pipes, {**copy.deepcopy(ASKED), **asked})


def test_lines_that_lie_right():
    m = found(*rack())
    assert m["problems"] == []
    assert m["lines"] == [{"line": "A", "across_mm": 140.0, "beams": 5, "span_mm": 3000.0}, {"line": "B", "across_mm": 310.0, "beams": 5, "span_mm": 3000.0}]


@pytest.mark.parametrize("name,verts,words", [
    ("A", tube(-500, 12500, 260, 4607.15, 114.3), "50 mm above"), ("A", tube(-500, 12500, 260, 4537.15, 114.3), "20 mm into"), ("A", tube(-500, 11000, 260, 4557.15, 114.3), "ends at 11000"),
    ("A", tube(-500, 12500, 215, 4557.15, 114.3), "column"), ("B", tube(-500, 12500, 400, 4530.15, 60.3), "A and B"), ("B", tube(-500, 12500, 5900, 4530.15, 60.3), "column"), ("B", None, "isn't there")])
def test_lines_that_lie_wrong(name, verts, words):
    columns, beams, pipes = rack()
    pipes.update({name: verts} if verts is not None else {})
    if verts is None:
        del pipes[name]
    said = " ".join(found(columns, beams, pipes)["problems"])
    assert words in said, said


def test_lines_in_another_order_or_place_than_asked():
    columns, beams, pipes = rack()
    assert "order" in " ".join(found(columns, beams, {"A": tube(-500, 12500, 460, 4557.15, 114.3), "B": tube(-500, 12500, 260, 4530.15, 60.3)})["problems"])
    assert "first" in " ".join(found(columns, beams, pipes, first=200)["problems"]) and "spacing" in " ".join(found(columns, beams, pipes, spacing=200)["problems"])
    assert found(columns, beams, pipes, first=140, spacing=170)["problems"] == []


def test_too_long_between_two_beams():
    columns, beams, pipes = rack()
    beams = [b for b in beams if not (2000 < b[:, 0].mean() < 4000)]
    assert "6000 mm between two beams" in " ".join(found(columns, beams, pipes)["problems"]) and found(columns, beams, pipes, most=6000)["problems"] == []


def test_a_bigger_flange_needs_more_room():
    columns, beams, pipes = rack()
    pipes["B"] = tube(-500, 12500, 260 + 168, 4530.15, 60.3)
    assert found(columns, beams, pipes)["problems"] == [] and "A and B" in " ".join(found(columns, beams, pipes, flange="CLASS150")["problems"])
