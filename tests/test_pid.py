"""P&ID sheets (blender/pid.py): made-up plants laid out, routed and drawn, and read back with the verifier's own code (blender/pidcheck.py)."""
import json
import re
import sys
from pathlib import Path
from xml.dom import minidom

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import pid  # noqa: E402
import pidcheck  # noqa: E402


def eq(tag):
    return {"equipment": tag}


def line(name, start, end, *parts, tag=None):
    kinds = {"HV": "gate", "GV": "globe", "BV": "ball", "CV": "check", "FV": "control"}
    said = [p if isinstance(p, dict) else {"kind": kinds[p[:2]], "tag": p} for p in parts]
    ends = [e if isinstance(e, dict) else eq(e) for e in (start, end)]
    return {"name": name, "tag": tag or f"DN80-CW-{name[2:]}-A1", "from": ends[0], "to": ends[1], "parts": said}


def tee(name):
    return {"kind": "tee", "line": name}


def tap(tag):
    return {"kind": "tap", "tag": tag}


def kinds(**of):
    return [{"tag": t.replace("_", "-"), "kind": k, "name": ""} for t, k in of.items()]


def two_tanks():
    return {"equipment": kinds(T_1="tank", P_1="pump", V_2="vessel"), "instruments": [], "signals": [],
            "lines": [line("P-101", "T-1", "P-1", "HV-1"), line("P-102", "P-1", "V-2", "CV-1", "HV-2")]}


def plant():
    """A feed tank, two pumps side by side, an exchanger, a column, a drum, a way back, a branch in and one out, and a control loop."""
    return {"equipment": kinds(T_1="tank", P_1A="pump", P_1B="pump", E_1="exchanger", C_1="column", V_1="drum", P_2="pump"),
            "lines": [line("P-101", "T-1", "P-1A", tee("P-102"), "HV-1"), line("P-102", {"line": "P-101"}, "P-1B", "HV-2"),
                      line("P-103", "P-1A", "E-1", "CV-1", "HV-3", tee("P-104"), tap("FT-1"), "FV-1"), line("P-104", "P-1B", {"line": "P-103"}, "CV-2", "HV-4"),
                      line("P-105", "E-1", "C-1", tap("TT-1")), line("P-106", "C-1", "V-1", "HV-5"), line("P-107", "V-1", "P-2", "HV-6"),
                      line("P-108", "P-2", "C-1", "CV-3", "GV-1", tee("P-109")), line("P-109", {"line": "P-108"}, {"sheet": "Storage, sheet 2"}, "BV-1"),
                      line("P-110", {"sheet": "Cooling water in"}, "E-1", "HV-7")],
            "instruments": [{"tag": "FT-1", "place": "field"}, {"tag": "TT-1", "place": "field"}, {"tag": "LT-1", "place": "field", "on": "V-1"}, {"tag": "FIC-1", "place": "panel"}],
            "signals": [{"from": "FT-1", "to": "FIC-1", "kind": "electric"}, {"from": "FIC-1", "to": "FV-1", "kind": "electric"}]}


def sheet(want):
    doc = minidom.getDOMImplementation().createDocument("http://www.w3.org/2000/svg", "svg", None)
    drawn = pid.sheet(doc, want)
    doc.documentElement.setAttribute("viewBox", "0 0 {} {}".format(*drawn["size"]))
    for g in drawn["groups"]:
        doc.documentElement.appendChild(g)
    return doc, drawn


@pytest.fixture(scope="module")
def small():
    return sheet(two_tanks())


@pytest.fixture(scope="module")
def large():
    return sheet(plant())


@pytest.mark.parametrize("which", ["small", "large"])
def test_the_sheet_reads_back_as_what_was_asked(which, request):
    doc, _ = request.getfixturevalue(which)
    assert pidcheck.problems(doc.documentElement, {"small": two_tanks, "large": plant}[which]()) == []


def test_the_smallest_paper_that_holds_it(small, large):
    assert small[1]["paper"] in ("A4", "A3") and large[1]["paper"] in ("A3", "A2", "A1")
    w, h = small[1]["size"]
    assert (w, h) == pid.papers.SIZES[small[1]["paper"]]


def test_flow_goes_from_left_to_right(small):
    at = small[1]["places"]
    assert at["T-1"][0] < at["P-1"][0] < at["V-2"][0]


def test_lines_keep_to_the_grid_and_apart(large):
    runs = large[1]["runs"]
    seen = {}
    for name, path in runs.items():
        for (x0, y0), (x1, y1) in zip(path, path[1:]):
            assert x0 == x1 or y0 == y1, f"{name} runs at a slant"
            step = 1 if (x1, y1) > (x0, y0) else -1
            n = abs(x1 - x0) + abs(y1 - y0)
            for i in range(n):
                a = (x0 + step * i * (x1 != x0), y0 + step * i * (y1 != y0))
                b = (x0 + step * (i + 1) * (x1 != x0), y0 + step * (i + 1) * (y1 != y0))
                edge = tuple(sorted((a, b)))
                assert seen.setdefault(edge, name) == name, f"{name} lies on {seen[edge]}"


def test_only_symbols_that_are_used_are_explained(small, large):
    said = lambda s: {t for g in s[0].getElementsByTagName("g") if g.getAttribute("class") == "legend" for t in  # noqa: E731
                      ("".join(c.data for c in e.childNodes) for e in g.getElementsByTagName("text"))}
    assert {"Gate valve", "Check valve"} <= said(small) and "Ball valve" not in said(small) and "Control valve" not in said(small)
    assert {"Ball valve", "Control valve", "Instrument, in the field", "Instrument, on the panel", "Electric signal"} <= said(large)


def test_the_list_of_symbols_stays_in_the_frame_and_its_symbols_apart():
    want = plant()
    want["instruments"] = [{**i, "place": "dcs"} if i["place"] == "panel" else i for i in want["instruments"]]
    doc, _ = sheet(want)
    assert pidcheck.problems(doc.documentElement, want) == []
    word = next(t for t in doc.getElementsByTagName("text") if "control system" in t.firstChild.data)
    word.setAttribute("x", str(float(word.getAttribute("x")) + 40))
    assert any("control system" in p and "frame" in p for p in pidcheck.problems(doc.documentElement, want))


def test_the_same_diagram_is_drawn_the_same_twice(large):
    assert sheet(plant())[0].toxml() == large[0].toxml()


def test_equipment_with_nothing_joined_to_it_is_drawn_too():
    want = two_tanks()
    want["equipment"] += kinds(T_9="silo")
    assert pidcheck.problems(sheet(want)[0].documentElement, want) == []


def test_many_lines_at_one_vessel_get_a_nozzle_each():
    want = {"equipment": kinds(V_1="vessel", V_2="vessel"), "instruments": [], "signals": [], "lines": [line(f"P-{n}", "V-1", "V-2", "HV-" + str(n)) for n in range(1, 8)]}
    doc, drawn = sheet(want)
    assert pidcheck.problems(doc.documentElement, want) == [] and len({p[0] for p in drawn["runs"].values()}) == 7


@pytest.mark.parametrize("change, says", [
    (lambda w: w["lines"].append(line("P-9", "T-1", "T-7")), "P-9 goes to T-7, which isn't on the diagram"),
    (lambda w: w["lines"][0].update({"to": {"line": "P-55"}}), "P-101 goes to line P-55, which isn't on the diagram"),
    (lambda w: w["equipment"].append(w["equipment"][0]), "T-1 is there twice"),
    (lambda w: w["signals"].append({"from": "FT-9", "to": "HV-1", "kind": "electric"}), "a signal starts at FT-9, which isn't on the diagram"),
    (lambda w: w["equipment"][0].update(kind="rocket"), "rocket"),
    (lambda w: w["lines"][1].update({"to": {"line": "P-101"}}), "P-101 has no tee for P-102"),
])
def test_what_cannot_be_drawn_is_said(change, says):
    want = two_tanks()
    change(want)
    with pytest.raises(ValueError, match=re.escape(says)):
        sheet(want)


# --- the reader finds what is wrong

def spoiled(doc, do):
    root = minidom.parseString(doc.toxml()).documentElement
    do(root)
    return root


def texts(root, said):
    return [t for t in root.getElementsByTagName("text") if "".join(c.data for c in t.childNodes) == said]


def of(root, cls):
    return [e for e in root.getElementsByTagName("*") if cls in e.getAttribute("class").split()]


def say(root, old, new):
    for t in texts(root, old):
        t.firstChild.data = new


def shift(node, dx, dy):
    was = node.getAttribute("transform")
    node.setAttribute("transform", f"translate({dx} {dy}) {was}".strip())


def gone(node):
    node.parentNode.removeChild(node)


def swap(root, a, b):
    ta, tb = texts(root, a)[0], texts(root, b)[0]
    ta.firstChild.data, tb.firstChild.data = b, a


@pytest.mark.parametrize("do, says", [
    (lambda r: say(r, "V-1", "V-7"), "V-1"),
    (lambda r: swap(r, "HV-3", "CV-1"), "HV-3"),
    (lambda r: swap(r, "DN80-CW-106-A1", "DN80-CW-107-A1"), "P-106"),
    (lambda r: gone(texts(r, "HV-6")[0]), "HV-6"),
    (lambda r: gone(of(r, "run")[5]), "P-106"),
    (lambda r: shift(of(r, "run")[4], 0, 5), "P-105"),
    (lambda r: gone(of(r, "signal")[0]), "FT-1"),
    (lambda r: gone(of(r, "arrow")[0]), "arrow"),
    (lambda r: swap(r, "FT", "TT"), "FT-1"),
    (lambda r: gone(of(r, "dot")[0]), "tee"),
    (lambda r: shift(of(r, "valve")[0], 40, 40), "HV-1"),
    (lambda r: say(r, "Storage, sheet 2", "Storage, sheet 3"), "Storage, sheet 2"),
])
def test_a_wrong_sheet_is_seen(large, do, says):
    found = pidcheck.problems(spoiled(large[0], do), plant())
    assert found and any(says in f for f in found), found


def test_another_kind_of_valve_is_seen(large):
    want = plant()
    want["lines"][0]["parts"][1]["kind"] = "ball"
    assert any("HV-1" in f and "ball" in f for f in pidcheck.problems(large[0].documentElement, want))


def test_other_equipment_is_seen(large):
    want = plant()
    want["equipment"][0]["kind"] = "vessel"
    assert any("T-1" in f for f in pidcheck.problems(large[0].documentElement, want))


def test_words_on_words_are_seen(small):
    def do(root):
        t = texts(root, "HV-1")[0]
        other = texts(root, "CV-1")[0]
        for k in ("x", "y"):
            t.setAttribute(k, other.getAttribute(k))
    assert any("over" in f for f in pidcheck.problems(spoiled(small[0], do), two_tanks()))


def test_an_instrument_on_a_line_between_two_others_gets_its_room():
    want = {"equipment": kinds(V_1="vessel", V_2="vessel"), "signals": [], "instruments": [{"tag": "FT-1", "place": "field"}],
            "lines": [line("P-1", "V-1", "V-2", "HV-1"), line("P-2", "V-1", "V-2", tap("FT-1"), "HV-2", tee("P-4")), line("P-3", "V-1", "V-2", "HV-3"),
                      line("P-4", {"line": "P-2"}, {"sheet": "Drain"}, "HV-4")]}
    assert pidcheck.problems(sheet(want)[0].documentElement, want) == []


@pytest.mark.parametrize("kind", ["vessel", "column", "drum", "silo", "tank", "box"])
def test_lines_reach_the_outline_where_it_is_not_straight(kind):
    want = {"equipment": [*kinds(V_1=kind, V_2=kind)], "instruments": [], "signals": [], "lines": [line(f"P-{n}", "V-1", "V-2", "HV-" + str(n)) for n in range(1, 5)]}
    root = sheet(want)[0].documentElement
    assert pidcheck.problems(root, want) == []
    run = of(root, "run")[0]  # and a line that stops short of it is seen
    run.setAttribute("d", re.sub(r"M([\d.]+)", lambda m: f"M{float(m[1]) + 1:.3f}", run.getAttribute("d")))
    assert any("P-1 starts at nothing" in p for p in pidcheck.problems(root, want))


def test_a_name_stands_clearly_nearer_to_its_own_symbol():
    want = {"equipment": kinds(V_1="vessel", V_2="vessel"), "signals": [], "instruments": [],
            "lines": [line("P-1", "V-1", "V-2", "HV-1", {"kind": "reducer", "tag": "DN100 x DN80"}, {"kind": "control", "tag": "FV-1"}, {"kind": "reducer", "tag": "DN80 x DN100"})]}
    root = sheet(want)[0].documentElement
    assert pidcheck.problems(root, want) == []
    word = next(t for t in root.getElementsByTagName("text") if t.firstChild.data == "FV-1")  # half way to the next symbol
    first, valve, last = sorted((v.box for v in pidcheck.Sheet(root).parts if v.box[1] < 1e9), key=lambda b: b[0])[1:]
    word.setAttribute("x", str((valve[2] + last[0]) / 2))
    assert any("FV-1" in p for p in pidcheck.problems(root, want))


def test_the_main_line_runs_straight_through_and_flags_give_way():
    root = sheet(plant())[0].documentElement
    first, second = (next(r for r in pidcheck.Sheet(root).runs if any(abs(r[0][0] - e.box[2]) < 1 and pidcheck._off(r[0], (e.box[2], e.box[1]), (e.box[2], e.box[3])) < 1 for e in (s,)))
                     for s in sorted(pidcheck.Sheet(root).equipment, key=lambda e: (e.box[0], e.box[1]))[:2])
    assert len({round(p[1], 1) for p in (*first, *second)}) == 1, (first, second)  # tank, pump and exchanger, without a bend


def test_what_enters_an_exchanger_from_above_stands_above():
    root = sheet(plant())[0].documentElement
    s = pidcheck.Sheet(root)
    flag, pump = min(s.flags, key=lambda f: f.box[0]), sorted(s.equipment, key=lambda e: e.box[0])[1]
    assert flag.box[3] < pump.box[1]


def test_a_small_plant_with_a_way_back_and_a_control_valve_on_a_branch():
    want = {"equipment": [*kinds(E_0="box", E_1="filter", E_2="tank")], "signals": [],
            "instruments": [{"tag": t, "place": "field"} for t in ("PI-3", "FT-5", "PI-7")],
            "lines": [line("P-1", "E-0", "E-1", tee("P-4")), line("P-2", "E-0", "E-2", "CV-1", tee("P-3"), tap("PI-3"), "BV-2"),
                      line("P-3", {"line": "P-2"}, "E-0", tap("FT-5"), "CV-4"), line("P-4", {"line": "P-1"}, {"sheet": "Storage, sheet 2"}, tap("PI-7"), "FV-6")]}
    assert pidcheck.problems(sheet(want)[0].documentElement, want) == []


def station(back=False):
    """A pump's line with a control valve between two others, and a bypass round them that leaves it and comes back to it."""
    ends = ("to", "from") if back else ("from", "to")
    a, b = ({**tee("P-3"), "end": e} for e in ends)
    return {"equipment": kinds(V_1="vessel", P_1="pump", V_2="vessel"), "instruments": [{"tag": "FT-1", "place": "field"}, {"tag": "FIC-1", "place": "dcs"}],
            "signals": [{"from": "FT-1", "to": "FIC-1", "kind": "electric"}, {"from": "FIC-1", "to": "FV-1", "kind": "pneumatic"}],
            "lines": [line("P-1", "V-1", "P-1", "HV-1"), line("P-2", "P-1", "V-2", "CV-1", tap("FT-1"), a, "HV-2", "FV-1", "HV-3", b),
                      line("P-3", {"line": "P-2"}, {"line": "P-2"}, "GV-4", tag="FV-1 bypass DN80")]}


@pytest.mark.parametrize("back", [False, True])
def test_a_bypass_leaves_its_line_and_comes_back_to_it(back):
    want = station(back)
    root = sheet(want)[0].documentElement
    assert pidcheck.problems(root, want) == []
    said = pidcheck.problems(root, station(not back))  # it flows the other way
    assert any("P-2 carries" in p for p in said), said


def test_a_bypass_without_anything_on_it_and_two_of_them():
    want = station()
    want["lines"][2]["parts"] = []
    want["lines"][1]["parts"] += [{**tee("P-4"), "end": "from"}, {"kind": "gate", "tag": "HV-9"}, {**tee("P-4"), "end": "to"}]
    want["lines"].append(line("P-4", {"line": "P-2"}, {"line": "P-2"}, "GV-9"))
    assert pidcheck.problems(sheet(want)[0].documentElement, want) == []


def distillation():
    """A column with its condenser, drum and two pumps; the condenser takes four lines, two on its tube side and two on its shell side."""
    open_, tube, shell = {"sheet": "Open end"}, {"equipment": "E-101", "side": "tube"}, {"equipment": "E-101", "side": "shell"}
    return {"equipment": kinds(C_101="column", E_101="exchanger", V_101="drum", P_101="pump", P_102="pump"), "instruments": [], "signals": [],
            "lines": [line("P-201", open_, "C-101", "HV-1"), line("P-202", "C-101", shell), line("P-203", shell, "V-101"), line("P-204", "V-101", "P-101", "HV-2"),
                      line("P-205", "P-101", "C-101", "CV-1", "HV-3"), line("P-206", "C-101", "P-102"), line("P-207", "P-102", open_, "CV-2"),
                      line("P-208", {"sheet": "Cooling water in"}, tube), line("P-209", tube, {"sheet": "Cooling water out"})]}


@pytest.mark.parametrize("tag, name", [("E-101", ""), ("HX-1001AB", "Overhead condenser")])
def test_an_exchanger_takes_four_lines_the_tubes_across_and_the_shell_from_top_to_bottom(tag, name):
    want = json.loads(json.dumps(distillation()).replace("E-101", tag))
    next(e for e in want["equipment"] if e["tag"] == tag)["name"] = name
    doc, _ = sheet(want)
    assert pidcheck.problems(doc.documentElement, want) == []


def test_lines_on_the_wrong_side_of_an_exchanger_are_seen():
    want = json.loads(json.dumps(distillation()))  # no two lines share an end
    doc, _ = sheet(want)
    for ln in want["lines"]:
        for way in ("from", "to"):
            if "side" in ln[way]:
                ln[way]["side"] = {"tube": "shell", "shell": "tube"}[ln[way]["side"]]
    said = " ".join(pidcheck.problems(doc.documentElement, want))
    assert "P-202 meets the tube side of E-101 on the sheet" not in said and "P-202 meets the shell side of E-101 on the sheet, not its tube side" in said


def test_a_gauge_of_the_model_is_a_tap_on_its_line_in_its_place():
    import pidmodel
    pipe = {"kind": "pipe", "el": "a"}
    runs = [{"name": "P-1", "tag": "DN80-1", "meets": ("v", None), "pieces": [pipe, {"kind": "gauge", "el": "g", "name": "PI-101", "place": "field"}, {"kind": "valve", "el": "b", "valve": "gate", "name": "HV-1"},
                                                                              {"kind": "gauge", "el": "h", "name": "PT-102", "place": "field"}]}]
    want = pidmodel.netlist(runs, {"signals": [{"from": "PT-102", "to": "PIC-102"}], "instruments": [{"tag": "PIC-102", "place": "dcs"}]}, lambda e: "V-1", lambda e: "vessel")
    assert [p["tag"] for p in want["lines"][0]["parts"]] == ["PI-101", "HV-1", "PT-102"] and [i["tag"] for i in want["instruments"]] == ["PI-101", "PT-102", "PIC-102"]
    assert pidcheck.problems(sheet(want)[0].documentElement, want) == []
    lines = [{"name": "P-1", "tag": "DN80-1", "ends": [("equipment", "V-1"), ("open", None)], "pieces": [("gauge", "PI-101"), ("gate", "HV-1"), ("gauge", "PT-102")]}]
    assert pidcheck.from_model(lines, {"signals": want["signals"], "instruments": [{"tag": "PIC-102", "place": "dcs"}]}, {"V-1": "vessel"}) == want


def test_a_gauge_can_be_shown_on_the_panel_too():
    import pidmodel
    runs = [{"name": "P-1", "tag": "", "meets": ("v", None), "pieces": [{"kind": "gauge", "el": "g", "name": "PI-101"}]}]
    with pytest.raises(ValueError, match="PI-101"):
        pidmodel.netlist(runs, {"instruments": [{"tag": "PI-101", "line": "P-1"}]}, lambda e: "V-1", lambda e: "vessel")


def relieved():
    """A vessel with a relief valve on top, which blows off to a flare."""
    return {"equipment": kinds(V_1="vessel", PSV_1="relief", V_2="vessel"), "instruments": [], "signals": [],
            "lines": [line("P-1", "V-1", "V-2", "HV-1"), line("P-2", "V-1", "PSV-1"), line("P-3", "PSV-1", {"sheet": "To flare"})]}


def test_a_relief_valve_is_entered_from_below_and_left_to_the_side():
    want = relieved()
    doc, drawn = sheet(want)
    assert pidcheck.problems(doc.documentElement, want) == []
    (x0, y0), (x1, y1) = drawn["runs"]["P-2"][-2:]
    assert x0 == x1 and y1 < y0, "the line comes up into it"
    (x0, y0), (x1, y1) = drawn["runs"]["P-3"][:2]
    assert y0 == y1 and x1 > x0


def test_a_relief_valve_the_wrong_way_round_is_seen():
    want = relieved()
    root = sheet(want)[0].documentElement
    want["lines"][1]["to"], want["lines"][2]["from"] = want["lines"][2]["to"], want["lines"][1]["from"]
    assert pidcheck.problems(root, want) != []
    want = relieved()
    want["equipment"][1]["kind"] = "filter"
    assert any("PSV-1" in p for p in pidcheck.problems(root, want))


def test_two_lines_into_a_relief_valve_are_refused():
    want = relieved()
    want["lines"].append(line("P-4", "V-2", "PSV-1"))
    with pytest.raises(ValueError, match="PSV-1"):
        sheet(want)


def test_four_lines_without_their_sides_are_refused():
    want = distillation()
    for ln in want["lines"]:
        for way in ("from", "to"):
            ln[way].pop("side", None)
    with pytest.raises(ValueError, match="E-101 has 4 lines"):
        sheet(want)
