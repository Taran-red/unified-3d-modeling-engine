"""Pallet racking as real IFC, measured with the verifier's code (blender/rackingcheck.py). Needs IfcOpenShell 0.9 (Bonsai's version) like test_shapes_ifc.py;
skipped otherwise."""
import random

import numpy as np
import pytest

from test_shapes_ifc import KINDS, model  # noqa: I001  (skips without IfcOpenShell 0.9)

import ifcopenshell.geom  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import racking  # noqa: E402
import rackingcheck as rk  # noqa: E402

STEP = {"at_mm": [1000, 2000], "rows": ["single", "double"], "bays": 3, "bay_mm": 2700, "aisle_mm": 2900, "levels_mm": [1700, 3400], "pallet": {"width_mm": 800, "depth_mm": 1200, "height_mm": 1450}}


def asked(step):
    a = {k.removesuffix("_mm"): v for k, v in step.items() if k not in ("at_mm", "direction_deg", "base_mm", "material", "pallet", "tunnels")}
    return {**a, "pallet": tuple(step["pallet"][k] for k in ("width_mm", "depth_mm", "height_mm")), "tunnels": [{"bay": t["bay"], "height": t["height_mm"]} for t in step.get("tunnels", [])]}


def built(version="IFC4", prefix="MILLI", **changes):
    step = {**STEP, **changes}
    ifc, make = model(version, prefix)
    whole = make("pallet_racking", "RK-1", container="$g", **step)
    a = np.radians(step.get("direction_deg", 0))
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    settings, parts = ifcopenshell.geom.settings(), []
    settings.set("use-world-coords", True)
    for e in ue.get_decomposition(whole):
        shape = ifcopenshell.geom.create_shape(settings, e)
        g = shape.geometry
        parts.append({"name": e.Name, "class": e.is_a(), "faces": np.array(g.faces).reshape(-1, 3),
                      "verts": (np.array(g.verts).reshape(-1, 3) * 1000 - [*step["at_mm"], step.get("base_mm", 0)]) @ turn})
    return ifc, whole, parts, asked(step)


@pytest.mark.parametrize("version,prefix", KINDS)
def test_racking(version, prefix):
    ifc, whole, parts, want = built(version, prefix, direction_deg=30, material="S355")
    found = rk.measure(parts, want)
    assert found["problems"] == [] and found["places"] == 3 * 3 * 3 * 3 and found["per_bay"] == 3 and found["aisles_mm"] == [2900]
    assert whole.ObjectType == "Pallet racking" and "81 pallet places" in whole.Description and ue.get_container(whole).Name == "Ground"
    assert all([m.Name for m in ue.get_materials(p)] == ["S355"] for p in ue.get_parts(whole))
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert log.statements == []


def test_the_same_shape_is_stored_once():
    ifc, whole, parts, _ = built()
    assert len(parts) == 3 * 4 + 3 * 3 * 2 + 4 * 2 and len(ifc.by_type("IfcRepresentationMap")) == 3


@pytest.mark.parametrize("seed", range(12))
def test_random_racking_is_what_the_check_expects(seed):
    r = random.Random(7000 + seed)
    truck = r.choice(list(racking.CLASS))
    load, wide = r.randrange(900, 2000, 50), r.choice([800, 1000, 1200])
    levels = [load + 120 + r.randrange(180, 400, 10)]
    for _ in range(r.randrange(0, 4)):
        levels.append(levels[-1] + load + 120 + r.randrange(180, 400, 10))
    step = {"rows": [r.choice(["single", "double"]) for _ in range(r.randrange(1, 4))], "bays": r.randrange(1, 6), "bay_mm": r.randrange(1500, 3700, 100), "aisle_mm": r.randrange(1900, 3500, 50),
            "levels_mm": levels, "pallet": {"width_mm": wide, "depth_mm": 1200, "height_mm": load}, "truck": truck, "frame_depth_mm": r.choice([1000, 1050, 1100, 1200]), "back_gap_mm": r.randrange(260, 400, 10),
            "floor": r.random() < 0.7, "direction_deg": r.randrange(0, 360), "above_mm": r.randrange(300, 900, 50)}
    if len(levels) > 1 and r.random() < 0.6:
        step["tunnels"] = [{"bay": r.randint(1, step["bays"]), "height_mm": levels[-1] - 120 - r.randrange(0, 300)}]
    _, _, parts, want = built(**step)
    found = rk.measure(parts, want)
    made = racking.layout(**want)
    assert found["problems"] == [] and (found["places"], found["per_bay"]) == (made["places"], made["per_bay"])


def moved(what, by, only=1):
    def do(parts):
        for p in [p for p in parts if what in p["name"]][:only]:
            p["verts"] = p["verts"] + by
        return parts
    return do


def without(what):
    def do(parts):
        gone = next(p for p in parts if what in p["name"])
        return [p for p in parts if p is not gone]
    return do


def scaled(what, axis, by):
    def do(parts):
        p = next(p for p in parts if what in p["name"])
        p["verts"] = p["verts"].copy()
        p["verts"][:, axis] *= by
        return parts
    return do


@pytest.mark.parametrize("fault, says", [
    (without("beams"), "no pair of beams"), (without("frame"), "no frame"), (without("spacer"), "spacer"), (moved("beams", [0, 0, 60]), "beams"), (moved("beams", [40, 0, 0]), "beams"),
    (moved("frame", [0, 60, 0]), "frame"), (moved("frame", [30, 0, 0]), "frame"), (scaled("frame", 2, 0.9), "high"), (moved("beams", [0, 30, 0]), "beams"),
    (lambda parts: parts + [{**parts[-1], "verts": parts[-1]["verts"] + [0, 0, 300]}], "not asked for")])
def test_faults_in_the_model_are_found(fault, says):
    _, _, parts, want = built()
    assert says in " ".join(rk.measure(fault(parts), want)["problems"])


def test_a_job_that_leaves_too_little_room_is_found_without_the_maker():
    _, _, parts, want = built()
    tight = rk.measure(parts, {**want, "pallet": (800, 1200, 1560)})["problems"]
    assert any("1560 mm high" in p for p in tight)
    assert any("aisle" in p for p in rk.measure(parts, {**want, "aisle": 2950})["problems"])


def test_what_has_to_stay_free():
    _, _, parts, want = built(tunnels=[{"bay": 2, "height_mm": 3200}])
    free = rk.measure(parts, want)["free"]
    assert {k for k, _, _ in free} == {"load", "aisle", "above", "tunnel"}
    aisle = next((a, b) for k, a, b in free if k == "aisle")
    assert np.allclose(aisle[0], [0, 1150, 0]) and np.allclose(aisle[1], [3 * 2800 + 100, 4050, 3400 + 1450])
    assert sum(k == "tunnel" for k, _, _ in free) == 1
