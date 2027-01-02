"""An overhead crane and its runway from sizes: runway beams, rails, stops, brackets on the columns, and the bridge with its hoist and hook. Plain numbers in mm, no Blender:
cranework.py builds it, check_job refuses with the same code what can't work, and the verifier measures the result with cranecheck.py. x runs along the runway from its start,
y across it to the left from the middle between the rails, z up from the floor.

Free of everything else: 3 inches over the crane and 2 inches beside it (https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.179, (b)(6)(i)); other
countries and every maker ask for their own. The sizes that the job leaves out are rough ones for drawing, not from a maker's table. No strength is calculated."""

import math

OVER, SIDE = 76.2, 50.8
RAIL = (50.0, 40.0)  # wide, high
STOP = (150.0, 120.0, 250.0)  # along, across, above the beam
WHEEL, CARRIAGE, RAISED = (200.0, 60.0), (200.0, 250.0), 50.0  # diameter and width of a wheel; an end carriage wide, high, and its underside above the rail
HOIST = {1: (700.0, 900.0, 500.0), 2: (1400.0, 1200.0, 600.0)}  # along the runway, along the girder, high
HOOK, ROPE = (250.0, 350.0), 60.0  # the block: square on plan, high; the ropes drawn as one bar
LEAST = {"span": 2000.0, "length": 4000.0}


def _round(v, to):
    return float(round(v / to) * to)


def said(value, f, section):
    """layout()'s arguments from a job step; value works a number out, section a profile (framing.section)."""
    a, b = ([value(c) for c in f[k]] for k in ("start_mm", "end_mm"))
    profile = lambda p: section(p if isinstance(p, str) else {k.removesuffix("_mm"): v if k == "shape" else value(v) for k, v in p.items()})  # noqa: E731
    got = {"length": math.dist(a, b), "span": value(f["span_mm"]), "rail_top": value(f["rail_top_mm"]), "runway": profile(f["runway"])}
    got["supports"] = [value(s) for s in f["supports_mm"]]
    for key in ("wheelbase", "hook_top", "hook_at", "at"):
        if key + "_mm" in f:
            got[key] = value(f[key + "_mm"])
    if "girders" in f:
        got["girders"] = int(value(f["girders"]))
    if "girder_mm" in f:
        got["girder"] = tuple(value(v) for v in f["girder_mm"])
    if "approach_mm" in f:
        got["approach"] = tuple(value(v) for v in f["approach_mm"])
    if "bracket" in f:
        got["bracket"] = profile(f["bracket"]["profile"])
        got["face"] = value(f["bracket"]["face_mm"])
    return got


def layout(length, span, rail_top, runway, supports, girders=1, girder=None, wheelbase=None, approach=(1000.0, 1000.0), hook_top=None, hook_at=0.0, at=None, bracket=None, face=None):
    """{"parts", "sweep" ((lo), (hi)) the room the bridge needs on its way, "hook" ((x0, y0), (x1, y1)) where the hook gets to, "hook_top", "top", "beside", "carriage"}.
    runway, bracket: sections as framing.section() gives them; supports: where the beams are held, from the start; approach: how near the hook gets to the left and the right rail;
    at: where the bridge is drawn along the runway; hook_at: and its hook, to the left of the middle; face: from a rail's middle to the column behind it."""
    for name, value in (("span", span), ("length", length)):
        if value < LEAST[name]:
            raise ValueError(f"{'a span' if name == 'span' else 'a runway'} of {value:g} mm is too short for a crane: {LEAST[name]:g} or more")
    if runway["shape"] != "i" or bracket is not None and bracket["shape"] != "i":
        raise ValueError("the runway beams and the brackets have to be of an I section (HEA, HEB, IPE or shape i)")
    if girders not in (1, 2):
        raise ValueError(f"a bridge has 1 or 2 girders, not {girders:g}")
    supports = [float(s) for s in supports]
    if len(supports) < 2:
        raise ValueError("a runway needs two supports or more")
    if any(b - a < 1000 for a, b in zip(supports, supports[1:])):
        raise ValueError("the runway's supports have to be in order, 1000 mm apart or more")
    if supports[0] < -0.5 or supports[-1] > length + 0.5:
        raise ValueError(f"the supports have to be between 0 and the runway's {length:g} mm")
    under = rail_top - RAIL[1] - runway["depth"]
    if under - (bracket["depth"] if bracket else 0) < 0:
        raise ValueError(f"the rail's top at {rail_top:g} mm leaves no room for the beam under it")
    wide, deep = girder or (_round(max(250, span / 40), 10), _round(max(300, span / 20), 50))
    base = wheelbase or _round(max(2000, span / 7), 100)
    half, parts = span / 2, []

    cuts = [0.0, *supports[1:-1], float(length)]
    for side, y in (("left", half), ("right", -half)):
        parts += [{"kind": "runway", "bay": i, "side": side, "start": a, "end": b, "y": y, "top": rail_top - RAIL[1]} for i, (a, b) in enumerate(zip(cuts, cuts[1:]), 1)]
        parts.append({"kind": "rail", "side": side, "lo": (STOP[0], y - RAIL[0] / 2, rail_top - RAIL[1]), "hi": (length - STOP[0], y + RAIL[0] / 2, rail_top)})
        for end, x in (("start", 0.0), ("end", length - STOP[0])):
            parts.append({"kind": "stop", "side": side, "end": end, "lo": (x, y - STOP[1] / 2, rail_top - RAIL[1]), "hi": (x + STOP[0], y + STOP[1] / 2, rail_top - RAIL[1] + STOP[2])})
    beside = CARRIAGE[0] / 2
    if bracket is not None:
        if face is None:
            raise ValueError("brackets need face_mm, from the rail's middle to the column they are on")
        if face < beside + SIDE or face < runway["width"] / 2:
            raise ValueError(f"the column's face is {face:g} mm from the rail: the crane passes it only from {max(beside + SIDE, runway['width'] / 2):.0f} mm on")
        for i, x in enumerate(supports, 1):
            for side, way in (("left", 1), ("right", -1)):
                parts.append({"kind": "bracket", "number": i, "side": side, "start": (x, way * (half + face)), "end": (x, way * (half - runway["width"] / 2)), "top": under})

    gauge = HOIST[2][0] + wide if girders == 2 else 0.0  # between the middles of two girders
    carriage = max(base + WHEEL[0] + 100, gauge + wide)
    at = length / 2 if at is None else at
    if length < 2 * STOP[0] + carriage:
        raise ValueError(f"the runway of {length:g} mm is too short for its bridge, whose end carriages are {carriage:g} mm long")
    if at - carriage / 2 < STOP[0] or at + carriage / 2 > length - STOP[0]:
        raise ValueError(f"the bridge at {at:g} mm would be past a stop: its end carriages are {carriage:g} mm long, so from {STOP[0] + carriage / 2:g} to {length - STOP[0] - carriage / 2:g}")
    low = rail_top + RAISED
    high = low + CARRIAGE[1]
    for side, y in (("left", half), ("right", -half)):
        parts.append({"kind": "carriage", "side": side, "lo": (at - carriage / 2, y - beside, low), "hi": (at + carriage / 2, y + beside, high)})
        parts += [{"kind": "wheel", "side": side, "at": (at + k * base / 2, y, rail_top + WHEEL[0] / 2), "diameter": WHEEL[0], "wide": WHEEL[1]} for k in (-1, 1)]
    for k in ((0,) if girders == 1 else (-1, 1)):
        x = at + k * gauge / 2
        parts.append({"kind": "girder", "lo": (x - wide / 2, -half - beside, high), "hi": (x + wide / 2, half + beside, high + deep)})
    along, across, tall = HOIST[girders]
    reach = (-half + approach[1], half - approach[0])
    if min(approach) < beside + across / 2 or reach[0] >= reach[1]:
        raise ValueError(f"the hook can't get {min(approach):g} mm near a rail, or not anywhere with {approach[0]:g} and {approach[1]:g}: its hoist needs {beside + across / 2:g} on each side")
    if not reach[0] <= hook_at <= reach[1]:
        raise ValueError(f"the hook at {hook_at:g} mm from the middle is out of its reach, {reach[0]:g} to {reach[1]:g}")
    foot = high - tall if girders == 1 else high + deep
    bottom = foot if girders == 1 else high  # under the girder it hangs between the carriages
    parts.append({"kind": "hoist", "lo": (at - along / 2, hook_at - across / 2, foot), "hi": (at + along / 2, hook_at + across / 2, foot + tall)})
    highest = bottom - HOOK[1] - 150
    hook_top = _round(highest - 25, 50) if hook_top is None else hook_top
    if not HOOK[1] <= hook_top <= highest:
        raise ValueError(f"the hook's highest place at {hook_top:g} mm isn't possible: from {HOOK[1]:g} to {highest:.0f} under this hoist")
    parts.append({"kind": "rope", "lo": (at - ROPE / 2, hook_at - ROPE / 2, hook_top + HOOK[1]), "hi": (at + ROPE / 2, hook_at + ROPE / 2, foot)})
    parts.append({"kind": "hook", "lo": (at - HOOK[0] / 2, hook_at - HOOK[0] / 2, hook_top), "hi": (at + HOOK[0] / 2, hook_at + HOOK[0] / 2, hook_top + HOOK[1])})
    top = high + deep + (tall if girders == 2 else 0)
    travel = (STOP[0] + carriage / 2, length - STOP[0] - carriage / 2)
    return {"parts": parts, "sweep": ((STOP[0], -half - beside - SIDE, rail_top), (length - STOP[0], half + beside + SIDE, top + OVER)), "hook": ((travel[0], reach[0]), (travel[1], reach[1])),
            "hook_top": hook_top, "top": top, "beside": beside, "carriage": carriage, "low": min(foot, rail_top)}
