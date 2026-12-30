"""Flow diagram jobs (unified_3d_modeling_engine/flowjob.py): what is refused before a run, above all flows that don't add up."""
import copy
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from unified_3d_modeling_engine import schema  # noqa: E402

JOB = {"schema_version": 1, "job_id": "t-flow-r1", "document_type": "flow_diagram", "description": "A column with its feed heater",
       "diagram": {"name": "Ethanol column", "kind": "process"},
       "equipment": [{"tag": "P-101", "kind": "pump", "name": "Feed pump"}, {"tag": "E-101", "kind": "exchanger", "name": "Feed heater"},
                     {"tag": "T-101", "kind": "column", "name": "Ethanol column"}],
       "streams": [
           {"number": "1", "name": "Feed", "from": {"sheet": "Fermentation"}, "to": {"equipment": "P-101"}, "phase": "liquid", "temperature_c": 25, "pressure_barg": 0.2, "components_kg_h": {"Ethanol": 500, "Water": 4500}},
           {"number": "2", "name": "Pumped feed", "from": {"equipment": "P-101"}, "to": {"equipment": "E-101", "side": "tube"}, "components_kg_h": {"Ethanol": 500, "Water": 4500}},
           {"number": "3", "name": "Hot feed", "from": {"equipment": "E-101", "side": "tube"}, "to": {"equipment": "T-101"}, "components_kg_h": {"Ethanol": 500, "Water": 4500}},
           {"number": "4", "name": "Steam", "utility": True, "from": {"sheet": "Steam"}, "to": {"equipment": "E-101", "side": "shell"}, "flow_kg_h": 700},
           {"number": "5", "name": "Condensate", "utility": True, "from": {"equipment": "E-101", "side": "shell"}, "to": {"sheet": "Boiler house"}, "flow_kg_h": 700},
           {"number": "6", "name": "Ethanol", "from": {"equipment": "T-101"}, "to": {"sheet": "Storage"}, "components_kg_h": {"Ethanol": 490, "Water": 40}},
           {"number": "7", "name": "Stillage", "from": {"equipment": "T-101"}, "to": {"sheet": "Effluent"}, "components_kg_h": {"Ethanol": 10, "Water": 4460}}],
       "outputs": {"drawing": True}}


def job(**changes):
    return {**copy.deepcopy(JOB), **changes}


def said(j):
    return " | ".join(schema.check(j))


def test_a_diagram_that_adds_up_may_run():
    assert schema.check(JOB) == []


def test_flows_that_do_not_add_up_are_refused_with_the_figures():
    j = job()
    j["streams"][6]["components_kg_h"]["Water"] = 4000
    assert "T-101" in said(j) and "5000" in said(j) and "4540" in said(j)


def test_a_component_that_changes_is_refused_unless_the_equipment_reacts():
    j = job()
    j["streams"][5]["components_kg_h"] = {"Ethanol": 460, "Water": 70}
    assert "T-101" in said(j) and "Ethanol" in said(j)
    j["equipment"][2]["reaction"] = True
    assert said(j) == ""


def test_each_side_of_an_exchanger_adds_up_on_its_own():
    j = job()
    j["streams"][4]["flow_kg_h"] = 600
    assert "E-101" in said(j) and "shell" in said(j)


def test_equipment_that_nothing_leaves_must_be_storage():
    j = job(equipment=[{"tag": "TK-1", "kind": "tank"}], streams=[{"number": "1", "name": "In", "from": {"sheet": "A"}, "to": {"equipment": "TK-1"}, "flow_kg_h": 5}])
    assert "TK-1" in said(j) and "storage" in said(j)
    j["equipment"][0]["storage"] = True
    assert said(j) == ""


def test_a_stream_without_a_flow_leaves_its_equipment_unchecked_and_says_so():
    j = job()
    del j["streams"][4]["flow_kg_h"]
    assert said(j) == ""
    report = schema.report(j)
    assert any("E-101" in n and "5" in n for n in report["not_balanced"])


@pytest.mark.parametrize("change, words", [
    (lambda j: j["streams"][1].update(number="1"), "stream 1"), (lambda j: j["equipment"][1].update(tag="P-101"), "P-101"),
    (lambda j: j["streams"][0]["to"].update(equipment="P-999"), "P-999"), (lambda j: j["streams"][1]["to"].pop("side"), "E-101"),
    (lambda j: j["streams"][2]["to"].update(side="tube"), "T-101"), (lambda j: j["streams"][0].update(flow_kg_h=4000), "stream 1"),
    (lambda j: j["equipment"].append({"tag": "V-9", "kind": "vessel"}), "V-9"), (lambda j: j["equipment"][0].update(kind="box car"), "box car"),
    (lambda j: j["streams"][0].update(to={"sheet": "Elsewhere"}), "stream 1"), (lambda j: j["streams"][0]["to"].update(at="top"), "P-101"),
    (lambda j: [j["streams"][k]["from"].update(at="top") for k in (5, 6)], "T-101")])
def test_what_can_not_be_drawn_is_refused(change, words):
    j = job()
    change(j)
    assert words in said(j)


def test_a_block_diagram_has_blocks_and_no_symbols():
    j = job(diagram={"name": "Plant", "kind": "block"}, equipment=[{"tag": "Reaction", "reaction": True}, {"tag": "Separation"}],
            streams=[{"number": "1", "name": "Toluene", "from": {"sheet": "Toluene"}, "to": {"equipment": "Reaction"}, "flow_kg_h": 10}, {"number": "2", "name": "Mixture", "from": {"equipment": "Reaction"}, "to": {"equipment": "Separation"}, "flow_kg_h": 10},
                     {"number": "3", "name": "Benzene", "from": {"equipment": "Separation"}, "to": {"sheet": "Benzene"}, "flow_kg_h": 10}])
    assert said(j) == ""
    j["equipment"][0]["kind"] = "vessel"
    assert "Reaction" in said(j) and "block" in said(j)
    p = job()
    del p["equipment"][0]["kind"]
    assert "P-101" in said(p) and "kind" in said(p)


@pytest.mark.parametrize("seed", range(20))
def test_random_plants_that_add_up_pass_and_one_wrong_flow_is_found(seed):
    """Splitters and mixers in a chain with any flows: right as made, refused once any one stream is off by 2 %."""
    r = random.Random(seed)
    n, streams, equipment, flow = r.randint(2, 8), [], [], {c: r.uniform(5, 5000) for c in ("A", "B", "C")[:r.randint(1, 3)]}
    add = lambda a, b, f: streams.append({"number": str(len(streams) + 1), "name": f"S{len(streams) + 1}", "from": a, "to": b, "components_kg_h": dict(f)})  # noqa: E731
    add({"sheet": "In"}, {"equipment": "V-1"}, flow)
    for k in range(1, n + 1):
        equipment.append({"tag": f"V-{k}", "kind": r.choice(["vessel", "drum", "box", "column"])})
        if r.random() < 0.6:
            part = {c: v * r.uniform(0.05, 0.9) for c, v in flow.items()}
            add({"equipment": f"V-{k}"}, {"sheet": f"Out {k}"}, part)
            flow = {c: flow[c] - part[c] for c in flow}
        if r.random() < 0.4:
            more = {c: r.uniform(5, 900) for c in flow}
            add({"sheet": f"In {k}"}, {"equipment": f"V-{k}"}, more)
            flow = {c: flow[c] + more[c] for c in flow}
        add({"equipment": f"V-{k}"}, {"equipment": f"V-{k + 1}"} if k < n else {"sheet": "Out"}, flow)
    j = job(equipment=equipment, streams=streams)
    assert said(j) == ""
    s = r.choice(streams)
    total = {t: sum(sum(q["components_kg_h"].values()) for q in streams if q["to"].get("equipment") == t) for t in (e["tag"] for e in equipment)}
    near = [s[w]["equipment"] for w in ("from", "to") if "equipment" in s[w]]
    s["components_kg_h"]["A"] += 0.02 * max(total[t] for t in near)
    assert any(t in said(j) for t in near)
