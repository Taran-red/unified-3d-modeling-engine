"""Gauges on a pipe in a job: what check_job says of them, without Blender."""
import copy
import sys
from pathlib import Path

import pytest

from unified_3d_modeling_engine import schema

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import linelistcheck as lc  # noqa: E402

GAUGE = {"name": "PI-101", "kind": "pressure_gauge", "near_mm": [2000, 0, 1500], "facing": "+z"}
PIPE = {"op": "pipe", "name": "P-1", "container": "$g", "size": "DN80", "from": {"at_mm": [0, 0, 1500], "facing": "-x"}, "to": {"at_mm": [6000, 0, 1500], "facing": "+x"}}


def said(*gauges, pid=None, **pipe):
    job = {"schema_version": 1, "job_id": "gauges", "document_type": "ifc_new", "units": "mm", "parameters": {"up": 1500}, "dependencies": {},
           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, {**copy.deepcopy(PIPE), "gauges": list(gauges), **pipe}],
           "validation": {}, "outputs": {"model": "g.ifc", **({"drawings": {"pid": pid}} if pid is not None else {})}}
    return " ".join(schema.prepare(job)[1])


@pytest.mark.parametrize("more", [{}, {"kind": "pressure_transmitter", "case_mm": 120, "reach_mm": 400, "front": "-y"}, {"kind": "thermometer"}, {"near_mm": [2000, 0, {"param": "up"}]}])
def test_gauges_that_can_be_made(more):
    assert said({**GAUGE, **more}) == ""


@pytest.mark.parametrize("more, says", [({"facing": "+x"}, "square"), ({"near_mm": [5, 0, 1500]}, "straight"), ({"reach_mm": 90}, "reach_mm"), ({"kind": "flow"}, "kind"), ({"name": "gauge one"}, "name"), ({"near_mm": [2000, 900, 1500]}, "from the pipe")])
def test_what_does_not_work_is_said_before_the_run(more, says):
    assert says in said({**GAUGE, **more})


def test_two_with_one_name_and_two_in_one_place_are_refused():
    assert "PI-101" in said(GAUGE, {**GAUGE, "near_mm": [3000, 0, 1500]})
    assert "PI-102" in said(GAUGE, {**GAUGE, "name": "PI-102", "near_mm": [2030, 0, 1500]})
    assert said(GAUGE, {**GAUGE, "name": "PI-102", "near_mm": [2400, 0, 1500]}) == ""


def test_a_signal_may_start_at_one_and_the_diagram_does_not_ask_for_it_again():
    pt = {**GAUGE, "name": "PT-101", "kind": "pressure_transmitter"}
    assert said(pt, pid={"instruments": [{"tag": "PIC-101", "place": "dcs"}], "signals": [{"from": "PT-101", "to": "PIC-101"}]}) == ""
    assert "PT-101" in said(pt, pid={"instruments": [{"tag": "PT-101", "line": "P-1"}]})


ASKED = [{"name": "PI-101", "kind": "pressure_gauge", "line": "P-1", "case": 100}]
ROW = {"Instrument": "PI-101", "Kind": "pressure gauge", "Line": "P-1", "Line_tag": "DN80-1", "Case_mm": "100", "X_mm": "2000", "Y_mm": "0", "Z_mm": "1725"}
FOUND = {"PI-101": (2000.0, 0.0, 1724.5)}


def test_the_instrument_list_is_read_back():
    assert lc.instrument_problems(ASKED, [ROW], FOUND, {"P-1": "DN80-1"}) == []
    for cell, v in (("Kind", "thermometer"), ("Line", "P-2"), ("Line_tag", ""), ("Case_mm", "160"), ("Z_mm", "1500")):
        assert any(cell in p for p in lc.instrument_problems(ASKED, [{**ROW, cell: v}], FOUND, {"P-1": "DN80-1"}))
    assert lc.instrument_problems(ASKED, [], FOUND, {}) and lc.instrument_problems([], [ROW], {}, {}) and lc.instrument_problems(ASKED, [ROW, ROW], FOUND, {"P-1": "DN80-1"})
