"""A platform as real IFC, measured with the verifier's code (blender/platformcheck.py and framecheck.py). Needs IfcOpenShell 0.9 (Bonsai's version) like
test_shapes_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_shapes_ifc import KINDS, model  # noqa: I001  (skips without IfcOpenShell 0.9)

import ifcopenshell.geom  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import platformcheck as pk  # noqa: E402

PLATFORM = {"at_mm": [1000, 2000], "length_mm": 6000, "width_mm": 3000, "top_mm": 5000, "column": "HEB140", "beam": "IPE160", "joist": "IPE120", "material": "S235",
            "ladders": [{"side": "end", "at_mm": 1500}], "openings": [{"side": "left", "at_mm": 1000, "width_mm": 900}]}
ASKED = {"length": 6000, "width": 3000, "top": 5000, "deck": 30, "bay": 4000, "span": 6000, "joists": 1000, "plate": 20, "railing": 1100, "column": "HEB140", "beam": "IPE160", "joist": "IPE120",
         "ladders": [{"side": "end", "at": 1500}], "openings": [{"side": "left", "at": 1000, "width": 900}]}


def built(version="IFC4", prefix="MILLI", asked=(), **changes):
    ifc, make = model(version, prefix)
    whole = make("platform", "PF-1", container="$g", **{**PLATFORM, **changes})
    a = np.radians(changes.get("direction_deg", 0))
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    parts = []
    for e in ue.get_decomposition(whole):
        if e.Representation:
            g = ifcopenshell.geom.create_shape(settings, e).geometry
            parts.append({"name": e.Name, "class": e.is_a(), "kind": ue.get_predefined_type(e), "faces": np.array(g.faces).reshape(-1, 3),
                          "verts": (np.array(g.verts).reshape(-1, 3) * 1000 - [1000, 2000, changes.get("base_mm", 0)]) @ turn})
    return ifc, whole, parts, {**ASKED, **dict(asked)}


@pytest.mark.parametrize("version,prefix", KINDS)
def test_a_platform(version, prefix):
    ifc, whole, parts, asked = built(version, prefix)
    found = pk.whole(parts, asked)
    assert found["problems"] == [] and found["parts"] == len(parts) and found["under_mm"] == 4810
    assert whole.ObjectType == "Platform" and ue.get_container(whole).Name == "Ground"
    names = [p["name"] for p in parts]
    assert len(set(names)) == len(names) and {"PF-1 column 2.1", "PF-1 beam 1.1", "PF-1 edge beam 1.2", "PF-1 deck", "PF-1 ladder 1"} <= set(names)
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


@pytest.mark.parametrize("changes,asked", [
    ({"direction_deg": 90, "base_mm": 300}, {"top": 4700}), ({"direction_deg": 30, "ladders": [], "openings": []}, {"ladders": [], "openings": []}),
    ({"ladders": [{"side": s, "at_mm": 1500} for s in ("left", "right", "start")], "openings": []}, {"ladders": [{"side": s, "at": 1500} for s in ("left", "right", "start")], "openings": []}),
    ({"length_mm": 12000, "width_mm": 800, "beam": "IPE140", "ladders": [], "openings": [{"side": "start", "at_mm": 400, "width_mm": 800}]},
     {"length": 12000, "width": 800, "beam": "IPE140", "ladders": [], "openings": [{"side": "start", "at": 400, "width": 800}]}),
    ({"length_mm": 12000, "width_mm": 9000, "span_mm": 4500}, {"length": 12000, "width": 9000, "span": 4500})])
def test_other_platforms(changes, asked):
    _, _, parts, want = built(asked=asked, **changes)
    assert pk.whole(parts, want)["problems"] == []


@pytest.mark.parametrize("word,by,said", [("column 1.1", [20, 0, 0], "column"), ("beam 2.1", [0, 0, -15], "beam"), ("joist 1.1.1", None, "joist"), ("edge beam 1.1", None, "edge beam"),
                                          ("base plate 1.1", [0, 0, 30], "plate"), ("deck", [0, 50, 0], "deck"), ("railing 1", None, "railing"), ("ladder 1", [0, 60, 0], "ladder")])
def test_faults_are_found(word, by, said):
    _, _, parts, asked = built()
    part = next(p for p in parts if p["name"] == f"PF-1 {word}")
    if by is None:
        parts.remove(part)
    else:
        part["verts"] = part["verts"] + np.array(by, float)
    problems = pk.whole(parts, asked)["problems"]
    assert problems and said in " ".join(problems), problems


@pytest.mark.parametrize("turn", [0, 30])
def test_its_plan_says_its_name_its_size_and_how_high_it_is(tmp_path, turn):
    import pipeplancheck as pl
    from test_pitplan_ifc import drawn, problems
    ifc, _, _, _ = built(direction_deg=turn)
    root, view, place = drawn(ifc, tmp_path)
    assert [t["text"] for t in pl.labels(root, "pit")] == ["PF-1, 6000 x 3000, top +5.000"] and "no_pit" not in view
    assert problems(ifc, root, place) == []
    for wrong in ("6000 x 3100", "top +4.900"):
        text = next(t for t in root.getElementsByTagName("text") if "PF-1" in t.firstChild.data)
        was, text.firstChild.data = text.firstChild.data, f"PF-1, {wrong}, top +5.000" if "x" in wrong else f"PF-1, 6000 x 3000, {wrong}"
        assert problems(ifc, root, place), wrong
        text.firstChild.data = was
