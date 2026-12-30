"""validation.pid: a diagram that exists already, written into the job, against the lines measured in the finished model."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import pidcheck  # noqa: E402

from unified_3d_modeling_engine import schema  # noqa: E402

LINES = [{"name": "P-1", "size": "DN80", "tag": None, "ends": [("equipment", "T-1"), ("equipment", "P-9")],
          "pieces": [("gate", "HV-1"), ("tee", "P-2"), ("globe", "HV-2"), ("reducer", ["DN50", "DN80"])]},
         {"name": "P-2", "size": "DN50", "tag": None, "ends": [("line", "P-1"), ("open", None)], "pieces": [("check", "CV-1")]}]
SAID = {"equipment": ["T-1", "P-9"],
        "lines": [{"line": "P-1", "size": "DN80", "from": "T-1", "to": "P-9", "has": [{"tag": "HV-1", "kind": "gate"}, "P-2", "HV-2", "reducer"]},
                  {"line": "P-2", "from": "P-1", "to": "open end", "has": ["CV-1"]}]}


def told(change=None, lines=None, equipment=("T-1", "P-9")):
    said = copy.deepcopy(SAID)
    if change:
        change(said)
    return pidcheck.differences(lines or LINES, said, list(equipment))


def test_a_diagram_that_agrees():
    assert told() == []


def swap(said):
    said["lines"][0]["from"], said["lines"][0]["to"] = "P-9", "T-1"


@pytest.mark.parametrize("change, says", [
    (lambda s: s["equipment"].append("V-7"), "V-7 is on the diagram, not in the model"),
    (lambda s: s["equipment"].remove("P-9"), "P-9 is in the model, not on the diagram"),
    (lambda s: s["lines"].pop(1), "line P-2 is in the model, not on the diagram"),
    (lambda s: s["lines"].append({"line": "P-3", "from": "T-1", "to": "P-9"}), "line P-3 is on the diagram, not in the model"),
    (lambda s: s["lines"][0].update(size="DN100"), "P-1 is DN100 on the diagram, DN80 in the model"),
    (swap, "P-1 runs the other way: from P-9 to T-1 on the diagram, from T-1 to P-9 in the model"),
    (lambda s: s["lines"][0].update(to="V-7"), "P-1 goes to V-7 on the diagram, to P-9 in the model"),
    (lambda s: s["lines"][0]["has"].append("HV-5"), "P-1 has HV-5 on the diagram, not in the model"),
    (lambda s: s["lines"][0]["has"].remove("HV-2"), "P-1 has HV-2 in the model, not on the diagram"),
    (lambda s: s["lines"][0]["has"][0].update(kind="ball"), "HV-1 is a ball valve on the diagram, a gate valve in the model"),
    (lambda s: s["lines"][0]["has"].insert(0, s["lines"][0]["has"].pop(2)), "P-1 has HV-2, HV-1, P-2, reducer on the diagram, HV-1, P-2, HV-2, reducer in the model")])
def test_each_difference_is_named_once(change, says):
    assert told(change) == [says]


def test_what_the_diagram_leaves_open_isnt_compared():
    assert told(lambda s: (s.pop("equipment"), [ln.pop("has") for ln in s["lines"]])) == []


def test_a_line_backwards_with_its_parts_in_that_order_is_one_difference():
    def turned(said):
        swap(said)
        said["lines"][0]["has"].reverse()
    assert len(told(turned)) == 1 and "the other way" in told(turned)[0]


def job(**validation):
    pipe = {"op": "pipe", "name": "P-1", "container": "$g", "size": "DN80", "from": {"at_mm": [0, 0, 500], "facing": "-x"}, "to": {"at_mm": [3000, 0, 500], "facing": "+x"}}
    slab = {"op": "slab", "name": "Floor", "container": "$g", "outline_mm": [[0, 0], [4000, 0], [4000, 4000]], "depth_mm": 200, "top_mm": 0}
    return {"schema_version": 1, "job_id": "pid-match", "document_type": "ifc_new", "units": "mm", "description": "A line and its diagram", "parameters": {}, "dependencies": {},
            "features": [{"op": "new_project", "name": "P", "storeys": [{"name": "Grade", "elevation_mm": 0, "as": "g"}]}, slab, pipe],
            "outputs": {"model": "m.ifc"}, "validation": validation}


def test_a_diagram_may_be_given_in_a_job():
    assert schema.check(job(pid={"lines": [{"line": "P-1", "size": "DN80", "from": "open end", "to": "open end", "has": [{"tag": "HV-1", "kind": "gate"}, "reducer"]}]})) == []


def test_a_diagram_needs_pipes_to_compare_with():
    bare = job(pid={"lines": [{"line": "P-1", "from": "open end", "to": "open end"}]})
    bare["features"].pop()
    assert schema.check(bare) == ["validation.pid is compared with the lines of the job's pipe features, and it has no pipe"]


@pytest.mark.parametrize("line", [{"line": "P-1", "from": "T-1"}, {"line": "P-1", "from": "T-1", "to": "T-2", "has": [{"tag": "HV-1", "kind": "tap"}]},
                                  {"line": "P-1", "from": "T-1", "to": "T-2", "size": "80"}])
def test_a_diagram_written_wrongly_is_refused(line):
    assert schema.check(job(pid={"lines": [line]}))
