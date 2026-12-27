"""The verifier's own measuring of a platform (blender/platformcheck.py) on parts made here from plain boxes and I sections. Plain numpy, no Blender."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
import framing  # noqa: E402
import platformcheck as pk  # noqa: E402
import platforms  # noqa: E402

BOX = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
ASKED = {"length": 6000, "width": 3000, "top": 5000, "deck": 30, "railing": 1100, "ladders": [{"side": "end", "at": 1500}], "openings": [{"side": "left", "at": 1000, "width": 900}]}


def box(x0, y0, z0, x1, y1, z1):
    return np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float), BOX


def joined(solids):
    verts, faces, n = [], [], 0
    for v, f in solids:
        verts.append(v)
        faces.append(f + n)
        n += len(v)
    return np.vstack(verts), np.vstack(faces)


def on(side, a, b, inset, thick, low, high, length=6000, width=3000):
    c, d = inset - thick / 2, inset + thick / 2
    return {"right": box(a, c, low, b, d, high), "left": box(a, width - d, low, b, width - c, high),
            "start": box(c, a, low, d, b, high), "end": box(length - d, a, low, length - c, b, high)}[side]


def model():
    r = platforms.layout(6000, 3000, 5000, framing.section("HEB 140"), framing.section("IPE 160"), framing.section("IPE 120"),
                         ladders=ASKED["ladders"], openings=ASKED["openings"])
    rails = [{"name": f"railing {i}", "mesh": joined([on(q["side"], b["from"], b["to"], b["inset"], b["thick"], 5000 + b["low"], 5000 + b["high"]) for b in q["bars"]]
              + [on(q["side"], p["at"] - 20, p["at"] + 20, q["inset"], 40, 5000 + p["low"], 5000 + p["high"]) for p in q["posts"]])} for i, q in enumerate(r["railings"], 1)]
    lad = r["ladders"][0]
    x = 6000 + lad["off"]
    solids = [box(x - 10, 1500 - 225, z - 10, x + 10, 1500 + 225, z + 10) for z in lad["rungs"]]
    solids += [box(x - 30, 1500 + s * 231 - 6, 0, x + 30, 1500 + s * 231 + 6, 5000) for s in (-1, 1)]
    solids += [box(x - 30, 1500 + s * 356 - 6, 5000, x + 30, 1500 + s * 356 + 6, 6100) for s in (-1, 1)]
    for z in lad["hoops"]:
        solids += [box(x + 700, 1150, z - 25, x + 706, 1850, z + 25), box(x, 1144, z - 25, x + 706, 1150, z + 25), box(x, 1850, z - 25, x + 706, 1856, z + 25)]
    return {"deck": box(0, 0, 4970, 6000, 3000, 5000), "railings": rails, "ladders": [{"name": "ladder 1", "mesh": joined(solids)}]}


def moved(mesh, by):
    return mesh[0] + np.array(by, float), mesh[1]


def test_a_right_platform_has_no_problems():
    r = pk.measure(model(), ASKED)
    assert r["problems"] == [] and r["railing_mm"] == pytest.approx(1100, abs=1)
    assert 250 <= r["ladders"][0]["rungs_mm"] <= 300 and r["ladders"][0]["clear_mm"] == pytest.approx(450, abs=1)


def plant(m, what):
    if what == "deck low":
        m["deck"] = moved(m["deck"], [0, 0, -40])
    elif what == "deck short":
        m["deck"] = box(0, 0, 4970, 5800, 3000, 5000)
    elif what == "railing low":
        m["railings"] = [{**q, "mesh": moved(q["mesh"], [0, 0, -150])} for q in m["railings"]]
    elif what == "railing gone":
        m["railings"] = m["railings"][1:]
    elif what == "railing across the ladder":
        m["railings"].append({"name": "railing 9", "mesh": on("end", 1100, 1900, 26, 40, 5000, 6100)})
    elif what == "ladder aside":
        m["ladders"][0]["mesh"] = moved(m["ladders"][0]["mesh"], [0, 200, 0])
    elif what == "ladder off the ground":
        m["ladders"][0]["mesh"] = moved(m["ladders"][0]["mesh"], [0, 0, 100])
    elif what == "ladder too close":
        m["ladders"][0]["mesh"] = moved(m["ladders"][0]["mesh"], [-90, 0, 0])
    elif what == "ladder gone":
        m["ladders"] = []
    return m


@pytest.mark.parametrize("what, says", [
    ("deck low", "deck's top"), ("deck short", "deck"), ("railing low", "rail"), ("railing gone", "no railing"), ("railing across the ladder", "in the way"),
    ("ladder aside", "ladder"), ("ladder off the ground", "ground"), ("ladder too close", "from the deck"), ("ladder gone", "no ladder")])
def test_a_planted_fault_is_named(what, says):
    assert any(says in p for p in pk.measure(plant(model(), what), ASKED)["problems"])


def test_a_missing_rung_and_a_missing_cage_are_named():
    m = model()
    v, f = m["ladders"][0]["mesh"]
    gone = {i for i in range(5 * 8, 6 * 8)}
    m["ladders"][0]["mesh"] = v, np.array([t for t in f if not set(t) <= gone])
    assert any("rungs" in p for p in pk.measure(m, ASKED)["problems"])
    m = model()
    v, f = m["ladders"][0]["mesh"]
    first = (len(platforms.layout(6000, 3000, 5000, framing.section("HEB 140"), framing.section("IPE 160"), framing.section("IPE 120"), ladders=ASKED["ladders"])["ladders"][0]["rungs"]) + 4) * 8
    m["ladders"][0]["mesh"] = v, np.array([t for t in f if t.max() < first])
    assert any("cage" in p for p in pk.measure(m, ASKED)["problems"])


def test_what_hangs_low_over_the_deck_is_named_but_not_what_stands_on_it_or_beside_it():
    others = {"duct": box(1000, 500, 6500, 5000, 900, 6900), "high beam": box(0, 0, 7100, 6000, 200, 7300), "pump": box(2000, 1000, 5000, 3000, 2000, 6500), "tank beside": box(-3000, 0, 0, 0, 3000, 9000)}
    assert pk.hanging(others, ASKED) == ["duct"]
