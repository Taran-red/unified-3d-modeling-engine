"""The sheets of an electrical diagram, read back from their lines and words alone: every fault that is planted on one must be named."""
import copy
import csv
import re
import sys

import pytest
from test_elec_rules import JOB, random_panel

from unified_3d_modeling_engine import schema
from unified_3d_modeling_engine.state import ROOT

sys.path[:0] = [str(ROOT / "sidecar")]
import elecdrawing  # noqa: E402
import elecnet  # noqa: E402
import elecsheet  # noqa: E402


def draw(job, folder):
    net = elecnet.build(job)
    folder.mkdir(parents=True, exist_ok=True)
    for s in elecsheet.sheets(job, net):
        (folder / s["file"]).write_text(s["svg"], encoding="utf-8")
    elecsheet.write_lists(net, folder)
    return folder


def problems(folder, job):
    return [p for found, _ in elecdrawing.check(folder, job).values() for p in found]


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    return draw(JOB, tmp_path_factory.mktemp("panel"))


def test_the_panel_reads_as_the_job_says(drawn):
    out = elecdrawing.check(drawn, JOB)
    assert {k: v for k, (v, _) in out.items() if v} == {}
    assert set(out) == {"symbols", "wiring", "behaviour", "ratings", "references", "single_line", "lists", "readable"}
    assert out["wiring"][1]["wires"] > 80 and out["symbols"][1]["devices"] > 25


@pytest.mark.parametrize("seed", range(100, 124))
def test_random_panels_read_as_their_jobs_say(seed, tmp_path):
    job = random_panel(seed)
    if schema.check(copy.deepcopy(job)):
        pytest.skip("a contactor can't hold what this one asks for")
    assert problems(draw(job, tmp_path / "p"), job) == []


def words(said, new, nth=0):
    def change(svg):
        at = [m.start() for m in re.finditer(re.escape(f">{said}<"), svg)]
        assert len(at) > nth, said
        return svg[:at[nth]] + f">{new}<" + svg[at[nth] + len(said) + 2:]
    return change


def swapped(a, b):
    def change(svg):
        assert f">{a}<" in svg and f">{b}<" in svg
        return svg.replace(f">{a}<", ">\0<", 1).replace(f">{b}<", f">{a}<", 1).replace(">\0<", f">{b}<", 1)
    return change


def gone(pattern, nth=0):
    def change(svg):
        m = list(re.finditer(pattern, svg))
        assert len(m) > nth, pattern
        return svg[:m[nth].start()] + svg[m[nth].end():]
    return change


POWER, CONTROL, LINE = "drawing-power-1.svg", "drawing-control-1.svg", "drawing-single-line-1.svg"
DOT = r'<circle class="dot"[^>]*/>'


@pytest.mark.parametrize("file, change, says", [
    (POWER, words("-K1", "-K7"), "-K7"),
    (POWER, swapped("-K3.2", "-K3.3"), "-K3"),
    (POWER, words("20 A", "25 A"), "20 A"),
    (POWER, words("12-18 A", "12-16 A"), "12-18 A"),
    (POWER, words("121", "122"), "122"),
    (POWER, words("4 x 2.5 mm²", "4 x 1.5 mm²"), "-W1"),
    (POWER, words("/4.1", "/4.2"), "/4.2"),
    (POWER, words("/3", "/4"), "/4"),
    (POWER, words("7.5 kW, 15 A", "7.5 kW, 16 A"), "15 A"),
    (POWER, words("U", "V"), "-M1"),
    (POWER, gone(DOT, 20), "without a dot"),
    (POWER, gone(r'<path class="power" d="M140\.000,30\.000[^>]*/>'), "-Q1"),
    (POWER, gone(r'<g class="u3d-electrical"><path class="line" d="M140\.000,88\.000.*?</g>'), "-K1"),
    (CONTROL, words("13", "23"), "-S1.2"),
    (CONTROL, words("Low level", "High level"), "Low level"),
    (CONTROL, gone(DOT, 9), "without a dot"),
    (CONTROL, words("13-14 /4.2", "13-14 /4.3"), "13-14"),
    (CONTROL, gone(r"<text[^>]*>33-34 /4\.7</text>"), "33-34"),
    (CONTROL, words("-X2:1", "-X2:2"), "-X2:2"),
    (CONTROL, words("8 s", "9 s"), "8 s"),
    (CONTROL.replace("control", "power"), gone(r"<text[^>]*>3~</text>"), "motor"),
    (LINE, gone(r"<text[^>]*>M</text>", 2), "motor"),
    (POWER, gone(r'<g class="u3d-electrical"><path class="solid".*?</g>'), "3"),
    (LINE, swapped("M", "3~"), "motor"),
    ("drawing-wires-1.svg", gone(r"<text[^>]*>From</text>", 2), "headings"),
    ("drawing-wires-1.svg", words("Cable", "Core", 1), "headings"),
    (LINE, words("80 A", "63 A"), "80 A"),
    (LINE, words("K-301", "K-302"), "K-301"),
    (LINE, words("-F2", "-F3"), "-F2"),
    (LINE, words("5 x 35 mm²", "4 x 35 mm²"), "-W0"),
    ("drawing-wires-1.svg", words("111", "112"), "wires.csv"),
    ("drawing-parts-1.svg", words("3P 18 A, 3 NO", "3P 25 A, 3 NO"), "parts.csv")])
def test_a_fault_on_a_sheet_is_named(file, change, says, drawn, tmp_path):
    for p in drawn.iterdir():
        (tmp_path / p.name).write_bytes(p.read_bytes())
    svg = (tmp_path / file).read_text(encoding="utf-8")
    new = change(svg)
    assert new != svg
    (tmp_path / file).write_text(new, encoding="utf-8")
    found = problems(tmp_path, JOB)
    assert any(says in p for p in found), found[:6]


@pytest.mark.parametrize("name, change, says", [
    ("wires", lambda rows: rows.pop(5), "wires.csv"),
    ("wires", lambda rows: rows[30].__setitem__(1, "-K1:4"), "wires.csv"),
    ("terminals", lambda rows: rows[8].__setitem__(5, "-M2:U"), "terminals.csv"),
    ("terminals", lambda rows: rows.pop(9), "terminals.csv"),
    ("cables", lambda rows: rows[2].__setitem__(3, "4 x 4 mm²"), "cables.csv"),
    ("cables", lambda rows: rows[2].__setitem__(7, "3"), "cables.csv"),
    ("parts", lambda rows: rows[4].__setitem__(2, "3P 1 A"), "parts.csv"),
    ("parts", lambda rows: rows.pop(6), "parts.csv")])
def test_a_fault_in_a_list_is_named(name, change, says, drawn, tmp_path):
    for p in drawn.iterdir():
        (tmp_path / p.name).write_bytes(p.read_bytes())
    with open(tmp_path / f"{name}.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    change(rows)
    with open(tmp_path / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    found = problems(tmp_path, JOB)
    assert any(says in p for p in found), found[:6]


def test_a_sheet_that_is_missing_is_named(drawn, tmp_path):
    for p in drawn.iterdir():
        if p.name != "drawing-power-2.svg":
            (tmp_path / p.name).write_bytes(p.read_bytes())
    assert any("sheet 3" in p for p in problems(tmp_path, JOB))


def test_a_delayed_contact_holds_back_the_way_it_moves():
    """IEC 60617: the movement towards the arc's centre is the slow one. A contact moves to the right when it is operated, so an on-delay's arc has its centre on the right."""
    for kind in ("no_delay", "nc_delay"):
        arc = next(q for q in elecsheet.SYMBOLS[kind]["lines"] if len(q) > 4)
        assert min(x for x, _ in arc) < arc[0][0] - 0.3 and min(x for x, _ in arc) < arc[-1][0] - 0.3


def test_the_longest_names_that_a_job_may_have_still_fit(tmp_path):
    job = copy.deepcopy(JOB)
    job["panel"]["name"] = "Motor control centre of the raw material"
    job["supply"]["from"] = "Main low voltage board 2"
    for n, f in enumerate(job["feeders"], 1):
        old, f["tag"] = f["tag"], f"LCV-1100{n}A"
        f["name"] = "Raw meal silo aeration 1"
        for g in job["feeders"]:
            for w in g.get("interlocks", ()):
                if w.get("feeder") == old:
                    w["feeder"] = f["tag"]
                if "tag" in w:
                    w |= {"tag": f"ZSL-1100{n}AB", "name": "Safety pull cord 1"}
        f["cable"] = {**f["cable"], "type": "NYCWY 0.6/1 kV screened"}
    assert schema.check(copy.deepcopy(job)) == []
    assert problems(draw(job, tmp_path / "p"), job) == []
