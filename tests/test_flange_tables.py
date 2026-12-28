"""The flange, bolt and valve tables of blender/piping.py, against the check's own copy (pipecheck.py) and against each other."""
import pathlib
import sys

import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "blender"))
import pipecheck as pc  # noqa: E402
import piping  # noqa: E402

NAMES = ["PN16", "CLASS150", "PN10", "PN40", "CLASS300"]


def ring(name, dn):
    od, _, circle, bolts, hole, _, _ = piping.FLANGES[name][dn]
    return {"od": od, "bolts": (circle, bolts, np.zeros(3)), "at": np.zeros(3), "facing": np.array([1.0, 0, 0])}


@pytest.mark.parametrize("name", NAMES)
def test_every_size_of_every_standard_is_there_twice_and_agrees(name):
    assert list(piping.FLANGES) == list(pc.FACES) == NAMES
    for dn in piping.SIZES:
        od, thick, circle, bolts, hole, long, neck = piping.FLANGES[name][dn]
        assert (od, circle, bolts) == pytest.approx(pc.FACES[name][dn]) and long == pytest.approx(pc.HUBS[name][dn])
        assert piping.SIZES[dn][0] < neck < circle - hole and circle + hole < od and thick < long and bolts % 4 == 0


@pytest.mark.parametrize("name", NAMES)
def test_the_bolts_go_through_the_holes_and_through_both_flanges(name):
    for dn in piping.SIZES:
        across, long, _ = piping.bolt(name, dn)
        _, thick, _, _, hole, _, _ = piping.FLANGES[name][dn]
        assert 1 <= hole - across <= 4.5 and long >= 2 * thick + 0.8 * across, dn


@pytest.mark.parametrize("asked, says", [("PN40", "PN40"), ("PN10", "PN10"), (None, "PN16")])
def test_flanges_with_the_same_face_are_told_apart_by_what_the_line_has(asked, says):
    """PN10, PN16 and PN40 share their faces in small sizes, so only the job can say which one it is."""
    assert piping.joint(piping.pipe_size("DN50"), ring("PN40", 50), None, asked) == says


def test_a_line_of_another_class_does_not_bolt_to_the_nozzle():
    with pytest.raises(ValueError, match="CLASS300"):
        piping.joint(piping.pipe_size("DN100"), ring("PN16", 100), None, "CLASS300")
    assert piping.joint(piping.pipe_size("DN100"), ring("PN16", 100), "PN16", "CLASS300") == "PN16"  # the end says so itself


def test_valves_of_the_new_classes():
    assert piping.VALVES["CLASS300"]["gate"][100] == 305 and piping.VALVES["CLASS300"]["check"][200] == 533 and piping.VALVES["PN10"] == piping.VALVES["PN16"]
    assert not piping.VALVES["PN40"].get("gate")  # not published where we could read it: the job gives the length
    for name in NAMES:
        for kind, long in pc.VALVES[name].items():
            assert piping.VALVES[name][kind] == {d: v for d, v in long.items() if v}
