"""outputs.drawings.pid: what a job may ask of its P&ID, and how the diagram's contents come out of the pipe runs of the model."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import pidcheck  # noqa: E402
import pidmodel  # noqa: E402

from unified_3d_modeling_engine import pidasked  # noqa: E402

PIPES = [{"op": "pipe", "name": "P-1", "valves": [{"name": "HV-1", "kind": "gate"}, {"name": "HV-2", "kind": "globe"}], "from": {"on": "$a"}, "to": {"on": "$b"}},
         {"op": "pipe", "name": "P-2", "from": {"on": "$p1"}, "to": {"at_mm": [0, 0, 0]}}]
FULL = {"equipment": {"T-1": "tank", "P-9": {"kind": "pump", "name": "Feed pump"}}, "open_ends": {"P-2": "Drain"}, "control_valves": ["HV-2"],
        "instruments": [{"tag": "FT-1", "line": "P-1", "after": "HV-1"}, {"tag": "LT-1", "on": "T-1"}, {"tag": "FIC-1", "place": "panel"}],
        "signals": [{"from": "FT-1", "to": "FIC-1"}, {"from": "FIC-1", "to": "HV-2", "kind": "pneumatic"}]}


def with_(**change):
    return {**copy.deepcopy(FULL), **change}


def test_what_may_be_asked():
    assert pidasked.problems(FULL, PIPES) == [] and pidasked.problems(True, PIPES) == []


def test_a_control_valve_of_the_model_takes_a_signal_without_being_listed():
    pipes = [{**PIPES[0], "valves": [{"name": "HV-1", "kind": "gate"}, {"name": "FV-1", "kind": "control"}]}]
    asked = {"instruments": [{"tag": "FIC-1", "place": "panel"}], "signals": [{"from": "FIC-1", "to": "FV-1"}]}
    assert pidasked.problems(asked, pipes) == []
    assert "HV-1" in pidasked.problems({**asked, "signals": [{"from": "FIC-1", "to": "FV-1"}, {"from": "FIC-1", "to": "HV-1"}]}, pipes)[0]


def test_an_empty_request_is_a_request():
    assert [pidmodel.wanted(s) for s in ({}, {"pid": False}, {"pid": None}, {"pid": True}, {"pid": {}}, {"pid": FULL})] == [False, False, False, True, True, True]
    assert pidasked.problems({}, PIPES) == [] and len(pidasked.problems({}, [])) == 1 and pidasked.problems(False, []) == pidasked.problems(None, []) == []


@pytest.mark.parametrize("asked, says", [
    (True, "no pipe"), (with_(open_ends={"P-7": "Drain"}), "P-7"), (with_(open_ends={"P-1": "Drain"}), "P-1 has no open end"), (with_(control_valves=["HV-9"], signals=[]), "HV-9"),
    (with_(instruments=[{"tag": "FT-1", "line": "P-1", "after": "HV-9"}], signals=[]), "HV-9"), (with_(instruments=[{"tag": "FT-1", "line": "P-5"}], signals=[]), "P-5"),
    (with_(instruments=[{"tag": "FT-1", "line": "P-1", "on": "T-1"}], signals=[]), "both"), (with_(instruments=[{"tag": "FT-1"}], signals=[]), "FT-1"),
    (with_(instruments=[{"tag": "HV-1", "line": "P-1"}], signals=[]), "HV-1"), (with_(signals=[{"from": "FT-1", "to": "XX-1"}]), "XX-1"), (with_(signals=[{"from": "FT-1", "to": "HV-1"}]), "HV-1")])
def test_what_is_wrong_is_said_before_the_run(asked, says):
    found = pidasked.problems(asked, [] if says == "no pipe" else PIPES)
    assert len(found) == 1 and says in found[0], found


def piece(kind, el, **more):
    return {"kind": kind, "el": el, **more}


RUNS = [{"name": "P-1", "tag": "DN80-CW-101-A1", "meets": ("tank", "box"), "pieces": [
            piece("flange", "f1"), piece("pipe", "a1"), piece("valve", "v1", name="HV-1", valve="gate"), piece("tee", "t1"), piece("valve", "v2", name="HV-2", valve="globe"),
            piece("reducer", "r1", sizes=[{"dn": 50, "name": "DN50"}, {"dn": 80, "name": "DN80"}])]},
        {"name": "P-2", "tag": None, "meets": ("t1", None), "pieces": [piece("pipe", "a2")]}]
NAMES, KINDS = {"tank": "T-1", "box": "P-9"}, {"tank": "tank"}


def test_the_diagram_of_a_model_without_more_words():
    want = pidmodel.netlist(RUNS, {}, NAMES.get, KINDS.get)
    assert want["equipment"] == [{"tag": "T-1", "kind": "tank", "name": ""}, {"tag": "P-9", "kind": "box", "name": ""}]
    assert want["lines"] == [
        {"name": "P-1", "tag": "DN80-CW-101-A1", "from": {"equipment": "T-1"}, "to": {"equipment": "P-9"},
         "parts": [{"kind": "gate", "tag": "HV-1"}, {"kind": "tee", "line": "P-2"}, {"kind": "globe", "tag": "HV-2"}, {"kind": "reducer", "tag": "DN80 x DN50"}]},
        {"name": "P-2", "tag": "", "from": {"line": "P-1"}, "to": {"sheet": "Open end"}, "parts": []}]
    assert want["instruments"] == want["signals"] == []


def test_both_ends_at_an_exchanger_say_which_side_they_meet():
    runs = [{**RUNS[0], "sides": ("shell", None)}, {**RUNS[1], "sides": (None, None)}]
    want = pidmodel.netlist(runs, {}, NAMES.get, KINDS.get)
    assert want["lines"][0]["from"] == {"equipment": "T-1", "side": "shell"} and want["lines"][0]["to"] == {"equipment": "P-9"}
    measured = [{**MEASURED[0], "ends": [(*MEASURED[0]["ends"][0], "shell"), *MEASURED[0]["ends"][1:]]}, *MEASURED[1:]]
    assert pidcheck.from_model(measured, {}, {"T-1": "tank"}) == want


def test_what_the_job_adds_lands_in_its_place():
    want = pidmodel.netlist(RUNS, FULL, NAMES.get, KINDS.get)
    assert want["equipment"][1] == {"tag": "P-9", "kind": "pump", "name": "Feed pump"}
    assert [p.get("tag") or p["line"] for p in want["lines"][0]["parts"]] == ["HV-1", "FT-1", "P-2", "HV-2", "DN80 x DN50"]
    assert want["lines"][0]["parts"][3]["kind"] == "control" and want["lines"][1]["to"] == {"sheet": "Drain"}
    assert want["instruments"] == [{"tag": "FT-1", "place": "field"}, {"tag": "LT-1", "place": "field", "on": "T-1"}, {"tag": "FIC-1", "place": "panel"}]
    assert want["signals"][0] == {"from": "FT-1", "to": "FIC-1", "kind": "electric"}


@pytest.mark.parametrize("change, says", [({"equipment": {"T-7": "tank"}}, "T-7"), ({"instruments": [{"tag": "LT-1", "on": "T-7"}], "signals": []}, "T-7")])
def test_equipment_that_no_line_meets_is_said(change, says):
    with pytest.raises(ValueError, match=says):
        pidmodel.netlist(RUNS, with_(**change), NAMES.get, KINDS.get)


def test_two_things_with_one_name_are_said():
    with pytest.raises(ValueError, match="T-1"):
        pidmodel.netlist(RUNS, {}, {"tank": "T-1", "box": "T-1"}.get, KINDS.get)


# the verifier's side: what the sheet should show, from what was measured in the finished model
MEASURED = [{"name": "P-1", "tag": "DN80-CW-101-A1", "ends": [("equipment", "T-1"), ("equipment", "P-9")],
             "pieces": [("gate", "HV-1"), ("tee", "P-2"), ("globe", "HV-2"), ("reducer", ["DN50", "DN80"])]},
            {"name": "P-2", "tag": None, "ends": [("line", "P-1"), ("open", None)], "pieces": []}]


@pytest.mark.parametrize("asked", [True, FULL])
def test_the_model_measured_afresh_says_the_same_as_the_runs(asked):
    assert pidcheck.from_model(MEASURED, asked, {"T-1": "tank"}) == pidmodel.netlist(RUNS, asked, NAMES.get, KINDS.get)


def test_another_order_in_the_model_is_another_diagram():
    turned = copy.deepcopy(MEASURED)
    turned[0]["pieces"][0], turned[0]["pieces"][2] = turned[0]["pieces"][2], turned[0]["pieces"][0]
    assert pidcheck.from_model(turned, True, {"T-1": "tank"}) != pidmodel.netlist(RUNS, True, NAMES.get, KINDS.get)


def test_a_diagram_written_out_is_compared_with_lines_at_an_exchanger_and_a_bypass():
    model = [{"name": "P-1", "size": "DN80", "ends": [("equipment", "E-1", "tube"), ("equipment", "T-1", None)], "pieces": [("tee", "P-3", "from"), ("gate", "HV-1"), ("tee", "P-3", "to")]},
             {"name": "P-3", "size": "DN80", "ends": [("line", "P-1", None), ("line", "P-1", None)], "pieces": []}]
    said = {"lines": [{"line": "P-1", "from": "E-1", "to": "T-1", "has": ["P-3", "HV-1", "P-3"]}, {"line": "P-3", "from": "P-1", "to": "P-1"}]}
    assert pidcheck.differences(model, said, ["E-1", "T-1"]) == []
    said["lines"][0]["has"] = ["P-3", "P-3", "HV-1"]
    assert len(pidcheck.differences(model, said, ["E-1", "T-1"])) == 1


def test_a_bypass_says_which_end_is_which():
    bypass = {"name": "P-3", "tag": None, "meets": ("t3", "t4"), "pieces": [piece("valve", "v3", name="HV-3", valve="globe")]}
    runs = [{**RUNS[0], "pieces": [piece("tee", "t3"), *RUNS[0]["pieces"], piece("tee", "t4")]}, RUNS[1], bypass]
    want = pidmodel.netlist(runs, {"instruments": [{"tag": "FT-1", "line": "P-1", "after": "P-3"}]}, NAMES.get, KINDS.get)
    parts = want["lines"][0]["parts"]
    assert parts[0] == {"kind": "tee", "line": "P-3", "end": "from"} and parts[-1] == {"kind": "tee", "line": "P-3", "end": "to"} and parts[1] == {"kind": "tap", "tag": "FT-1"}
    assert {"kind": "tee", "line": "P-2"} in parts  # one end on it: nothing to tell apart
    measured = [{**MEASURED[0], "pieces": [("tee", "P-3", "from"), *MEASURED[0]["pieces"], ("tee", "P-3", "to")]}, MEASURED[1],
                {"name": "P-3", "tag": None, "ends": [("line", "P-1"), ("line", "P-1")], "pieces": [("globe", "HV-3")]}]
    assert pidcheck.from_model(measured, {"instruments": [{"tag": "FT-1", "line": "P-1", "after": "P-3"}]}, {"T-1": "tank"}) == want


def drawn():
    from xml.dom import minidom

    import pid
    want = pidmodel.netlist(RUNS, FULL, NAMES.get, KINDS.get)
    doc = minidom.getDOMImplementation().createDocument("http://www.w3.org/2000/svg", "svg", None)
    for g in pid.sheet(doc, want)["groups"]:
        doc.documentElement.appendChild(g)
    return doc.documentElement, want


def test_a_line_isn_t_looked_for_where_a_valve_stands_on_it():
    root, _ = drawn()
    parts = [v.box for v in pidcheck.Sheet(root).parts]
    on = lambda p, room=0.0: any(b[0] - room < p[0] < b[2] + room and b[1] - room < p[1] < b[3] + room for b in parts)  # noqa: E731
    asked = []
    assert pidcheck.unseen(root, lambda pts: asked.append(pts) or 1.0, lambda box: 0.2) == []
    lines = [pts for pts in asked if any(not on(p, 0.5) for p in pts)][:3]
    assert lines and not any(on(p) for pts in lines for p in pts)


def test_what_a_picture_leaves_out_is_named():
    root, want = drawn()
    assert pidcheck.problems(root, want) == []
    assert pidcheck.unseen(root, lambda pts: 1.0, lambda box: 0.2) == []
    assert any("line" in p for p in pidcheck.unseen(root, lambda pts: 0.0, lambda box: 0.2))
    assert any("'HV-1'" in p for p in pidcheck.unseen(root, lambda pts: 1.0, lambda box: 0.0))
