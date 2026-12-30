"""Isometrics of pipe lines nobody designed: random routes, sizes, valves, gauges and branches, drawn by blender/isometric.py and checked
against their solids with the verifier's code. Needs IfcOpenShell 0.9 like test_elements_ifc.py; skipped otherwise."""
import numpy as np
import pytest

from test_isometric_ifc import drawn, measured  # noqa: I001  (also puts blender/ on the path, and skips without IfcOpenShell 0.9)
from test_pipework_ifc import Plant

import isocheck  # noqa: E402
import isometric  # noqa: E402
import pipework  # noqa: E402

AXES = "xyz"


def route(rng):
    """Corners of a line with no two moves along the same axis in a row, at least 900 mm long each, that never comes near itself."""
    while True:
        at, last = [np.array([0.0, 0.0, 6000.0])], None
        for _ in range(int(rng.integers(2, 6))):
            last = int(rng.choice([a for a in range(3) if a != last]))
            at.append(at[-1] + np.eye(3)[last] * rng.choice([-1, 1]) * round(float(rng.uniform(900, 3500))))
        legs = list(zip(at, at[1:]))
        apart = lambda p, q: max(max(min(p[0][k], p[1][k]) - max(q[0][k], q[1][k]), min(q[0][k], q[1][k]) - max(p[0][k], p[1][k])) for k in range(3))  # noqa: E731
        if all(apart(p, q) > 500 for i, p in enumerate(legs) for q in legs[i + 2:]):
            return at


def facing(way):
    k = int(np.argmax(np.abs(way)))
    return ("+" if way[k] > 0 else "-") + AXES[k]


def line(rng):
    """The pipe feature, what it holds: its gauges and valves with where they are."""
    at = route(rng)
    moves = [{f"{facing(b - a)[1]}_mm": float(b[AXES.index(facing(b - a)[1])])} for a, b in zip(at, at[1:-1])]
    f = {"size": str(rng.choice(["DN50", "DN80", "DN100"])), "from": {"at_mm": at[0].tolist(), "facing": facing(at[0] - at[1])}, "via": moves,
         "to": {"at_mm": at[-1].tolist(), "facing": facing(at[-1] - at[-2])}}
    legs = [(a, b) for a, b in zip(at, at[1:]) if np.linalg.norm(b - a) > 1700]
    gauges, valves = [], {}
    for n, i in enumerate(rng.permutation(len(legs))):
        a, b = legs[i]
        spot = a + (b - a) * 0.5
        if n % 2 == 0:
            side = next(s for s in ("+z", "+x", "+y") if s[1] != facing(b - a)[1])
            gauges.append({"name": f"PI-{n}", "kind": "pressure_gauge", "near_mm": spot.tolist(), "facing": side})
        else:
            valves[f"V-{n}"] = "ball"
            f.setdefault("valves", []).append({"name": f"V-{n}", "kind": "ball", "near_mm": spot.tolist()})
    return {**f, **({"gauges": gauges} if gauges else {})}, gauges, valves, at


@pytest.mark.parametrize("seed", [*range(12), 104, 105, 114])  # the last three have a gauge at half a millimetre, which the check once refused
def test_random_lines_are_drawn_as_their_solids_are(seed):
    rng = np.random.default_rng(seed)
    f, gauges, valves, at = line(rng)
    p = Plant()
    p.pipe("p", **f)
    pipework.finish(p.ifc)
    (got,), _ = isometric.collect(p.ifc)
    got["extra"] = pipework.joints(got["guid"])
    pieces = isometric.in_order(got)
    assert np.linalg.norm(pieces[0]["enters"] - at[0]) < 0.01, "it starts at its from"
    walked = {}  # which way each piece is entered, from the route alone: at its end nearer to the start along the line
    far = lambda q: min((sum(np.linalg.norm(v - u) for u, v in zip(at[:i], at[1:i + 1])) + np.linalg.norm(q - a), i) for i, (a, b) in enumerate(zip(at, at[1:]))  # noqa: E731
                        if np.linalg.norm(np.cross(q - a, b - a)) / np.linalg.norm(b - a) < 1 and -1 < (q - a) @ (b - a) / np.linalg.norm(b - a) < np.linalg.norm(b - a) + 1)[0]
    for q in got["pieces"]:
        walked[q["guid"]] = min(q["ends"][:2], key=far)
    root, room = drawn(got)
    real = {**measured(p, "P", valves), "flow": walked, "extra": got["extra"], "gauges": [{"name": g["name"], "at": tuple(g["near_mm"])} for g in gauges]}
    assert isocheck.problems(root, real, *room) == [], f
    for g in real["gauges"]:  # said 2 mm too high, and the check sees it
        off = {**real, "gauges": [{**h, "at": (*h["at"][:2], h["at"][2] - 2 * (h is g))} for h in real["gauges"]]}
        assert any(g["name"] in s for s in isocheck.problems(root, off, *room))
