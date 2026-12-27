"""A steel hall as real IFC, measured with the verifier's code, and what that code says of a hall with faults. Needs IfcOpenShell 0.9 (Bonsai's
version) like test_shapes_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_shapes_ifc import KINDS, mesh, model  # noqa: I001  (skips without IfcOpenShell 0.9)

import hallcheck as hc  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402

HALL = {"at_mm": [1000, 2000], "span_mm": 24000, "bay_mm": 6000, "bays": 3, "eaves_mm": 7000, "pitch_deg": 6, "column": "HEA400", "rafter": "IPE450",
        "eaves_beam": "HEA160", "brace": {"shape": "pipe", "diameter_mm": 114.3, "wall_mm": 5}, "material": "S355"}
ASKED = {"span": 24000, "spans": 1, "bays": [6000] * 3, "eaves": 7000, "pitch": 6, "column": "HEA400", "rafter": "IPE450", "eaves_beam": "HEA160",
         "brace": {"shape": "pipe", "diameter": 114.3, "wall": 5}}


def items(ifc, hall, back):
    """The hall's parts as the verifier hands them over, in the hall's own axes."""
    out = []
    for e in ue.get_decomposition(hall):
        if e.Representation:
            verts, faces = mesh(e)
            out.append({"name": e.Name, "class": e.is_a(), "kind": ue.get_predefined_type(e), "verts": back(np.asarray(verts, float)), "faces": np.asarray(faces)})
    return out


def built(version="IFC4", prefix="MILLI", asked=(), **changes):
    ifc, make = model(version, prefix)
    hall = make("steel_hall", "Hall", container="$g", **{**HALL, **changes})
    a, floor = np.radians(changes.get("direction_deg", 0)), 0
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    return ifc, hall, items(ifc, hall, lambda v: (v - [1000, 2000, floor]) @ turn), {**ASKED, **dict(asked)}


@pytest.mark.parametrize("version,prefix", KINDS)
def test_a_hall(version, prefix):
    ifc, hall, parts, asked = built(version, prefix)
    found = hc.measure(parts, asked)
    assert found["problems"] == []
    assert hall.is_a("IfcElementAssembly") and ue.get_container(hall).Name == "Ground"
    frames = [p for p in ue.get_parts(hall) if p.is_a("IfcElementAssembly")]
    assert len(frames) == 4 and {f.PredefinedType for f in frames} == {"RIGID_FRAME"}
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


def test_what_is_measured_of_it():
    found = hc.measure(*built()[2:])
    assert found["clear_width_mm"] == 24000 - 390 and found["ridge_mm"] == pytest.approx(7000 + 12195 * np.tan(np.radians(6)), abs=1)
    assert found["clear_height_mm"] == pytest.approx(7000 + (390 - 0) * np.tan(np.radians(6)) - 225 / np.cos(np.radians(6)) - 480, abs=1)
    assert 14 < found["steel_t"] < 24


@pytest.mark.parametrize("changes,asked", [
    ({"spans": 2, "direction_deg": 90}, {"spans": 2}), ({"direction_deg": 30, "pitch_deg": 0}, {"pitch": 0}),
    ({"bays": 5, "braced_bays": [3]}, {"bays": [6000] * 5, "braced": [3]}), ({"haunch_length_mm": 0, "base_plate_mm": 0}, {"haunch_length": 0, "plate": 0}),
    ({"haunch_length_mm": 3000, "haunch_depth_mm": 500, "apex_haunch_mm": 800}, {"haunch_length": 3000, "haunch_depth": 500, "apex_haunch": 800})])
def test_other_halls(changes, asked):
    _, _, parts, want = built(asked=asked, **changes)
    assert hc.measure(parts, want)["problems"] == []


def test_bays_of_different_lengths():
    ifc, make = model()
    size = {k: v for k, v in HALL.items() if k not in ("bay_mm", "bays")}
    hall = make("steel_hall", "Hall", container="$g", bays_mm=[5000, 7500, 6000], **size)
    assert hc.measure(items(ifc, hall, lambda v: v - [1000, 2000, 0]), {**ASKED, "bays": [5000, 7500, 6000]})["problems"] == []


def shift(kind, by, n=0):
    def spoil(parts):
        mine = [p for p in parts if p["class"] == kind or p["kind"] == kind]
        mine[n]["verts"] = mine[n]["verts"] + by
    return spoil


def drop(kind):
    return lambda parts: parts.remove(next(p for p in parts if p["class"] == kind or p["kind"] == kind))


@pytest.mark.parametrize("spoil,said", [
    (shift("IfcColumn", [20, 0, 0]), "column"), (shift("IfcColumn", [0, 0, 15]), "column"), (shift("RAFTER", [0, 0, -10]), "rafter"), (drop("RAFTER"), "rafter"),
    (shift("HAUNCH", [0, 0, -12]), "haunch"), (drop("HAUNCH"), "haunch"), (shift("IfcPlate", [0, 0, -5]), "plate"), (shift("IfcPlate", [80, 0, 0]), "plate"),
    (shift("IfcBeam", [0, 0, 30]), "eaves beam"), (drop("IfcBeam"), "eaves beam"), (shift("BRACE", [25, 0, 0]), "brace"), (shift("BRACE", [0, 300, 0]), "brace"),
    (drop("BRACE"), "brace")])
def test_faults_are_found(spoil, said):
    _, _, parts, asked = built()
    spoil(parts)
    problems = hc.measure(parts, asked)["problems"]
    assert problems and said in " ".join(problems), problems


def test_a_part_that_is_there_twice_is_named_whatever_it_is():
    _, _, parts, asked = built()
    kinds = {p["kind"]: p for p in parts}
    assert len(kinds) >= 5
    for kind, part in kinds.items():
        problems = hc.measure([*parts, {**part, "name": "Twin"}], asked)["problems"]
        assert "Twin" in " ".join(problems), (kind, problems)


@pytest.mark.parametrize("change", [{"eaves": 7100}, {"span": 24100}, {"pitch": 7}, {"rafter": "IPE500"}, {"column": "HEB400"}, {"braced": [1]}, {"haunch_depth": 400},
                                    {"bays": [6000, 6000, 6100]}, {"spans": 2}, {"plate": 30}])
def test_a_hall_other_than_asked_for_is_found(change):
    _, _, parts, asked = built()
    assert hc.measure(parts, {**asked, **change})["problems"]


def test_every_part_has_a_name_of_its_own():
    _, _, parts, _ = built(eaves_mm=13000, spans=2)
    names = [p["name"] for p in parts]
    assert len(set(names)) == len(names) and "Hall column 3.2" in names and "Hall rafter 1.2 left" in names
