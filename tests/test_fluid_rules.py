"""Hydraulic and pneumatic diagram jobs: what a job may ask for, and that the circuit made from it does what it should when it is operated."""
import copy
import math
import random
import sys

import pytest

from unified_3d_modeling_engine import fluidjob
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import fluidcheck  # noqa: E402
import fluidnet  # noqa: E402

JOB = {"schema_version": 1, "job_id": "t-press-r1", "document_type": "fluid_power_diagram", "description": "A press.", "medium": "hydraulic",
       "circuit": {"tag": "HPU-1", "name": "Press"},
       "supply": {"tank_l": 100, "pump_lpm": 20, "motor_kw": 7.5, "relief_bar": 160, "filter_um": 10},
       "axes": [{"name": "Press ram", "kind": "double", "bore_mm": 80, "rod_mm": 45, "stroke_mm": 400, "valve": "4/3", "centre": "float", "hold": True, "throttle": ["extend"],
                 "switches": ["retracted", "extended"], "load_kn": {"extend": 60}},
                {"name": "Clamp", "kind": "single", "bore_mm": 40, "rod_mm": 20, "stroke_mm": 50, "valve": "3/2"},
                {"name": "Turntable", "kind": "motor", "displacement_cc": 50, "valve": "4/3", "centre": "closed", "throttle": ["extend", "retract"]}],
       "outputs": {"drawing": True}}
AIR = {**JOB, "job_id": "t-air-r1", "medium": "pneumatic", "supply": {"from": "Compressed air main", "pressure_bar": 8, "set_bar": 6, "filter_um": 40, "lubricator": True},
       "axes": [{"name": "Pusher", "kind": "double", "bore_mm": 50, "rod_mm": 20, "stroke_mm": 200, "valve": "5/2", "throttle": ["extend", "retract"], "switches": ["extended"]},
                {"name": "Gripper", "kind": "double", "bore_mm": 32, "rod_mm": 12, "stroke_mm": 40, "valve": "5/2", "coils": 2},
                {"name": "Stopper", "kind": "single", "bore_mm": 20, "rod_mm": 8, "stroke_mm": 15, "valve": "3/2"}]}


def changed(job, path, value):
    j = copy.deepcopy(job)
    at = j
    for k in path[:-1]:
        at = at[k]
    if value is None:
        del at[path[-1]]
    else:
        at[path[-1]] = value
    return j


def random_circuit(seed):
    r = random.Random(seed)
    air = r.random() < 0.5
    axes = []
    count = r.randint(1, 5)
    for n in range(count):
        kind = r.choice(["double", "double", "single", "motor"])
        a = {"name": r.choice(["Lift", "Clamp", "Pusher", "Gate", "Ejector", "Table"]) + f" {n + 1}", "kind": kind}
        if kind == "motor":
            a["displacement_cc"] = r.choice([12, 50, 160])
        else:
            a["bore_mm"], a["rod_mm"] = r.choice([(32, 12), (50, 28), (80, 45), (100, 56)])
            a["stroke_mm"] = r.choice([50, 200, 800])
            if on := [q for q in ("retracted", "extended") if r.random() < 0.5]:
                a["switches"] = on
        a["valve"] = "3/2" if kind == "single" else r.choice(["5/2", "5/3"] if air else ["4/2", "4/3"])
        if a["valve"].endswith("/3"):
            a["centre"] = r.choice(["closed", "float"] + ([] if air or count > 1 else ["tandem", "open"]))
            if a["centre"] == "float" and kind == "double" and not air and r.random() < 0.6:
                a["hold"] = True
        elif r.random() < 0.4:
            a["coils"] = 2
        if slow := [q for q in ("extend", "retract") if r.random() < 0.5]:
            a["throttle"] = slow
        axes.append(a)
    job = {**JOB, "job_id": f"t-random-{seed}-r1", "medium": "pneumatic" if air else "hydraulic", "axes": axes}
    job["supply"] = {"from": "Air main", "pressure_bar": 8, "set_bar": 6, "filter_um": 40, "lubricator": r.random() < 0.5} if air else {
        "tank_l": 160, "pump_lpm": 25, "motor_kw": 7.5, "relief_bar": 150, "filter_um": 10, "cooler": r.random() < 0.5, **({"accumulator_l": 10} if r.random() < 0.4 else {})}
    return job


@pytest.mark.parametrize("job", [JOB, AIR], ids=["hydraulic", "pneumatic"])
def test_a_good_job_is_taken(job):
    assert fluidjob.prepare(job)[1] == []


@pytest.mark.parametrize("path, value, said", [
    (("axes", 0, "rod_mm"), 80, "rod"), (("axes", 0, "centre"), None, "centre"), (("axes", 0, "centre"), "closed", "float"), (("axes", 0, "centre"), "tandem", "other"),
    (("axes", 1, "valve"), "4/2", "3/2"), (("axes", 0, "valve"), "5/3", "pneumatic"), (("axes", 0, "coils"), 2, "coils"), (("axes", 2, "hold"), True, "hold"),
    (("axes", 2, "displacement_cc"), None, "displacement_cc"), (("axes", 2, "bore_mm"), 50, "bore_mm"), (("axes", 0, "load_kn", "extend"), 90, "80.4 kN"),
    (("supply", "motor_kw"), 4, "5.33 kW"), (("supply", "tank_l"), None, "tank_l"), (("supply", "set_bar"), 6, "set_bar"), (("axes", 2, "name"), "Clamp", "twice")])
def test_what_a_hydraulic_job_gets_wrong_is_said(path, value, said):
    problems = " ".join(fluidjob.prepare(changed(JOB, path, value))[1])
    assert said in problems, problems


@pytest.mark.parametrize("path, value, said", [
    (("supply", "set_bar"), 9, "8 bar"), (("axes", 0, "valve"), "4/2", "hydraulic"), (("axes", 0, "hold"), True, "hold"), (("axes", 0, "load_kn"), {"retract": 1.5}, "0.99 kN")])
def test_what_a_pneumatic_job_gets_wrong_is_said(path, value, said):
    problems = " ".join(fluidjob.prepare(changed(AIR, path, value))[1])
    assert said in problems, problems


def test_forces_and_speeds_are_those_of_the_bore_and_the_flow():
    ram = fluidnet.build(JOB)["axes"][0]
    cap = math.pi * 40 ** 2
    ring = cap - math.pi * 22.5 ** 2
    assert ram["push_kn"] == pytest.approx(160 * cap / 10000, abs=0.01) and ram["pull_kn"] == pytest.approx(160 * ring / 10000, abs=0.01)
    assert ram["out_mm_s"] == pytest.approx(20e6 / 60 / cap, abs=0.1) and ram["in_mm_s"] == pytest.approx(20e6 / 60 / ring, abs=0.1)
    assert ram["rod_side_bar"] == pytest.approx(160 * cap / ring, abs=0.1)
    table = fluidnet.build(JOB)["axes"][2]
    assert table["turns_min"] == pytest.approx(400) and table["torque_nm"] == pytest.approx(16e6 * 50e-6 / (2 * math.pi), abs=0.1)


def test_a_throttled_rod_side_and_a_pump_that_never_rests_are_warned_of():
    said = " ".join(fluidjob.warnings(JOB))
    assert "Press ram" in said and "234 bar" in said and "5.3 kW" in said


@pytest.mark.parametrize("job", [JOB, AIR, *map(random_circuit, range(60))], ids=lambda j: j["job_id"])
def test_the_circuit_does_what_the_job_says(job):
    assert fluidjob.prepare(job)[1] == []
    assert fluidcheck.behaviour(fluidnet.build(job)["components"], job) == []


def _swap(net, tag, a, b):
    q = next(c for c in net["components"] if c["tag"] == tag)
    q["ports"][a], q["ports"][b] = q["ports"][b], q["ports"][a]


@pytest.mark.parametrize("harm, said", [
    (lambda n: _swap(n, "1V1", "A", "B"), "1M1"), (lambda n: _swap(n, "1V1", "P", "T"), "1"), (lambda n: _swap(n, "1V2", "in", "out"), "1"),
    (lambda n: _swap(n, "0V1", "in", "out"), "0V1"), (lambda n: _swap(n, "0V2", "in", "out"), "pump"),
    (lambda n: next(c for c in n["components"] if c["tag"] == "1V2")["ports"].update(pilot="T"), "1"),
    (lambda n: n["components"].remove(next(c for c in n["components"] if c["tag"] == "0V1")), "relief"),
    (lambda n: next(c for c in n["components"] if c["tag"] == "1V4")["ports"].update(out="nowhere"), "1V4"),
    (lambda n: _swap(n, "1V4", "in", "out"), "throttle")])
def test_a_circuit_that_is_wrong_is_found(harm, said):
    net = fluidnet.build(JOB)
    harm(net)
    problems = fluidcheck.behaviour(net["components"], JOB)
    assert problems and said in " ".join(problems), problems


FULL = changed(JOB, ("supply",), {**JOB["supply"], "cooler": True, "accumulator_l": 10})


def _to(tag, port, line):
    return lambda n: next(c for c in n["components"] if c["tag"] == tag)["ports"].update({port: line})


def _without(tag):
    return lambda n: n["components"].remove(next(c for c in n["components"] if c["tag"] == tag))


@pytest.mark.parametrize("job, harm, said", [
    (FULL, _without("0Z2"), "gauge"), (FULL, _to("0Z2", "in", "R"), "gauge"), (FULL, _without("0Z3"), "cooler"), (FULL, _to("1V1", "T", "T"), "filter"),
    (FULL, _without("0V3"), "accumulator"), (FULL, _without("0V4"), "accumulator"), (FULL, _without("0Z5"), "accumulator"), (FULL, _to("0Z5", "in", "1A1"), "accumulator"),
    (FULL, _to("0V1", "in", "0.1"), "0V1"),
    (AIR, _to("0V1", "3", "0.2"), "vent"), (AIR, lambda n: _swap(n, "0V1", "1", "2"), "vent"), (AIR, _without("0Z3"), "gauge"), (AIR, _to("0Z3", "in", "0.2"), "gauge"),
    (AIR, _to("0Z4", "in", "0.1"), "regulator"), (AIR, _to("0V2", "out", "P"), "lubricator")])
def test_a_supply_with_a_part_missing_or_in_the_wrong_place_is_found(job, harm, said):
    net = fluidnet.build(job)
    assert fluidcheck.behaviour(net["components"], job) == []
    harm(net)
    problems = fluidcheck.behaviour(net["components"], job)
    assert problems and said in " ".join(problems), problems


def test_an_exhaust_on_nothing_is_found():
    net = fluidnet.build(AIR)
    next(c for c in net["components"] if c["tag"] == "1V1")["ports"]["5"] = "0E"
    assert "1Z1" in " ".join(fluidcheck.behaviour(net["components"], AIR))
