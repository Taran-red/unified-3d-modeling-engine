"""Control stations: one field of a pipe becomes a control valve between two block valves, with a bypass round them. No Blender."""
import copy
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "blender"))
sys.path.insert(0, str(ROOT))
import pipecheck as pc  # noqa: E402
import piping  # noqa: E402
from unified_3d_modeling_engine import schema, stations  # noqa: E402

PIPE = {"op": "pipe", "name": "P-1", "as": "p1", "container": "$gf", "size": "DN50", "from": {"at_mm": [0, 0, 1000], "facing": "-x"},
        "to": {"at_mm": [6000, 0, 1000], "facing": "+x"}}
STATION = {"name": "FV-101", "near_mm": [3000, 0, 1000], "along": "+x", "bypass": "+y"}


def lay(pipe=None, **more):
    return stations.lay({**PIPE, **(pipe or {}), "stations": [{**STATION, **more}]}, lambda v: v if isinstance(v, (int, float)) else None, piping)


def test_a_station_is_three_valves_and_a_bypass():
    main, bypass = lay()
    assert [(v["name"], v["kind"], v["near_mm"][0]) for v in main["valves"]] == [("FV-101-1", "gate", 2620), ("FV-101", "control", 3000), ("FV-101-2", "gate", 3380)]
    assert all(v["near_mm"][1:] == [0, 1000] for v in main["valves"])
    assert bypass["op"] == "pipe" and bypass["name"] == "FV-101 bypass" and bypass["size"] == "DN50"
    a, b = bypass["from"], bypass["to"]
    assert (a["on"], b["on"], a["facing"], b["facing"]) == ("$p1", "$p1", "+y", "+y")
    assert 3000 - a["near_mm"][0] == pytest.approx(b["near_mm"][0] - 3000) and 3000 - a["near_mm"][0] == pytest.approx(380 + 75 + 45 + 100 + piping.pipe_size("DN50")["tee"])
    assert list(bypass["via"][0]) == ["y_mm"] and bypass["valves"][0]["kind"] == "globe" and bypass["valves"][0]["near_mm"][1] == bypass["via"][0]["y_mm"]


def test_the_pieces_fit_on_the_straight():
    main, bypass = lay({"size": "DN100"})
    size = piping.pipe_size("DN100")
    run = piping.pieces([np.array(p, float) for p in ((0, 0, 1000), (6000, 0, 1000))], size, None, None)
    for v in main["valves"]:
        i, new = piping.valve(run, {"name": v["name"], "kind": v["kind"], "near": v["near_mm"]}, size, "PN16")
        run[i:i + 1] = new
    assert [p["name"] for p in run if p["kind"] == "valve"] == ["FV-101-1", "FV-101", "FV-101-2"]
    for end in ("from", "to"):
        i, new, _ = piping.tee(run, bypass[end]["near_mm"], np.array([0, 1.0, 0]), size, size)
        run[i:i + 1] = new
    assert [p["kind"] for p in run if p["kind"] in ("tee", "valve")] == ["tee", "valve", "valve", "valve", "tee"]


def test_names_kinds_and_sizes_can_be_given():
    main, bypass = lay(blocks=["V-1", "V-2"], block_kind="ball", bypass_valve="V-3", bypass_size="DN40", bypass_mm=700, length_mm=300, actuator_mm=350, height_mm=720, gap_mm=150)
    assert [v["name"] for v in main["valves"]] == ["V-1", "FV-101", "V-2"] and main["valves"][0]["kind"] == "ball"
    assert {k: main["valves"][1][k] for k in ("length_mm", "actuator_mm", "height_mm")} == {"length_mm": 300, "actuator_mm": 350, "height_mm": 720}
    assert bypass["size"] == "DN40" and bypass["valves"][0]["name"] == "V-3" and bypass["via"] == [{"y_mm": 700}]


def test_a_pipe_without_an_alias_gets_one_and_keeps_its_own_valves():
    pipe = {k: v for k, v in PIPE.items() if k != "as"}
    main, bypass = stations.lay({**pipe, "valves": [{"name": "V-9", "kind": "gate", "near_mm": [500, 0, 1000]}], "stations": [STATION]}, lambda v: v, piping)
    assert bypass["from"]["on"] == "$" + main["as"] and [v["name"] for v in main["valves"]] == ["V-9", "FV-101-1", "FV-101", "FV-101-2"]


@pytest.mark.parametrize("more,says", [
    ({"bypass": "-x"}, "square"), ({"bypass": "+z"}, "over its actuator"), ({"bypass_mm": 100}, "at least"), ({"bypass_size": "DN80"}, "larger"),
    ({"near_mm": ["$x", 0, 1000]}, "known before"), ({"gap_mm": 10}, "gap_mm")])
def test_what_cannot_be_built_is_refused(more, says):
    with pytest.raises(ValueError, match=says):
        lay(**more)


def job(*features, **more):
    return {"schema_version": 1, "job_id": "station", "document_type": "ifc_new", "units": "mm", "parameters": {"mid": 3000}, "dependencies": {},
            "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "gf"}]}, *copy.deepcopy(features)],
            "validation": {}, "outputs": {"model": "station.ifc"}, **more}


def test_a_job_with_a_station_is_accepted_and_told_what_is_wrong():
    done, problems = schema.prepare(job({**PIPE, "stations": [{**STATION, "near_mm": [{"param": "mid"}, 0, 1000]}]}))
    assert problems == [] and [f["name"] for f in done["features"]] == ["P", "P-1", "FV-101 bypass"]
    assert "stations" in done["features"][1]  # for the verifier
    problems = schema.prepare(job({**PIPE, "stations": [{**STATION, "bypass": "+x"}]}))[1]
    assert len(problems) == 1 and "FV-101" in problems[0] and "square" in problems[0]
    problems = schema.prepare(job({**PIPE, "stations": [{**STATION, "actuator_mm": 100}]}))[1]
    assert len(problems) == 1 and "FV-101" in problems[0] and "actuator" in problems[0], problems  # as for a control valve written out


def test_a_station_follows_the_spec_of_its_line():
    line = {**PIPE, "size": "DN50", "data": {"service": "CW", "number": 7, "spec": "A3"}, "stations": [STATION]}
    spec = {"flange": "CLASS300", "material": "A106", "wall_mm": {"DN50": 5.54}}
    done, problems = schema.prepare(job(line, pipe_specs={"A3": spec}))
    assert problems == [], problems
    main, bypass = done["features"][1:]
    assert {v["flange"] for f in (main, bypass) for v in f["valves"]} == {"CLASS300"} and bypass["wall_mm"] == 5.54 and bypass["material"] == "A106"
    assert bypass["data"] == {"service": "CW", "spec": "A3"}
    said = schema.prepare(job(line, pipe_specs={"A3": {**spec, "valves": ["gate", "globe"]}}))[1]
    assert len(said) == 1 and "control" in said[0]


ORDER = [("tee", "FV-101 bypass"), ("gate", "FV-101-1"), ("control", "FV-101"), ("gate", "FV-101-2"), ("tee", "FV-101 bypass")]


def test_the_verifier_s_own_look_at_a_station():
    look = lambda order: pc.station_problems(order, {"name": "FV-101", "blocks": ["FV-101-1", "FV-101-2"], "bypass": "FV-101 bypass"})  # noqa: E731
    assert look(ORDER) == look(ORDER[::-1]) == look([("gate", "V-0"), *ORDER, ("reducer", "x")]) == []
    assert "bypass" in look(ORDER[1:])[0]
    assert "FV-101-1" in " ".join(look([ORDER[1], ORDER[0], *ORDER[2:]]))
    assert "control valve isn't" in look([ORDER[0], ORDER[1], ORDER[3], ORDER[4]])[0]
