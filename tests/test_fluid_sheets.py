"""The sheets of a hydraulic or pneumatic diagram, read back from their lines and words alone: every fault that is planted on one must be named."""
import csv
import re
import sys
from xml.dom import minidom

import pytest
from test_fluid_rules import AIR, FULL, JOB, random_circuit

from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import fluiddrawing  # noqa: E402
import make_fluid  # noqa: E402

CIRCUIT = "drawing-circuit-1.svg"


def draw(job, folder):
    folder.mkdir(parents=True, exist_ok=True)
    make_fluid.draw(job, folder)
    return folder


def problems(folder, job):
    return [p for found, _ in fluiddrawing.check(folder, job).values() for p in found]


@pytest.fixture(scope="module")
def oil(tmp_path_factory):
    return draw(FULL, tmp_path_factory.mktemp("oil"))


@pytest.fixture(scope="module")
def air(tmp_path_factory):
    return draw(AIR, tmp_path_factory.mktemp("air"))


@pytest.mark.parametrize("job", [JOB, FULL, AIR], ids=["press", "full", "air"])
def test_a_circuit_reads_as_the_job_says(job, tmp_path):
    out = fluiddrawing.check(draw(job, tmp_path / "c"), job)
    assert {k: v for k, (v, _) in out.items() if v} == {}
    assert set(out) == {"symbols", "wiring", "words", "behaviour", "lists", "readable"}
    assert out["symbols"][1]["components"] > 20 and out["wiring"][1]["lines"] > 12


@pytest.mark.parametrize("seed", range(500, 530))
def test_random_circuits_read_as_their_jobs_say(seed, tmp_path):
    job = random_circuit(seed)
    assert problems(draw(job, tmp_path / "c"), job) == []


class Page:
    """A sheet that is about to get a fault."""

    def __init__(self, folder):
        self.doc = minidom.parse(str(folder / CIRCUIT))
        self.groups = {}
        for g in self.doc.getElementsByTagName("g"):
            self.groups.setdefault(g.getAttribute("class"), []).append(g)
        self.symbols = self.groups["u3d-electrical"]
        self.wires = [e for g in self.groups["u3d-wire"] for e in g.childNodes if e.nodeName == "path"]

    def symbol(self, kind, nth=0):
        return [g for g in self.symbols if fluiddrawing.Symbol(g).kind == kind][nth]

    def word(self, said, nth=0):
        return [t for t in self.doc.getElementsByTagName("text") if t.firstChild and t.firstChild.data == said][nth]


def take(e):
    e.parentNode.removeChild(e)


def shift(e, dx, dy):
    if e.nodeName == "path":
        e.setAttribute("d", re.sub(r"(-?[\d.]+),(-?[\d.]+)", lambda m: f"{float(m[1]) + dx:.3f},{float(m[2]) + dy:.3f}", e.getAttribute("d")))
        return
    for k, d in (("cx", dx), ("cy", dy)) if e.nodeName == "circle" else (("x", dx), ("y", dy)):
        e.setAttribute(k, f"{float(e.getAttribute(k)) + d:.3f}")


def move(g, dx, dy):
    for e in g.childNodes:
        shift(e, dx, dy)


def flip(g):
    """Upside down round its middle."""
    y = fluiddrawing.Symbol(g).y
    for e in g.childNodes:
        if e.nodeName == "circle":
            e.setAttribute("cy", f"{2 * y - float(e.getAttribute('cy')):.3f}")
        else:
            e.setAttribute("d", re.sub(r"(-?[\d.]+),(-?[\d.]+)", lambda m: f"{m[1]},{2 * y - float(m[2]):.3f}", e.getAttribute("d")))


def swap(p, a, b):
    a, b = p.word(a), p.word(b)
    a.firstChild.data, b.firstChild.data = b.firstChild.data, a.firstChild.data


def say(p, old, new):
    p.word(old).firstChild.data = new


def after(folder, job, fault, tmp_path):
    p = Page(folder)
    fault(p)
    for f in folder.iterdir():
        (tmp_path / f.name).write_bytes(f.read_bytes())
    (tmp_path / CIRCUIT).write_text(p.doc.documentElement.toxml(), encoding="utf-8")
    return problems(tmp_path, job)


OIL = {
    "the pump's check valve is turned round": (lambda p: flip(p.symbol("check", -1)), "pressure"),
    "a throttle's check valve is turned round": (lambda p: flip(p.symbol("check")), "throttle"),
    "the relief valve is gone": (lambda p: take(p.symbol("relief")), "0V1"),
    "the relief valve's pilot line is gone": (lambda p: take([e for e in p.symbol("relief").childNodes if e.getAttribute("class") == "link"][0]), "isn't one"),
    "the drain cock is drawn open": (lambda p: [e.setAttribute("class", "") for e in p.symbol("shutoff", 1).childNodes], "0V4"),
    "the relief valve's adjusting arrow has lost its shaft": (lambda p: shift(p.symbol("relief").childNodes[5], 0, 4), "isn't one"),
    "a throttle's arrowhead is off its line": (lambda p: shift(p.symbol("restrictor").childNodes[4], 0, 4), "isn't one"),
    "a coil has another valve's tag": (lambda p: swap(p, "1M1", "2M1"), "1M1"),
    "a valve has its coil's tag": (lambda p: swap(p, "2V1", "2M1"), "2"),
    "ports A and B change places": (lambda p: swap(p, "A", "B"), "1V1"),
    "a coil's tag stands off": (lambda p: shift(p.word("3M1"), -14, 0), "3M1"),
    "the relief valve says another pressure": (lambda p: say(p, "160 bar", "210 bar"), "210 bar"),
    "an actuator has another one's name": (lambda p: swap(p, "Clamp", "Turntable"), "2A1"),
    "a name stands off": (lambda p: shift(p.word("Clamp"), 14, 0), "2A1"),
    "a pilot line is drawn as a pressure line": (lambda p: [e.setAttribute("class", "") for e in p.wires if e.getAttribute("class") == "pilot"], "pilot"),
    "a limit switch is gone": (lambda p: take(p.symbol("switch", 1)), "1S2"),
    "the motor says G": (lambda p: say(p, "M", "G"), "not M"),
    "a cylinder has lost its spring": (lambda p: take([e for e in p.symbol("cylinder", 1).childNodes if len(e.getAttribute("d")) > 100][0]), "2A1"),
    "a line has slipped off a cylinder's port": (lambda p: move(p.symbol("cylinder"), 0, -3), "1A1"),
    "a valve's box is empty": (lambda p: [take(e) for e in list(p.symbol("valve").childNodes)[3:5]], "1V1"),
    "an arrow in a valve points the wrong way": (lambda p: take([e for e in p.symbol("valve", 1).childNodes if e.getAttribute("class") == "solid"][0]), "2V1"),
}
AIR_FAULTS = {
    "the shut-off valve has lost its lever": (lambda p: take(p.symbol("lever")), "0V1"),
    "the regulator is turned round": (lambda p: [e.setAttribute("d", re.sub(r"(-?[\d.]+),", lambda m: f"{248 - float(m[1]):.3f},", e.getAttribute("d"))) for e in p.symbol("regulator").childNodes], "the air gets to no valve"),
    "an exhaust is gone": (lambda p: take(p.symbol("exhaust")), "1Z1"),
    "the filter and the lubricator change places": (lambda p: (move(p.symbol("filter"), 74, 0), move(p.symbol("lubricator"), -74, 0)), "0Z"),
    "the exhausts' numbers change places": (lambda p: swap(p, "5", "3"), "1V1"),
    "the air comes from somewhere else": (lambda p: say(p, AIR["supply"]["from"], "Bottle"), "Bottle"),
}


@pytest.mark.parametrize("name", OIL)
def test_a_fault_on_a_hydraulic_sheet_is_named(name, oil, tmp_path):
    fault, said = OIL[name]
    found = after(oil, FULL, fault, tmp_path)
    assert any(said in p for p in found), found


@pytest.mark.parametrize("name", AIR_FAULTS)
def test_a_fault_on_a_pneumatic_sheet_is_named(name, air, tmp_path):
    fault, said = AIR_FAULTS[name]
    found = after(air, AIR, fault, tmp_path)
    assert any(said in p for p in found), found


@pytest.mark.parametrize("medium", ["oil", "air"])
@pytest.mark.parametrize("what", ["symbols", "wires", "words"])
def test_nothing_can_go_missing_unseen(medium, what, request, tmp_path):
    """Each symbol, line and word of the circuit in turn."""
    folder, job = request.getfixturevalue(medium), {"oil": FULL, "air": AIR}[medium]

    def things(p):
        if what != "words":
            return getattr(p, what)
        return [t for g in p.groups["u3d-electrical-words"] for t in g.getElementsByTagName("text") if t.getAttribute("class") not in ("grid", "note")]
    unseen = []
    for k in range(len(things(Page(folder)))):
        gone = []

        def fault(p, k=k, gone=gone):
            e = things(p)[k]
            gone.append(e.firstChild.data if what == "words" else e.toxml()[:90])
            take(e)
        if not after(folder, job, fault, tmp_path):
            unseen += gone
    assert unseen == []


def rewrite(folder, name, change):
    with open(folder / name, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    change(rows)
    with open(folder / name, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


@pytest.mark.parametrize("name, change, said", [
    ("components.csv", lambda r: r.pop(3), "components.csv lacks"),
    ("components.csv", lambda r: r[1].__setitem__(2, "9 l/min"), "9 l/min"),
    ("components.csv", lambda r: [v.__setitem__(1, "One-way throttle: slows it when it retracts") for v in r if v[0] == "1V4"], "1V4"),
    ("axes.csv", lambda r: r[1].__setitem__(2, "99 kN"), "99 kN"),
    ("axes.csv", lambda r: r.pop(), "row for each axis"),
])
def test_a_fault_in_a_list_is_named(name, change, said, tmp_path):
    folder = draw(FULL, tmp_path / "c")
    rewrite(folder, name, change)
    assert any(said in p for p in problems(folder, FULL))


def test_a_missing_sheet_is_named(tmp_path):
    folder = draw(FULL, tmp_path / "c")
    (folder / "drawing-components-1.svg").unlink()
    assert any("sheet 2 of 3 is missing" in p for p in problems(folder, FULL))
