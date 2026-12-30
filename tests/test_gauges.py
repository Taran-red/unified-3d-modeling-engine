"""Gauges and transmitters on a pipe as plain numbers (blender/gauges.py): no IfcOpenShell needed."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import gauges  # noqa: E402

X, Y, Z = np.eye(3)


def part(g, name):
    return next(s for s in g["solids"] if s["name"] == name)


def test_a_pressure_gauge_stands_on_the_outside_of_its_pipe_behind_a_root_valve():
    g = gauges.layout("pressure_gauge", od=88.9, way=X, facing=Z)
    assert part(g, "coupling")["start"].tolist() == [0, 0, 44.45]
    assert part(g, "root valve")["start"][2] >= part(g, "coupling")["end"][2]
    assert g["reach"] == pytest.approx(44.45 + 130 + 50) and part(g, "case")["dia"] == 100
    assert abs(g["front"] @ X) < 1e-9 and abs(g["front"] @ Z) < 1e-9, "it is read from beside the pipe"


def test_a_thermometer_has_no_root_valve():
    assert "root valve" not in [s["name"] for s in gauges.layout("thermometer", od=88.9, way=X, facing=Z)["solids"]]


@pytest.mark.parametrize("way, facing", [(X, Z), (X, Y), (Y, -X), (Z, X), (Z, -Y)])
def test_its_dial_never_looks_up_or_down_or_along_its_own_stem(way, facing):
    g = gauges.layout("pressure_gauge", od=60.3, way=way, facing=facing)
    assert abs(g["front"][2]) < 1e-9 and abs(g["front"] @ facing) < 1e-9


def test_size_reach_and_front_as_asked():
    g = gauges.layout("pressure_transmitter", od=114.3, way=X, facing=Z, case=120, reach=400, front=-Y)
    assert g["reach"] == 400 and part(g, "case")["dia"] == 120 and g["front"].tolist() == (-Y).tolist()


@pytest.mark.parametrize("how, says", [({"facing": X}, "square"), ({"reach": 120}, "reach_mm"), ({"case": 20}, "case_mm"), ({"front": Z}, "front")])
def test_what_does_not_fit_is_refused(how, says):
    with pytest.raises(ValueError, match=says):
        gauges.layout("pressure_gauge", **{"od": 88.9, "way": X, "facing": Z, **how})


RUN = [{"kind": "pipe", "start": np.array([0.0, 0, 0]), "end": np.array([1000.0, 0, 0])}, {"kind": "bend"}, {"kind": "pipe", "start": np.array([1100.0, 100, 0]), "end": np.array([1100.0, 900, 0])}]


def test_it_goes_on_the_nearest_straight():
    i, way, at = gauges.place(RUN, (1100, 500, 80), Z)
    assert i == 2 and way.tolist() == [0, 1, 0] and at.tolist() == [1100, 500, 0]


@pytest.mark.parametrize("near, facing, says", [((5, 0, 0), Z, "straight"), ((500, 400, 0), Z, "from the pipe"), ((500, 0, 0), X, "square")])
def test_a_place_that_does_not_work_is_refused(near, facing, says):
    with pytest.raises(ValueError, match=says):
        gauges.place(RUN, near, facing)
