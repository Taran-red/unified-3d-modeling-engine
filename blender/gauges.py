"""Gauges and transmitters on a pipe: a coupling on the outside of the pipe, a root valve (not for temperature), a stem and a case. Plain numbers in
mm, seen from the middle of the pipe; gaugework.py makes them IFC, gaugecheck.py measures them without this file. Plain shapes of a likely size."""
import numpy as np

KINDS = {  # (IFC class, type, has a root valve, what lists call it)
    "pressure_gauge": ("IfcFlowInstrument", "PRESSUREGAUGE", True, "pressure gauge"), "thermometer": ("IfcFlowInstrument", "THERMOMETER", False, "thermometer"),
    "pressure_transmitter": ("IfcSensor", "PRESSURESENSOR", True, "pressure transmitter"), "temperature_transmitter": ("IfcSensor", "TEMPERATURESENSOR", False, "temperature transmitter")}
COUPLING, STEM, VALVE = (36.0, 30.0), 16.0, (44.0, 50.0)  # diameter and length; diameter; diameter and length
CASE, DEEP = 100.0, 50.0
SAME = 0.01


def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _square(way, facing):
    if abs(way @ facing) > 1e-3:
        raise ValueError("facing has to be square to the pipe it sits on")


def layout(kind, od, way, facing, case=None, reach=None, front=None):
    """{"solids": [{"name", "start", "end", "dia"}], "reach", "front"}: from the middle of the pipe, which runs along way. reach: to the middle of the case;
    front: the way it is read from."""
    way, up, case = _unit(way), _unit(facing), CASE if case is None else float(case)
    _square(way, up)
    if not 40 <= case <= 300:
        raise ValueError(f"case_mm must be 40 to 300, not {case:g}")
    valve, bare = KINDS[kind][2], od / 2 + COUPLING[1]
    least = bare + (VALVE[1] + 20 if valve else 20) + case / 2
    reach = od / 2 + (130 if valve else 80) + case / 2 if reach is None else float(reach)
    if reach < least - SAME:
        raise ValueError(f"reach_mm must be at least {least:.0f}, not {reach:g}: coupling{', root valve' if valve else ''} and case have to fit between")
    if front is None:
        side = np.cross(up, [0, 0, 1.0]) if abs(up[2]) < 0.9 else np.cross(way, up)
        front = _unit(side)
    front = _unit(front)
    if abs(front @ up) > 1e-3:
        raise ValueError("front has to be square to facing: the dial looks to a side of its stem")
    on = lambda d, off=0.0, along=way: up * d + along * off  # noqa: E731
    deep = DEEP if "gauge" in kind or kind == "thermometer" else 1.4 * case
    solids = [{"name": "coupling", "start": on(od / 2), "end": on(bare), "dia": COUPLING[0]}, {"name": "stem", "start": on(bare), "end": on(reach), "dia": STEM}]
    if valve:
        mid = bare + 10 + VALVE[1] / 2
        solids += [{"name": "root valve", "start": on(bare + 10), "end": on(bare + 10 + VALVE[1]), "dia": VALVE[0]}, {"name": "handle", "start": on(mid), "end": on(mid, 70), "dia": 10.0}]
    solids.append({"name": "case", "start": on(reach, -deep / 2, front), "end": on(reach, deep / 2, front), "dia": case})
    return {"solids": solids, "reach": reach, "front": front}


def place(pieces, near, facing):
    """Where on a run it goes: (index of the straight pipe, the way that runs, the point on its middle)."""
    near, best = np.asarray(near, float), None
    for i, p in enumerate(pieces):
        if p["kind"] == "pipe":
            long = float(np.linalg.norm(p["end"] - p["start"]))
            way = (p["end"] - p["start"]) / long
            at = float((near - p["start"]) @ way)
            away = float(np.linalg.norm(p["start"] + way * np.clip(at, 0, long) - near))
            if best is None or away < best[0] - 1e-6:
                best = (away, i, way, at, long)
    if best is None:
        raise ValueError("this run has no straight pipe for it")
    away, i, way, at, long = best
    _square(way, _unit(facing))
    if away > 200:
        raise ValueError(f"near_mm is {away:.0f} mm from the pipe")
    room = COUPLING[0] / 2 + 10
    if at < room or long - at < room:
        raise ValueError(f"it needs {room:g} mm of straight pipe on both sides: the straight nearest to it runs from {_say(pieces[i]['start'])} to {_say(pieces[i]['end'])}")
    return i, way, pieces[i]["start"] + way * at


def on_run(asked, pieces, od):
    """Each gauge of a run on its pipe: [{**asked, "piece", "along", "at", "way", **layout}], in the order the line runs. Raises ValueError that names the one that doesn't fit."""
    out = []
    for g in asked:
        try:
            i, way, at = place(pieces, g["near"], g["facing"])
            out.append({**g, "piece": i, "along": float(np.linalg.norm(at - pieces[i]["start"])), "at": at, "way": way, **layout(g["kind"], od, way, g["facing"], g.get("case"), g.get("reach"), g.get("front"))})
        except ValueError as exc:
            raise ValueError(f"{g['name']}: {exc}") from None
    out.sort(key=lambda g: (g["piece"], g["along"]))
    for a, b in zip(out, out[1:]):
        if a["piece"] == b["piece"] and b["along"] - a["along"] < COUPLING[0] + 20 and a["facing"] @ b["facing"] > 0.5:
            raise ValueError(f"{b['name']} is {b['along'] - a['along']:.0f} mm from {a['name']}: their couplings need {COUPLING[0] + 20:g} mm")
    return out


def _say(p):
    return str([round(float(c)) for c in p])
