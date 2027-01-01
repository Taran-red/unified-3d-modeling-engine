"""A conveyor as real IFC, measured with the verifier's code (blender/conveyorcheck.py). Needs IfcOpenShell 0.9 (Bonsai's version) like test_shapes_ifc.py; skipped otherwise."""
import random

import numpy as np
import pytest

from test_shapes_ifc import KINDS, model  # noqa: I001  (skips without IfcOpenShell 0.9)

import ifcopenshell.geom  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import conveyorcheck as ck  # noqa: E402
import conveyors  # noqa: E402
import conveyorwork  # noqa: E402
import elements  # noqa: E402

elements.conveyor = conveyorwork.conveyor
STEP = {"kind": "belt", "start_mm": [1000, 2000], "end_mm": [9000, 2000], "top_mm": 800, "width_mm": 600, "load": {"length_mm": 600, "width_mm": 400, "height_mm": 400}}


def built(version="IFC4", prefix="MILLI", **changes):
    step = {**STEP, **changes}
    ifc, make = model(version, prefix)
    el = make("conveyor", "CV-1", container="$g", **step)
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    shape = ifcopenshell.geom.create_shape(settings, el)
    g = shape.geometry
    a, b = np.array(step["start_mm"], float), np.array(step["end_mm"], float)
    way = (b - a) / np.linalg.norm(b - a)
    verts = (np.array(g.verts).reshape(-1, 3) * 1000 - [*a, 0]) @ np.array([[way[0], -way[1], 0], [way[1], way[0], 0], [0, 0, 1]])
    want = {"kind": step["kind"], "length": float(np.linalg.norm(b - a)), "tops": (step["top_mm"], step.get("end_top_mm", step["top_mm"])), "width": step["width_mm"],
            "load": tuple(step["load"][k] for k in ("length_mm", "width_mm", "height_mm")), "surface": step.get("surface", "smooth"), "support": step.get("support_mm", 2500),
            "roller": step.get("roller_mm", 50), "drive": step.get("drive", "end")}
    return ifc, el, verts, np.array(g.faces).reshape(-1, 3), want


@pytest.mark.parametrize("version,prefix", KINDS)
@pytest.mark.parametrize("step", [{}, {"end_top_mm": 2800, "surface": "rough", "end_mm": [6000, 8000]}, {"kind": "roller"}, {"kind": "roller", "end_top_mm": 600, "drive": "none"}])
def test_a_conveyor(version, prefix, step):
    ifc, el, verts, faces, want = built(version, prefix, material="S235", **step)
    found = ck.measure(verts, faces, want)
    assert found["problems"] == [] and found["legs"] >= 6
    assert el.is_a("IfcTransportElement") and el.ObjectType == ("Belt conveyor" if want["kind"] == "belt" else "Roller conveyor")
    assert [m.Name for m in ue.get_materials(el)] == ["S235"]
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert log.statements == []


@pytest.mark.parametrize("seed", range(16))
def test_random_conveyors_are_what_the_check_expects(seed):
    r = random.Random(8100 + seed)
    kind, long, turn = r.choice(["belt", "roller"]), r.randrange(1500, 24000, 10), r.uniform(0, 2 * np.pi)
    top, surface = r.randrange(500, 1500, 10), r.choice(["smooth", "rough", "cleated"])
    grade = np.tan(np.radians(conveyors.STEEPEST[surface] - 1)) * r.uniform(0, 1) if kind == "belt" else 0
    load = (r.randrange(300, 1300, 10), r.randrange(200, 600, 10), r.randrange(100, 1500, 10))
    step = {"kind": kind, "surface": surface, "start_mm": [1000, 2000], "end_mm": [1000 + long * np.cos(turn), 2000 + long * np.sin(turn)], "top_mm": top, "end_top_mm": top + round(long * grade),
            "width_mm": r.randrange(load[1], 1400, 10), "load": dict(zip(("length_mm", "width_mm", "height_mm"), load)), "support_mm": r.randrange(1000, 4000, 100),
            "roller_mm": r.choice([50, 60, 80]), "drive": r.choice(["start", "end", "none"])}
    _, _, verts, faces, want = built(**step)
    assert ck.measure(verts, faces, want)["problems"] == []


@pytest.mark.parametrize("step, wrong, says", [
    ({}, {"tops": (850, 850)}, "50 mm"), ({}, {"length": 8100}, "long"), ({}, {"width": 650}, "between its frames"), ({}, {"tops": (800, 900)}, "climbs"), ({"kind": "roller"}, {"load": (400, 400, 400)}, "rollers"),
    ({"kind": "roller"}, {"kind": "belt"}, "belt"), ({}, {"kind": "roller"}, "roller"), ({}, {"support": 1800}, "legs"), ({"drive": "none"}, {"drive": "end"}, "motor"), ({"drive": "start"}, {"drive": "end"}, "motor"),
    ({}, {"drive": "none"}, "motor")])
def test_a_conveyor_that_is_not_the_job_s_is_found(step, wrong, says):
    _, _, verts, faces, want = built(**step)
    assert says in " ".join(ck.measure(verts, faces, {**want, **wrong})["problems"])


def pieces(verts, faces):
    return ck.pieces(verts, faces)


@pytest.mark.parametrize("fault, says", [("no roller", "rollers"), ("no leg", "legs"), ("short leg", "floor"), ("low roller", "roller")])
def test_faults_in_the_shape_are_found(fault, says):
    _, _, verts, faces, want = built(kind="roller")
    label = ck.pieces(verts, faces)
    size = {i: np.ptp(verts[label == i], axis=0) for i in np.unique(label)}
    rollers = [i for i, s in size.items() if abs(s[1] - 600) < 2 and s[0] < 60]
    posts = [i for i, s in size.items() if s[2] > 500 and s[0] < 130]
    if fault == "no roller":
        faces = faces[label[faces[:, 0]] != rollers[len(rollers) // 2]]
    elif fault == "no leg":
        faces = faces[label[faces[:, 0]] != posts[2]]
    elif fault == "short leg":
        verts = verts.copy()
        mine = label == posts[2]
        verts[mine, 2] = np.maximum(verts[mine, 2], 60)
    else:
        verts = verts + np.where(label == rollers[3], -8, 0)[:, None] * np.array([0, 0, 1])
    assert says in " ".join(ck.measure(verts, faces, want)["problems"])
