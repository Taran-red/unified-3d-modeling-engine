"""The verifier's own measuring of an overhead crane: it takes the finished bridge apart into its pieces, finds rails, wheels, girders and hook among them from the job's sizes, and
follows the runway from support to support. Plain numpy; shares no code with cranes.py. x runs along the runway from its start, y to the left from the middle, z up from the floor, mm."""
import numpy as np

from conveyorcheck import pieces

INCH = 25.4


def _box(mesh):
    v = np.asarray(mesh[0], float)
    return v.min(0), v.max(0)


def bridge(verts, faces, want):
    """want: length, span, rail_top, girders; hook_top, hook_at, at, approach (left, right), wheelbase, girder (wide, high): None where the job leaves it open.
    {"problems", "top", "hook_top", "hook" (x0, y0, x1, y1 it gets to), "free" (lo, hi) the room that has to be empty}."""
    verts, faces, said = np.asarray(verts, float), np.asarray(faces, int), []
    label = pieces(verts, faces)
    boxes = [(verts[label == i].min(0), verts[label == i].max(0)) for i in np.unique(label[faces[:, 0]])]
    size = [b - a for a, b in boxes]
    near = lambda a, b, by=2.0: abs(a - b) <= by  # noqa: E731
    half, top = want["span"] / 2, want["rail_top"]

    wheels = [(a, b) for (a, b), s in zip(boxes, size) if near(a[2], top) and near(s[0], s[2], 3)]
    if len(wheels) != 4 or any(not near(abs(a[1] + b[1]) / 2, half) for a, b in wheels):
        said.append(f"{len(wheels)} wheels stand on the rails, expected two on each, {want['span']:.0f} mm apart")
    spread = sorted({round(float(a[0] + b[0]) / 2) for a, b in wheels})
    at = (spread[0] + spread[-1]) / 2 if spread else float(verts[:, 0].mean())
    if want.get("wheelbase") and spread and not near(spread[-1] - spread[0], want["wheelbase"]):
        said.append(f"its wheels are {spread[-1] - spread[0]:.0f} mm apart along the rail, expected {want['wheelbase']:.0f}")
    if not near(at, want["length"] / 2 if want.get("at") is None else want["at"]):
        said.append(f"it stands at {at:.0f} mm of its runway")
    beams = [(a, b) for (a, b), s in zip(boxes, size) if s[1] >= want["span"]]
    if len(beams) != want["girders"]:
        said.append(f"it has {len(beams)} girder(s) from rail to rail, expected {want['girders']}")
    if want.get("girder") and any(not near(b[0] - a[0], want["girder"][0]) or not near(b[2] - a[2], want["girder"][1]) for a, b in beams):
        said.append(f"its girders aren't {want['girder'][0]:.0f} x {want['girder'][1]:.0f} mm")
    ends = [(a, b) for (a, b), s in zip(boxes, size) if s[1] < 400 and near(abs(a[1] + b[1]) / 2, half) and a[2] > top + 2]
    if len(ends) != 2 or any(not near(a[2], e[1][2]) for a, _ in beams for e in ends):
        said.append("its girders don't lie on two end carriages")
    hook = min(boxes, key=lambda b: b[0][2])
    y, low = float(hook[0][1] + hook[1][1]) / 2, float(hook[0][2])
    if want.get("hook_top") is not None and not near(low, want["hook_top"]):
        said.append(f"its hook is {low:.0f} mm up, expected {want['hook_top']:.0f}")
    left, right = want["approach"]
    if not near(y, want.get("hook_at") or 0.0) or not -half + right - 2 <= y <= half - left + 2:
        said.append(f"its hook hangs {y:.0f} mm from the middle")
    column = [(a, b) for a, b in boxes if a[1] - 2 <= y <= b[1] + 2 and a[0] - 2 <= (hook[0][0] + hook[1][0]) / 2 <= b[0] + 2]
    reached = low
    for a, b in sorted(column, key=lambda p: p[0][2]):  # hook, rope, hoist, girder: each on the one before
        if a[2] > reached + 2:
            break
        reached = max(reached, b[2])
    if beams and reached < max(a[2] for a, _ in beams) - 2:
        said.append("its hook hangs from nothing")
    lo, hi = verts.min(0), verts.max(0)
    if want["girders"] == 2 and not any(a[2] >= beams[0][1][2] - 2 for a, _ in boxes if beams):
        said.append("there is no hoist on its girders")
    wide = max([b[0] - a[0] for a, b in boxes] or [0])
    stop = want["stop"]
    return {"problems": said, "top": float(hi[2]), "hook_top": low, "hook": (stop + wide / 2, -half + right, want["length"] - stop - wide / 2, half - left),
            "free": ((stop, float(lo[1]) - 2 * INCH, top), (want["length"] - stop, float(hi[1]) + 2 * INCH, float(hi[2]) + 3 * INCH))}


def runway(parts, others, want):
    """What is wrong with the runway. parts: {"beam", "rail", "stop", "bracket": meshes}; others: [(name, mesh)] of everything else near it; want: length, span, rail_top,
    supports, depth and width of the beams, face (from rail to column with brackets, else None)."""
    said, top, half = [], want["rail_top"], want["span"] / 2
    boxes = {k: [_box(m) for m in parts[k]] for k in parts}
    thick = None
    for side, y in (("left", half), ("right", -half)):
        rails = [b for b in boxes["rail"] if b[0][1] < y < b[1][1]]
        if len(rails) != 1 or abs(rails[0][1][2] - top) > 2 or abs(rails[0][0][1] + rails[0][1][1] - 2 * y) > 4:
            said.append(f"there is no rail with its top at {top:.0f} mm on the {side}")
            continue
        thick = rails[0][1][2] - rails[0][0][2]
        beams = sorted((b for b in boxes["beam"] if abs(b[0][1] + b[1][1] - 2 * y) < 4), key=lambda b: b[0][0])
        reach = 0.0
        for a, b in beams:
            if a[0] > reach + 2:
                said.append(f"the {side} runway beam has a gap at {reach:.0f} mm")
            if abs(b[2] - (top - thick)) > 2 or abs(b[2] - a[2] - want["depth"]) > 2 or abs(b[1] - a[1] - want["width"]) > 2:
                said.append(f"the {side} runway beam at {a[0]:.0f} mm isn't {want['depth']:.0f} x {want['width']:.0f} mm right under its rail")
            reach = max(reach, b[0])
        if not beams or beams[0][0][0] > 2 or abs(reach - want["length"]) > 2:
            said.append(f"the {side} runway beam goes to {reach:.0f} mm, expected {want['length']:.0f}")
        stops = [b for b in boxes["stop"] if b[0][1] < y < b[1][1] and b[1][2] > top + 50]
        if not any(a[0] <= 2 for a, _ in stops) or not any(b[0] >= want["length"] - 2 for _, b in stops):
            said.append(f"a stop is missing at an end of the {side} rail")
        under = top - thick - want["depth"]
        for x in want["supports"]:
            lo, hi = (max(x - 200, 0), y - 100, under - 3), (min(x + 200, want["length"]), y + 100, under + 3)
            on = lambda b: all(b[0][k] <= hi[k] and b[1][k] >= lo[k] for k in range(2)) and lo[2] <= b[1][2] <= hi[2]  # noqa: B023,E731
            mine = [b for b in boxes["bracket"] if on(b)]
            if not mine and not any(on(_box(m)) for _, m in others):
                said.append(f"nothing holds the {side} runway beam at {x:.0f} mm")
            if want["face"] is None:
                continue
            out = y + np.sign(y) * want["face"]
            for a, b in mine:
                end = b[1] if y > 0 else a[1]
                tip = ((a[0] + b[0]) / 2, out, (a[2] + b[2]) / 2)
                touches = any(all(p[k] - 5 <= tip[k] <= q[k] + 5 for k in range(3)) for p, q in (_box(m) for _, m in others))
                if abs(end - out) > 2 or not touches:
                    said.append(f"the {side} bracket at {x:.0f} mm is on no column")
    return said
