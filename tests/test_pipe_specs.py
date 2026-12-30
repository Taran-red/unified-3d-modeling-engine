"""pipe_specs of a job: what a spec fills in, what it refuses before the run, and what the verifier's own reading says of a finished line."""
import copy
import pathlib
import sys

import pytest

from unified_3d_modeling_engine import schema

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "blender"))
import pipecheck as pc  # noqa: E402
import piping  # noqa: E402

A1 = {"flange": "PN40", "sizes": ["DN50", "DN80", "DN100"], "wall_mm": {"DN100": 6.3}, "material": "P265GH", "valves": ["gate", "check"], "gasket": {"material": "graphite", "thickness_mm": 2}}
VALVE = {"name": "V-1", "kind": "gate", "near_mm": [2000, 0, 1000], "length_mm": 190}


def pipe(**more):
    return {"op": "pipe", "name": "P-1", "container": "$g", "size": "DN100", "from": {"at_mm": [0, 0, 1000], "facing": "-x"}, "to": {"at_mm": [4000, 0, 1000], "facing": "+x"},
            "data": {"service": "CW", "spec": "A1"}, **more}


def prepared(pipes, specs):
    return schema.prepare({"schema_version": 1, "job_id": "specs", "document_type": "ifc_new", "units": "mm", "parameters": {}, "dependencies": {}, "pipe_specs": copy.deepcopy(specs),
                           "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "g"}]}, *copy.deepcopy(pipes)],
                           "validation": {}, "outputs": {"model": "specs.ifc"}})


def test_a_spec_fills_in_what_the_line_leaves_out():
    job, problems = prepared([pipe(valves=[VALVE])], {"A1": A1})
    got = job["features"][1]
    assert problems == [] and (got["wall_mm"], got["material"], got["flange"], got["gasket"]) == (6.3, "P265GH", "PN40", {"material": "graphite", "thickness_mm": 2})
    assert "wall_mm" not in prepared([pipe(size="DN80")], {"A1": A1})[0]["features"][1]  # the usual one


@pytest.mark.parametrize("more, says", [
    ({"size": "DN150"}, "DN150"), ({"wall_mm": 4}, "wall"), ({"material": "Copper"}, "Copper"), ({"valves": [{**VALVE, "kind": "ball"}]}, "V-1"), ({"valves": [{**VALVE, "flange": "PN16"}]}, "PN16"),
    ({"to": {"at_mm": [4000, 0, 1000], "facing": "+x", "flange": "CLASS150"}}, "CLASS150"), ({"data": {"service": "CW", "spec": "B7"}}, "B7"), ({"flange": "PN10"}, "PN10")])
def test_what_is_not_in_the_spec_is_refused_before_the_run(more, says):
    problems = prepared([pipe(**more)], {"A1": A1})[1]
    assert len(problems) == 1 and "P-1" in problems[0] and says in problems[0]


def test_a_spec_can_allow_other_flanges_at_nozzles():
    assert prepared([pipe(to={"at_mm": [4000, 0, 1000], "facing": "+x", "flange": "CLASS150"})], {"A1": {**A1, "nozzle_flanges": ["CLASS150"]}})[1] == []


def test_without_specs_the_word_in_the_line_number_is_only_a_word():
    job, problems = prepared([pipe()], {})
    assert problems == [] and "flange" not in job["features"][1]


def test_a_rack_line_follows_its_spec():
    rack = {"op": "pipe_rack", "name": "R", "container": "$g", "at_mm": [0, 0]}
    del rack  # the rack's own rules are tested elsewhere: here only that its lines come out as pipes with the spec's data
    from unified_3d_modeling_engine import pipespecs
    made, problems = pipespecs.fill([pipe(name="L-1"), pipe(name="L-2", size="DN150")], ["a", "b"], {"A1": A1}, lambda v: v)
    assert made[0]["flange"] == "PN40" and len(problems) == 1 and "L-2" in problems[0]


# --- gaskets and bolts in the take-off

def test_gaskets_and_bolts_are_counted_by_joint():
    size = piping.pipe_size("DN100")
    run = [{"kind": "flange", "standard": "PN16", "size": size, "bolted": True}, {"kind": "flange", "standard": "PN16", "size": size, "bolted": False}, {"kind": "flange", "standard": "CLASS150", "size": size, "bolted": True}]
    rows = {(r["Item"], r["Size"]): r["Quantity"] for r in piping.listed("P-1", size, run, [], {"thickness_mm": 2, "material": "graphite"})}
    assert rows[("Gasket PN16 2 mm graphite", "DN100")] == 1 and rows[("Bolt M16 x 65", "DN100")] == 8 and rows[("Stud bolt 5/8 in x 90 with 2 nuts", "DN100")] == 8
    assert rows[("Gasket CLASS150 2 mm graphite", "DN100")] == 1 and rows[("Flange PN16 weld neck", "DN100")] == 2


def test_the_check_counts_them_too():
    rows = [{"Line": "P-1", "Item": i, "Size": "DN100", "Quantity": q, "Unit": "pcs", "Cut lengths (mm)": c} for i, q, c in
            [("Pipe", "1", "1000"), ("Flange PN16 weld neck", "2", ""), ("Gasket PN16 3 mm", "2", ""), ("Bolt M16 x 65", "16", "")]]
    real = {"P-1": {"pipes": [1000], "bends": [], "tees": 0, "flanges": 2, "bolted": [("PN16", "DN100")] * 2}}
    assert pc.list_problems(rows, real) == []
    for k, q, says in ((2, "1", "gaskets"), (3, "12", "bolts")):
        wrong = [dict(r) for r in rows]
        wrong[k]["Quantity"] = q
        assert len(pc.list_problems(wrong, real)) == 1 and says in pc.list_problems(wrong, real)[0]
    thin = [dict(r) for r in rows]
    thin[3]["Item"] = "Bolt M12 x 65"
    assert "M12" in " ".join(pc.list_problems(thin, real))


@pytest.mark.parametrize("change, says", [({}, None), ({"size": "DN150"}, "DN150"), ({"wall": 3.6}, "3.6"), ({"standards": ["PN40", "PN16"]}, "PN16"), ({"valves": [("V-1", "ball", "PN40")]}, "ball"), ({"materials": ["Copper"]}, "Copper")])
def test_the_check_reads_the_spec_by_itself(change, says):
    got = {"size": "DN100", "wall": 6.3, "standards": ["PN40"], "valves": [("V-1", "gate", "PN40")], "materials": ["P265GH"], **change}
    problems = pc.spec_problems("A1", A1, got)
    assert problems == [] if says is None else len(problems) == 1 and says in problems[0]


def test_flanges_with_the_same_face_are_told_apart_by_their_length():
    assert pc.standards_of(50, 165, (125, 4)) == ["PN16", "PN10", "PN40"] and pc.standards_of(50, 165, (125, 4), 48) == ["PN40"]
    assert pc.standards_of(100, 235, (190, 8)) == ["PN40"] and pc.standards_of(100, 300, (190, 8)) == []


def test_a_valve_without_a_published_length_is_asked_for_before_the_run():
    """The line's own flanges count for its valves, also where both its ends are plain."""
    valve = {k: v for k, v in VALVE.items() if k != "length_mm"}
    assert "length_mm" in " ".join(prepared([pipe(valves=[valve])], {"A1": A1})[1])
