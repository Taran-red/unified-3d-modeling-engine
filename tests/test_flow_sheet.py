"""The flow diagram's sheet (sidecar/flowsheet.py) read back by its own check (sidecar/flowcheck.py), which shares no code with it."""
import copy
import random
import re
import sys
from pathlib import Path
from xml.dom import minidom

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "sidecar"), str(ROOT / "blender"), str(ROOT / "tests")]
import flowcheck  # noqa: E402
import flowsheet  # noqa: E402
from test_flow_rules import JOB  # noqa: E402

from unified_3d_modeling_engine import schema  # noqa: E402


def drawn(job):
    ready, problems = schema.prepare(job)
    assert problems == []
    return ready, flowsheet.sheet(ready)


def wrong(job, svg):
    return " | ".join(p for v in flowcheck.problems(minidom.parseString(svg.encode("utf-8")).documentElement, job).values() for p in v)


BLOCK = {**JOB, "diagram": {"name": "Benzene plant", "kind": "block"},
         "equipment": [{"tag": "Reaction", "reaction": True}, {"tag": "Gas separation"}, {"tag": "Benzene distillation"}],
         "streams": [{"number": n, "name": name, "from": a, "to": b, "components_kg_h": c} for n, name, a, b, c in (
             ("1", "Toluene", {"sheet": "Toluene"}, {"equipment": "Reaction"}, {"Toluene": 10000}), ("2", "Hydrogen", {"sheet": "Hydrogen"}, {"equipment": "Reaction"}, {"Hydrogen": 820}),
             ("3", "Mixture", {"equipment": "Reaction"}, {"equipment": "Gas separation"}, {"Benzene": 8210, "Mixed gas": 2610}), ("4", "Mixed gas", {"equipment": "Gas separation"}, {"sheet": "Fuel gas"}, {"Mixed gas": 2610}),
             ("5", "Raw benzene", {"equipment": "Gas separation"}, {"equipment": "Benzene distillation"}, {"Benzene": 8210}), ("6", "Benzene", {"equipment": "Benzene distillation"}, {"sheet": "Benzene"}, {"Benzene": 8210}))]}


@pytest.mark.parametrize("job", [JOB, BLOCK], ids=["process", "block"])
def test_a_sheet_says_what_was_asked(job):
    ready, svg = drawn(job)
    assert wrong(ready, svg) == ""


def test_the_table_names_every_stream_with_its_flow_and_conditions():
    _, svg = drawn(JOB)
    words = re.findall(r">([^<]+)</text>", svg)
    for said in ("Stream", "Pumped feed", "Flow, kg/h", "Ethanol, kg/h", "5000", "4460", "25", "0.2", "liquid", "Ethanol column", "Feed pump"):
        assert said in words
    assert words.count("700") == 2


def test_a_thin_line_is_a_utility():
    ready, svg = drawn(JOB)
    assert svg.count("run thin") == 2
    assert "stream 4" in wrong(ready, svg.replace("run thin", "run", 1))


def ends(svg):
    """{stream: (where its line starts, where it ends)}"""
    s = flowcheck.pidcheck.Sheet(minidom.parseString(svg.encode("utf-8")).documentElement)
    return s, {d.tag: next((r[0], r[-1]) for r in s.runs if flowcheck.pidcheck._along(r, d.mid)[1] < 0.3) for d in s.streams}


def column(svg):
    s, at = ends(svg)
    return next(e.box for e in s.equipment if flowcheck.pidcheck.equipment_kind(e) == "column"), at


def test_vapour_leaves_a_column_at_its_top_and_liquid_at_its_bottom():
    job = copy.deepcopy(JOB)
    job["streams"][5]["phase"], job["streams"][6]["phase"] = "vapour", "liquid"
    ready, svg = drawn(job)
    (_, y0, _, y1), at = column(svg)
    assert abs(at["6"][0][1] - y0) < 0.1 and abs(at["7"][0][1] - y1) < 0.1 and wrong(ready, svg) == ""


def test_the_job_may_say_where_a_stream_meets_its_equipment():
    job = copy.deepcopy(JOB)
    job["streams"][2]["to"]["at"], job["streams"][6]["from"]["at"] = "top", "bottom"
    ready, svg = drawn(job)
    (_, y0, _, y1), at = column(svg)
    assert abs(at["3"][1][1] - y0) < 0.1 and abs(at["7"][0][1] - y1) < 0.1 and wrong(ready, svg) == ""
    turned = copy.deepcopy(ready)
    turned["streams"][2]["to"]["at"], turned["streams"][6]["from"]["at"] = "bottom", "top"
    assert "stream 3" in wrong(turned, svg) and "stream 7" in wrong(turned, svg)


def swap(svg, a, b):
    return svg.replace(f">{a}<", ">@<").replace(f">{b}<", f">{a}<").replace(">@<", f">{b}<")


def first(svg, a, b):
    assert a in svg
    return svg.replace(a, b, 1)


@pytest.mark.parametrize("fault", [
    lambda s: swap(s, "P-101", "T-101"), lambda s: swap(s, "Feed pump", "Feed heater"), lambda s: first(s, ">4460<", ">4406<"), lambda s: first(s, ">Pumped feed<", ">Pumped food<"),
    lambda s: first(s, ">liquid<", ">vapour<"), lambda s: first(s, ">25<", ">52<"), lambda s: first(s, ">Fermentation<", ">Boiler house<"), lambda s: first(s, ">Water, kg/h<", ">Ethanol, kg/h<"),
    lambda s: re.sub(r'<path class="arrow"[^>]*/>', "", s, count=1), lambda s: re.sub(r'<g class="stream[^"]*">.*?</g>', "", s, count=1), lambda s: re.sub(r'<path class="run"[^>]*/>', "", s, count=1),
    lambda s: first(s, 'data-field="title"', 'data-field="client"')],
    ids=["tags", "names", "flow", "stream name", "phase", "temperature", "flag", "component", "arrow", "diamond", "line", "title"])
def test_a_fault_on_the_sheet_is_found(fault):
    ready, svg = drawn(JOB)
    bad = fault(svg)
    assert bad != svg and wrong(ready, bad)


def test_two_diamonds_changed_round_are_found():
    ready, svg = drawn(JOB)
    parts = re.split(r'(<g class="stream[^"]*">.*?</g>)', svg)
    parts[1], parts[3] = (re.sub(r">(\d)<", f">{n}<", parts[k]) for k, n in ((1, re.search(r">(\d)<", parts[3])[1]), (3, re.search(r">(\d)<", parts[1])[1])))
    assert wrong(ready, "".join(parts))


def plant(seed, blocks=False):
    """A random plant that adds up: a main line with side streams, ways back, exchangers with a utility, and mixers."""
    r = random.Random(seed)
    names = r.sample(["Water", "Ethanol", "Salt", "Benzene", "Toluene", "Hydrogen"], r.randint(1, 4))
    n, equipment, streams, flow = r.randint(2, 7), [], [], {c: r.choice([1, 10, 100]) * r.uniform(1, 99) for c in names}

    def add(a, b, f, **more):
        k = len(streams) + 1
        streams.append({"number": str(k), "name": f"{r.choice(['Feed', 'Product', 'Waste', 'Recycle gas'])} {k}", "from": a, "to": b, "components_kg_h": dict(f), **more})
        if r.random() < 0.7:
            streams[-1].update(phase=r.choice(["liquid", "vapour", "mixed", "slurry"]), temperature_c=round(r.uniform(-40, 400), 1), pressure_barg=round(r.uniform(-0.5, 60), 2))
    add({"sheet": "Tank farm"}, {"equipment": "U-1"}, flow)
    back = r.choice([None, r.randint(1, n - 1)]) if n > 2 else None
    loop = {c: v * r.uniform(0.1, 0.8) for c, v in flow.items()}
    for k in range(1, n + 1):
        kind = "vessel" if back in (k, None) and r.random() < 0.3 or k in (back, n) else r.choice(["pump", "exchanger", "column", "drum", "tank", "filter", "box", "compressor"])
        side = {"side": "tube"} if kind == "exchanger" else {}
        equipment.append({"tag": f"U-{k}", "kind": kind, **({"name": r.choice(["Main unit", "Buffer", "Cooler for the product"])} if r.random() < 0.6 else {})})
        streams[-1]["to"].update(side)
        if k == back:
            flow = {c: flow[c] + loop[c] for c in flow}
        if side:
            q = r.uniform(50, 5000)
            add({"sheet": "Cooling water"}, {"equipment": f"U-{k}", "side": "shell"}, {"Water": q}, utility=True)
            add({"equipment": f"U-{k}", "side": "shell"}, {"sheet": "Cooling water back"}, {"Water": q}, utility=True)
        elif kind not in ("pump", "compressor") and r.random() < 0.5:
            part = {c: v * r.uniform(0.05, 0.15) for c, v in flow.items()}
            add({"equipment": f"U-{k}"}, {"sheet": f"Side {k}"}, part)
            flow = {c: flow[c] - part[c] for c in flow}
        if back and k == n:
            loop_ = {c: min(loop[c], flow[c] * 0.9) for c in flow}
            add({"equipment": f"U-{k}"}, {"equipment": f"U-{back}"}, loop_)
            streams[-1]["components_kg_h"] = loop_
            flow = {c: flow[c] - loop_[c] for c in flow}
            missing = {c: loop[c] - loop_[c] for c in flow}
            if sum(missing.values()) > 1e-9:  # what the way back can't bring comes from outside
                add({"sheet": "Make-up"}, {"equipment": f"U-{back}"}, missing)
        add({"equipment": f"U-{k}", **side}, {"equipment": f"U-{k + 1}"} if k < n else {"sheet": "Sales"}, flow)
    for e in equipment:  # some of them met at the top or at the bottom
        for at in ("top", "bottom"):
            near = [s[w] for s in streams for w in ("from", "to") if s[w].get("equipment") == e["tag"] and "at" not in s[w]]
            if e["kind"] not in ("pump", "compressor", "exchanger") and near and r.random() < 0.3:
                r.choice(near)["at"] = at
    if blocks:
        equipment = [{"tag": e["tag"]} for e in equipment]
        for s in streams:
            for w in ("from", "to"):
                s[w].pop("side", None)
    return {**copy.deepcopy(JOB), "diagram": {"name": f"Plant {seed}", "kind": "block" if blocks else "process"}, "equipment": equipment, "streams": streams, "outputs": {"drawing": {"paper": r.choice(["A4", "A3", "A2"])}}}


@pytest.mark.parametrize("seed", range(24))
def test_random_plants_are_drawn_as_asked(seed):
    ready, svg = drawn(plant(seed, blocks=seed % 4 == 3))
    assert wrong(ready, svg) == ""
