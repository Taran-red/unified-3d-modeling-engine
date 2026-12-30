"""Electrical diagram jobs: what is refused before anything is drawn, and the circuits that a job stands for, operated without a drawing."""
import copy
import random
import sys

import pytest

from unified_3d_modeling_engine import schema
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import eleccheck  # noqa: E402
import elecnet  # noqa: E402

CABLE = {"cores": 4, "mm2": 2.5, "length_m": 35, "type": "H07RN-F"}
JOB = {"schema_version": 1, "job_id": "t-panel-r1", "document_type": "electrical_diagram", "description": "A panel with four motors", "panel": {"tag": "MCC-1", "name": "Pump station"},
       "supply": {"from": "Main switchboard", "voltage_v": 400, "frequency_hz": 50, "main_switch_a": 125, "neutral": True, "cable": {"cores": 5, "mm2": 35, "length_m": 60}},
       "control": {"source": "transformer", "voltage_v": 230, "breaker_a": 2, "fuse_a": 1, "size": "250 VA"},
       "feeders": [
           {"tag": "P-101", "name": "Feed pump", "kind": "direct", "power_kw": 7.5, "current_a": 15, "breaker_a": 20, "contactor_a": 18, "overload_a": [12, 18], "cable": CABLE, "lamps": ["running", "tripped"],
            "interlocks": [{"tag": "LS-101", "name": "Low level"}], "control_cable": {"cores": 5, "mm2": 1.5, "length_m": 40}},
           {"tag": "CV-201", "name": "Conveyor", "kind": "reversing", "power_kw": 4, "current_a": 8.5, "breaker_a": 13, "contactor_a": 12, "overload_a": [7, 10], "cable": CABLE, "buttons": "field",
            "control_cable": {"cores": 12, "mm2": 1.5}},
           {"tag": "K-301", "name": "Blower", "kind": "star_delta", "power_kw": 30, "current_a": 55, "breaker_a": 80, "contactor_a": 40, "overload_a": [28, 40], "cable": {"cores": 4, "mm2": 16, "runs": 2},
            "interlocks": [{"feeder": "P-101", "when": "running"}]},
           {"tag": "P-102", "name": "Drain pump", "kind": "direct", "power_kw": 2.2, "current_a": 4.8, "breaker_a": 6, "contactor_a": 9, "overload_a": [4, 6], "cable": {"cores": 4, "mm2": 1.5},
            "start": {"tag": "PLC-DO1", "name": "Run command"}, "control_cable": {"cores": 3, "mm2": 1.5}},
           {"tag": "DB-1", "name": "Lighting", "kind": "outgoing", "breaker_a": 16, "phase": "L2", "cable": {"cores": 3, "mm2": 2.5}}],
       "outputs": {"drawing": True}}


def changed(path, value):
    job = copy.deepcopy(JOB)
    at = job
    for k in path[:-1]:
        at = at[k]
    if value is None:
        del at[path[-1]]
    else:
        at[path[-1]] = value
    return job


def test_a_panel_with_four_motors_may_be_drawn():
    assert schema.check(copy.deepcopy(JOB)) == []


@pytest.mark.parametrize("path, value, says", [
    (("feeders", 1, "tag"), "P-101", "P-101 is there twice"),
    (("feeders", 0, "current_a"), None, "P-101: say its current_a"),
    (("feeders", 0, "current_a"), 9, "can't be less than 10.8 A"),
    (("feeders", 0, "current_a"), 45, "P-101: 45 A is far more than 7.5 kW takes"),
    (("feeders", 0, "breaker_a"), 10, "P-101: its breaker (10 A) is smaller than its current (15 A)"),
    (("feeders", 0, "contactor_a"), 9, "P-101: its contactor (9 A) is smaller than the 15 A through it"),
    (("feeders", 0, "overload_a"), [16, 24], "P-101: the overload relay can't be set to 15 A"),
    (("feeders", 0, "overload_a"), [24, 16], "from low to high"),
    (("feeders", 2, "overload_a"), [48, 65], "K-301: the overload relay can't be set to 31.8 A"),
    (("feeders", 0, "cable", "cores"), 3, "P-101: its cable has 3 cores and needs 4"),
    (("feeders", 2, "cable", "runs"), 1, "K-301: its cable has 4 cores and needs 7"),
    (("feeders", 1, "control_cable"), None, "CV-201: say its control_cable"),
    (("feeders", 1, "control_cable", "cores"), 5, "CV-201: its control cable has 5 cores and needs 6"),
    (("feeders", 3, "control_cable"), {"cores": 2, "mm2": 1.5}, None),
    (("feeders", 2, "interlocks"), [{"feeder": "P-999", "when": "running"}], "there is no feeder P-999"),
    (("feeders", 2, "interlocks"), [{"feeder": "K-301", "when": "stopped"}], "K-301 can't wait for itself"),
    (("feeders", 2, "interlocks"), [{"feeder": "DB-1", "when": "running"}], "DB-1 has no starter"),
    (("feeders", 0, "interlocks"), [{"feeder": "K-301", "when": "running"}], "wait for each other"),
    (("feeders", 2, "interlocks"), [{"feeder": "P-101", "when": "running"}, {"feeder": "P-101", "when": "stopped"}], "K-301 can never run"),
    (("feeders", 0, "interlocks"), [{"tag": "PLC-DO1", "name": "Low level"}], "PLC-DO1 is there twice"),
    (("feeders", 4, "power_kw"), 3, "DB-1 has no motor: leave out power_kw"),
    (("feeders", 4, "cable", "cores"), 2, "DB-1: its cable has 2 cores and needs 3"),
    (("feeders", 0, "phase"), "L1", "P-101: only an outgoing feeder has phase"),
    (("feeders", 0, "changeover_s"), 5, "P-101: only a star-delta starter has changeover_s"),
    (("supply", "neutral"), False, "DB-1 needs the neutral"),
    (("supply", "cable", "cores"), 4, "the supply's cable has 4 cores and needs 5"),
    (("control", "fuse_a"), None, "say control.fuse_a"),
    (("control", "voltage_v"), 300, "300"),
    (("feeders", 3, "buttons"), "field", "P-102 is started by a contact"),
], ids=lambda v: v if isinstance(v, str) and " " in v else "")
def test_what_is_refused(path, value, says):
    problems = schema.check(changed(path, value))
    assert (not problems) if says is None else any(says in p for p in problems), problems


def test_what_a_control_supply_can_be():
    job = changed(("control",), {"source": "phase", "voltage_v": 230, "breaker_a": 4})
    assert schema.check(job) == []
    job["supply"]["voltage_v"] = 690
    assert any("398 V" in p for p in schema.check(job))
    job["supply"].update(voltage_v=400, neutral=False)
    assert any("neutral" in p for p in schema.check(job))
    assert schema.check(changed(("control",), {"source": "power_supply", "voltage_v": 24, "breaker_a": 2, "fuse_a": 4, "emergency_stop": False})) == []


def test_only_starters_need_a_control_supply():
    job = changed(("feeders",), JOB["feeders"][4:])
    assert any("leave out control" in p for p in schema.check(job))
    del job["control"]
    assert schema.check(copy.deepcopy(job)) == [] and "-Q91" not in {q["tag"] for q in elecnet.build(job)["symbols"]}
    assert any("say control" in p for p in schema.check(changed(("control",), None)))


def test_more_than_the_main_switch_carries_is_said_not_refused():
    job = changed(("supply", "main_switch_a"), 63)
    out = schema.report(job)
    assert out["problems"] == [] and "83.3 A" in out["warnings"][0] and "63 A" in out["warnings"][0]


def symbols(net):
    """The net's symbols as the check reads them from a drawing."""
    return [(q["kind"], q["tag"], q["pins"]) for q in net["symbols"]], {(q["tag"], p): n for q in net["symbols"] for p, n in zip(q["pins"], q["nets"])}


def test_the_circuits_do_what_the_job_says():
    net = elecnet.build(JOB)
    assert eleccheck.behaviour(*symbols(net), JOB) == []


def tidy(net):
    """No tag for two devices, no wire between two potentials, and no terminal with more wires than it takes: two inside the panel, one core from outside."""
    at = {(q["tag"], p): n for q in net["symbols"] for p, n in zip(q["pins"], q["nets"])}
    owner, ends = {}, {}
    for q in net["symbols"]:
        if q["kind"] not in ("no", "nc", "no_delay", "nc_delay", "coil"):
            assert owner.setdefault(q["tag"], (q["kind"], q.get("feeder"))) == (q["kind"], q.get("feeder"))
        assert all(at[q["tag"], p] == n for p, n in zip(q["pins"], q["nets"]))
    for w in net["wires"]:
        for e in (w["from"], w["to"]):
            assert at.get(tuple(e), w["number"]) == w["number"]
            here = ends.setdefault(tuple(e), [0, 0])
            here[bool(w["cable"])] += 1
    assert {t for t, _ in set(at) - set(ends)} <= {"-Q0"}  # a phase of the busbars that nothing takes
    assert all(a <= 2 and b <= 1 for a, b in ends.values())


def test_wires_join_two_places_of_one_number_and_terminals_are_not_crowded():
    tidy(elecnet.build(JOB))


def random_panel(seed):
    """A random panel that the rules accept."""
    r = random.Random(seed)
    volts = r.choice([380, 400, 415, 480, 690])
    neutral = r.random() < 0.6
    source = r.choice(["transformer", "power_supply"] + (["phase"] if neutral and volts < 430 else []))
    job = {"schema_version": 1, "job_id": f"t-panel-{seed}", "document_type": "electrical_diagram", "description": "A random panel", "panel": {"tag": f"MCC-{r.randint(1, 9)}", "name": r.choice(["Pump station", "Boiler house", "Packing line 2"])},
           "supply": {"from": "Main switchboard", "voltage_v": volts, "frequency_hz": r.choice([50, 60]), "main_switch_a": 630, "neutral": neutral, "cable": {"cores": 5 if neutral else 4, "mm2": 95}},
           "control": {"source": source, "voltage_v": round(volts / 3 ** 0.5) if source == "phase" else r.choice([24, 48, 110, 230]), "breaker_a": 4, **({} if source == "phase" else {"fuse_a": 2, "size": "400 VA"}), "emergency_stop": r.random() < 0.7},
           "feeders": [], "outputs": {"drawing": True}}
    outside = 0
    for k in range(1, r.randint(1, 14) + 1):
        kind = r.choice(["direct", "direct", "reversing", "star_delta", "outgoing"])
        f = {"tag": f"{r.choice(['P', 'M', 'CV', 'AG', 'FAN'])}-{100 + k}", "kind": kind}
        if r.random() < 0.8:
            f["name"] = r.choice(["Feed pump", "Mixer", "Belt to the silo", "Exhaust fan of hall 3"])
        if kind == "outgoing":
            f.update(breaker_a=r.choice([10, 16, 32]), cable={"cores": 5, "mm2": 2.5})
            if neutral and r.random() < 0.6:
                f["phase" if r.random() < 0.5 else "neutral"] = True
                if "phase" in f:
                    f["phase"] = r.choice(["L1", "L2", "L3"])
            job["feeders"].append(f)
            continue
        kw = r.choice([0.37, 1.5, 4, 11, 22, 45, 90])
        amps = round(kw * 1000 / (3 ** 0.5 * volts) / r.uniform(0.6, 0.88), 2)
        through = amps * (0.58 if kind == "star_delta" else 1)
        f.update(power_kw=kw, current_a=amps, breaker_a=round(amps * 1.4, 1), contactor_a=round(through * 1.2, 1), overload_a=[round(through * 0.8, 2), round(through * 1.3, 2)],
                 cable={"cores": 7 if kind == "star_delta" else 4, "mm2": 6, **({"length_m": r.randint(5, 300)} if r.random() < 0.5 else {})})
        if r.random() < 0.25 and kind != "reversing":
            f["start"], outside = {"tag": f"PLC-DO{k}", "name": "Run command"}, outside + 1
        elif r.random() < 0.4:
            f["buttons"] = "field"
        waits = []
        for n in range(r.choice([0, 0, 1, 2])):
            others = [q["tag"] for q in job["feeders"] if q["kind"] != "outgoing" and q["tag"] not in [w.get("feeder") for w in waits]]
            if others and r.random() < 0.5:
                waits.append({"feeder": r.choice(others), "when": r.choice(["running", "stopped"])})
            else:
                waits.append({"tag": f"{r.choice(['LS', 'PS', 'ZS'])}-{k}{n}", "name": r.choice(["Low level", "Pressure", "Guard open"]), **({"contact": r.choice(["no", "nc"])} if r.random() < 0.6 else {})})
        if waits:
            f["interlocks"] = waits
        lamps = [v for v in ("running", "tripped") if r.random() < 0.5]
        if lamps:
            f["lamps"] = lamps
        if "start" in f or f.get("buttons") or any("tag" in w for w in waits):
            f["control_cable"] = {"cores": 19, "mm2": 1.5}
        job["feeders"].append(f)
    if all(f["kind"] == "outgoing" for f in job["feeders"]):
        del job["control"]
    return job


@pytest.mark.parametrize("seed", range(40))
def test_random_panels_do_what_their_jobs_say(seed):
    job = random_panel(seed)
    problems = schema.check(copy.deepcopy(job))
    if problems:  # only for what a contactor or a sheet can't hold
        assert all("contacts" in p or "can never run" in p for p in problems), problems
        return
    net = elecnet.build(job)
    tidy(net)
    assert eleccheck.behaviour(*symbols(net), job) == []


def test_the_operator_notices_a_wrong_circuit():
    """The check itself: each of these faults in the circuit must be noticed."""
    net = elecnet.build(JOB)
    kinds, at = symbols(net)
    find = lambda kind, tag: next(q for q in kinds if q[0] == kind and q[1] == tag)  # noqa: E731

    def swapped(a, b):
        out = dict(at)
        out[a], out[b] = at[b], at[a]
        return out
    seal = next(q for q in kinds if q[1] == "-K1" and q[0] == "no" and q[2] == ("13", "14"))
    for wrong_kinds, wrong_at in [
            (kinds, swapped(("-K2.2", "2"), ("-K2.2", "6"))),  # it no longer reverses
            ([q for q in kinds if q != seal], at),  # it doesn't hold itself in
            ([("nc", *q[1:]) if q == seal else q for q in kinds], at),  # it starts by itself
            (kinds, {**at, ("-F1", "96"): at["-F1", "95"]}),  # a trip doesn't stop it
            (kinds, {**at, ("LS-101", "22"): at["LS-101", "21"]}),  # nor does the level switch
            (kinds, {**at, ("-K2.1", "22"): at["-K2.1", "21"]}),  # both directions at once: a short circuit
            (kinds, swapped(("-K3.2", "2"), ("-K3.2", "4"))),  # the delta is wrong
            (kinds, {**at, find("button_nc", "-S1.1")[1:2] + ("22",): at["-S1.1", "21"]}),  # stop does nothing
            (kinds, {**at, ("-P1.1", "X1"): at["-P1.2", "X1"]})]:  # the lamp shows something else
        assert eleccheck.behaviour(wrong_kinds, wrong_at, JOB) != []
