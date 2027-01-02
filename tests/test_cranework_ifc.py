"""An overhead crane as real IFC, measured with the verifier's code (blender/cranecheck.py). Needs IfcOpenShell 0.9 (Bonsai's version) like test_shapes_ifc.py; skipped otherwise."""
import random

import numpy as np
import pytest

from test_shapes_ifc import KINDS, model  # noqa: I001  (skips without IfcOpenShell 0.9)

import ifcopenshell.geom  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import cranecheck as ck  # noqa: E402
import cranes  # noqa: E402
import cranework  # noqa: E402
import elements  # noqa: E402

elements.overhead_crane = cranework.crane
STEP = {"start_mm": [1000, 9000], "end_mm": [25000, 9000], "span_mm": 15000, "rail_top_mm": 6000, "runway": "HEB300", "supports_mm": [0, 6000, 12000, 18000, 24000], "material": "S355"}


def built(version="IFC4", prefix="MILLI", columns=True, **changes):
    step = {**STEP, **changes}
    ifc, make = model(version, prefix)
    a, b = np.array(step["start_mm"], float), np.array(step["end_mm"], float)
    way = (b - a) / np.linalg.norm(b - a)
    face = step["bracket"]["face_mm"] if "bracket" in step else None
    for n, s in enumerate(step["supports_mm"]) if columns else ():
        for k in (-1, 1):  # columns with brackets go up past the crane, the others end under the beam
            off = step["span_mm"] / 2 + (face + 150 if face else 0)
            at = a + way * s + k * off * np.array([-way[1], way[0]])
            high = step["rail_top_mm"] + 3000 if face else step["rail_top_mm"] - cranes.RAIL[1] - 300
            make("column", f"C{n}{'LR'[k < 0]}", container="$g", at_mm=at.tolist(), height_mm=high, profile={"shape": "rectangle", "width_mm": 300, "depth_mm": 300},
                 rotation_deg=float(np.degrees(np.arctan2(way[1], way[0]))))
    el = make("overhead_crane", "CR-1", container="$g", **step)
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)

    def mesh(e):
        g = ifcopenshell.geom.create_shape(settings, e).geometry
        v = np.array(g.verts).reshape(-1, 3) * 1000 - [*a, 0]
        return v @ np.array([[way[0], -way[1], 0], [way[1], way[0], 0], [0, 0, 1]]), np.array(g.faces).reshape(-1, 3)
    want = {"length": float(np.linalg.norm(b - a)), "span": step["span_mm"], "rail_top": step["rail_top_mm"], "girders": step.get("girders", 1), "approach": step.get("approach_mm", (1000, 1000)),
            "supports": step["supports_mm"], "depth": 300, "width": 300, "face": face, "stop": 150.0, **{k: step.get(k + "_mm") for k in ("hook_top", "hook_at", "at", "wheelbase", "girder")}}
    named = lambda w: [mesh(e) for e in ifc.by_type("IfcElement") if (e.Name or "").startswith(f"CR-1 {w} ")]  # noqa: E731
    parts = {"beam": named("runway beam"), "rail": named("rail"), "stop": named("stop"), "bracket": named("bracket")}
    others = [(e.Name, mesh(e)) for e in ifc.by_type("IfcColumn")]
    return ifc, el, mesh(el), parts, others, want


def wrong(got, **changes):
    _, _, bridge, parts, others, want = got
    want = {**want, **changes}
    return ck.bridge(*bridge, want)["problems"] + ck.runway(parts, others, want)


@pytest.mark.parametrize("version,prefix", KINDS)
@pytest.mark.parametrize("step", [{}, {"girders": 2, "end_mm": [1000, 33000]}, {"bracket": {"profile": "HEB200", "face_mm": 450}, "hook_top_mm": 4000, "hook_at_mm": -2000, "at_mm": 5000}])
def test_a_crane(version, prefix, step):
    got = built(version, prefix, **step)
    assert wrong(got) == []
    ifc, el = got[:2]
    assert el.is_a("IfcTransportElement") and el.ObjectType == "Overhead crane"
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert log.statements == []


def test_what_it_keeps_free_is_what_it_really_takes_up():
    got = built(girders=2)
    found, r = ck.bridge(*got[2], got[5]), cranes.layout(24000.0, 15000.0, 6000.0, {"shape": "i", "depth": 300.0, "width": 300.0}, STEP["supports_mm"], girders=2)
    assert np.allclose(found["free"], r["sweep"], atol=0.5)
    assert np.allclose(found["hook"], [*r["hook"][0], *r["hook"][1]], atol=0.5) and found["hook_top"] == pytest.approx(r["hook_top"], abs=0.5)


@pytest.mark.parametrize("changes, says", [
    ({"span": 15100}, "wheels"), ({"rail_top": 6050}, "rail"), ({"girders": 2}, "girder"), ({"length": 24500}, "expected 24500"), ({"at": 9000}, "stands at"), ({"hook_top": 2000}, "hook is"),
    ({"hook_at": 1500}, "hook hangs"), ({"depth": 340}, "right under"), ({"supports": [0, 9000, 24000]}, "nothing holds"), ({"wheelbase": 5000}, "wheels are"), ({"girder": (900, 100)}, "girders aren't")])
def test_another_crane_than_asked_is_found(changes, says):
    assert any(says in p for p in wrong(built(), **changes))


def test_a_runway_without_columns_or_with_parts_gone_is_found():
    got = built(columns=False)
    assert any("nothing holds" in p for p in wrong(got))
    got = built(bracket={"profile": "HEB200", "face_mm": 450}, columns=False)
    assert any("on no column" in p for p in wrong(got))
    got = built()
    for kind, says in (("beam", "gap"), ("rail", "no rail"), ("stop", "stop is missing")):
        parts = {**got[3], kind: [m for i, m in enumerate(got[3][kind]) if i != 1]}
        assert any(says in p for p in ck.runway(parts, got[4], got[5])), kind


def test_a_hook_that_hangs_from_nothing_is_found():
    got = built(hook_top_mm=3000)
    verts, faces = got[2]
    label = ck.pieces(verts, faces)
    low = verts[:, 2].argmin()
    rope = next(i for i in np.unique(label) if i != label[low] and abs(verts[label == i][:, 2].min() - verts[label == label[low]][:, 2].max()) < 1)
    keep = label[faces[:, 0]] != rope
    assert any("from nothing" in p for p in ck.bridge(verts, faces[keep], got[5])["problems"])


@pytest.mark.parametrize("seed", range(20))
def test_random_cranes_are_what_the_check_expects(seed):
    r = random.Random(9300 + seed)
    turn, bays, bay = r.uniform(0, 2 * np.pi), r.randrange(2, 6), r.randrange(4000, 8000, 50)
    span, rail = r.randrange(5000, 28000, 50), r.randrange(4000, 12000, 50)
    long = bays * bay
    step = {"start_mm": [1000, 2000], "end_mm": [1000 + long * np.cos(turn), 2000 + long * np.sin(turn)], "span_mm": span, "rail_top_mm": rail, "supports_mm": [i * bay for i in range(bays + 1)],
            "girders": r.choice([1, 2]), "approach_mm": [r.randrange(900, 1500, 10), r.randrange(900, 1500, 10)]}
    if r.random() < 0.5:
        step["bracket"] = {"profile": "HEB200", "face_mm": r.randrange(200, 900, 10)}
    assert wrong(built(**step)) == []


def test_what_it_lifts_is_written_on_it():
    assert built(capacity_t=5)[1].ObjectType == "Overhead crane, 5 t" and built(capacity_t=3.2)[1].ObjectType == "Overhead crane, 3.2 t"


def test_its_outline_is_not_weighed_as_solid_steel(tmp_path):
    import csv
    import weightcheck
    import weights
    ifc = built(capacity_t=5)[0]

    def rows(**asked):
        weights.write(ifc, tmp_path / "weights.csv", asked)
        problems, warnings, _ = weightcheck.check(ifc, tmp_path / "weights.csv", asked)
        with open(tmp_path / "weights.csv", encoding="utf-8", newline="") as fh:
            return problems, {r["Group"]: r for r in csv.DictReader(fh)}
    problems, got = rows()
    assert problems == [] and got["CR-1"]["Not_weighed"] == "CR-1" and got["CR-1"]["Empty_kg"] == ""
    problems, got = rows(items={"CR-1": 4200})
    assert problems == [] and float(got["CR-1"]["Empty_kg"]) == 4200
