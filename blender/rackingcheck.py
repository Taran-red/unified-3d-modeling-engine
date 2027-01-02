"""The verifier's own measuring of pallet racking: from the job's sizes alone it looks for every frame, pair of beams and spacer, measures the room between them, counts the
pallets that fit, and says what has to stay free (every pallet place, the aisles, tunnels, the room above). Plain numpy; shares no code with racking.py, which lays it out.

Everything is in the racking's own axes: x along the rows, y across them to the left, z up from the floor, all in mm. Clearances: EN 15620 as published at
https://www.mecalux.com/warehouse-manual/warehouse-design/forklift-aisle-width."""
import numpy as np

# up to this height of the level a pallet stands on: (beside it, above it), by truck
SIDE_FRONT = [(3000, 75, 75), (6000, 75, 100), (9000, 75, 125), (12000, 100, 150), (13000, 100, 150)]
ROOM = {"counterbalance": SIDE_FRONT, "reach": SIDE_FRONT, "turret_man_up": [(15000, 75, 75)],
        "turret_man_down": [(3000, 75, 75), (6000, 75, 100), (9000, 75, 125), (12000, 100, 150), (15000, 100, 175)]}


def _room(truck, z):
    return next(((side, up) for high, side, up in ROOM[truck] if z <= high + 0.5), (np.inf, np.inf))


def _box(p):
    return p["verts"].min(0), p["verts"].max(0)


def _uprights(p):
    """Where a frame's uprights stand and how high they are: measured at their tops, a foot plate is wider."""
    v = p["verts"]
    top = v[v[:, 2] > v[:, 2].max() - 1]
    return np.array([*top.min(0)[:2], v[:, 2].min()]), np.array([*top.max(0)[:2], v[:, 2].max()])


def _bars(p):
    """The two beams of a pair as (from, to) across the row, or None if there aren't two with room between."""
    y = np.unique(np.round(p["verts"][:, 1], 1))
    gap = int(np.argmax(np.diff(y))) if len(y) > 1 else 0
    return (y[0], y[gap]), (y[gap + 1], y[-1]) if len(y) > 3 else None


def _lines(asked):
    """Where each row of frames starts across the racking, which of them stand back to back, and between which lies an aisle."""
    deep, over = asked.get("frame_depth", 1100), (asked["pallet"][1] - asked.get("frame_depth", 1100)) / 2
    at, pairs, aisles, y = [], [], [], 0.0
    for n, kind in enumerate(asked["rows"]):
        if n:
            aisles.append(len(at) - 1)
            y += deep + 2 * over + asked["aisle"]
        at.append(y)
        if kind == "double":
            pairs.append(len(at) - 1)
            y += deep + asked.get("back_gap", 200)
            at.append(y)
    return at, pairs, aisles


def measure(parts, asked):
    """parts: [{"name", "class", "verts", "faces"}]; asked: the job's sizes as racking.layout() names them, and "clear_above" (500). {"places", "per_bay", "aisles_mm", "high_mm",
    "free" ([(what, low corner, high corner)]), "parts", "problems"}."""
    wide, deep_load, load = asked["pallet"]
    deep, beam, bay, bays = asked.get("frame_depth", 1100), asked.get("beam", 120), asked["bay"], asked["bays"]
    levels, truck = asked["levels"], asked.get("truck", "reach")
    over, said, left = (deep_load - deep) / 2, [], list(parts)
    lines, pairs, aisles = _lines(asked)
    tall = levels[-1] + asked.get("above", 500)
    tunnels = {t["bay"]: t["height"] for t in asked.get("tunnels", [])}

    def take(kinds, middle, reach):
        near = [(float(np.abs((a + b) / 2 - middle).max()), i) for i, (a, b) in ((i, _box(p)) for i, p in enumerate(left) if p["class"] == kinds)]
        return left.pop(min(near)[1]) if near and min(near)[0] < reach else None

    stands, between = {}, {}
    for k, y in enumerate(lines):
        for i in range(bays + 1):
            x = i * (bay + 100)
            p = take("IfcMember", np.array([x + 50, y + deep / 2, tall / 2]), 300)
            if p is None:
                said.append(f"there is no frame at the {'start' if not i else f'end of bay {i}'} of row {k + 1}")
                continue
            a, b = stands[k, i] = _uprights(p)
            if np.abs(a - [x, y, 0]).max() > 1.5 or np.abs(b[:2] - [x + 100, y + deep]).max() > 1.5:
                said.append(f"{p['name']}: the frame stands at ({a[0]:.0f}, {a[1]:.0f}, {a[2]:.0f}) and is {b[0] - a[0]:.0f} x {b[1] - a[1]:.0f} mm, expected ({x:.0f}, {y:.0f}, 0) and 100 x {deep:.0f}")
            if abs(b[2] - tall) > 1.5:
                said.append(f"{p['name']} is {b[2]:.0f} mm high, expected {tall:.0f}")
    for k, y in enumerate(lines):
        for n in range(1, bays + 1):
            x = (n - 1) * (bay + 100) + 100
            for i, z in enumerate(levels, 1):
                if n in tunnels and z - beam < tunnels[n] - 0.5:
                    continue
                p = take("IfcBeam", np.array([x + bay / 2, y + deep / 2, z - beam / 2]), 150)
                if p is None:
                    said.append(f"there is no pair of beams at level {i} of bay {n} in row {k + 1}")
                    continue
                a, b = _box(p)
                between[k, n, i] = a, b
                if abs(b[2] - z) > 1.5 or abs(b[2] - a[2] - beam) > 1.5:
                    said.append(f"{p['name']}: the beams' top is at {b[2]:.0f} mm and they are {b[2] - a[2]:.0f} deep, expected {z:.0f} and {beam:.0f}")
                ends = [stands[k, e][1 - j][0] if (k, e) in stands else x + j * bay for j, e in enumerate((n - 1, n))]
                if abs(a[0] - ends[0]) > 1.5 or abs(b[0] - ends[1]) > 1.5:
                    said.append(f"{p['name']}: the beams run from {a[0]:.0f} to {b[0]:.0f} mm, their frames stand at {ends[0]:.0f} and {ends[1]:.0f}")
                one, two = _bars(p)
                if two is None or abs((a[1] + b[1]) / 2 - y - deep / 2) > 1.5 or a[1] < y - 1 or b[1] > y + deep + 1 or two[0] - one[1] > deep_load - 100 or two[0] - one[1] < deep_load / 2:
                    said.append(f"{p['name']}: the beams lie {a[1] - y:.0f} to {b[1] - y:.0f} mm across a frame of {deep:.0f}, a pallet {deep_load:.0f} mm deep has to rest on both")
    for k in pairs:
        for i in range(bays + 1):
            for one in range(max(2, int(np.ceil(levels[-1] / 2500)))):
                p = next((q for q in left if q["class"] == "IfcMember" and abs(_box(q)[0][0] + _box(q)[1][0] - 2 * (i * (bay + 100) + 50)) < 3
                          and abs(_box(q)[0][1] - lines[k] - deep) < 1.5 and abs(_box(q)[1][1] - lines[k + 1]) < 1.5 and 0 < _box(q)[0][2] and _box(q)[1][2] < tall), None)
                if p is None:
                    said.append(f"rows {k + 1} and {k + 2} have {one} spacer(s) between their frames at {i * (bay + 100):.0f} mm, two or more are needed")
                    break
                left = [q for q in left if q is not p]
    said += [f"{p['name']} was not asked for" for p in left]

    free, places, counts = [], 0, []
    for k, y in enumerate(lines):
        for n in range(1, bays + 1):
            x0 = stands[k, n - 1][1][0] if (k, n - 1) in stands else (n - 1) * (bay + 100) + 100
            x1 = stands[k, n][0][0] if (k, n) in stands else n * (bay + 100)
            shelves = [between[k, n, i] for i in range(1, len(levels) + 1) if (k, n, i) in between]
            floors = ([0.0] if asked.get("floor", True) and n not in tunnels else []) + [b[2] for _, b in shelves]
            side = max((_room(truck, z)[0] for z in levels))
            fit = int(np.floor((x1 - x0 - side) / (wide + side) + 1e-6))
            want = asked.get("per_bay") or fit
            if want > fit or fit < 1:
                said.append(f"bay {n} of row {k + 1} is {x1 - x0:.0f} mm wide: {want} pallet(s) of {wide:.0f} mm don't fit with {side:.0f} mm beside each")
            for z in floors:
                over_it = min((a[2] for a, _ in shelves if a[2] > z + 1), default=np.inf)
                if over_it - z < load + _room(truck, z)[1] - 0.5:
                    said.append(f"bay {n} of row {k + 1}: {over_it - z:.0f} mm between the pallet's floor at {z:.0f} mm and the beam above, a load {load:.0f} mm high needs {load + _room(truck, z)[1]:.0f}")
                free.append(("load", [x0, y - over, z], [x1, y + deep + over, z + load]))
            if n in tunnels:
                low = min((a[2] for a, _ in shelves), default=np.inf)
                if low < tunnels[n] - 0.5:
                    said.append(f"the tunnel through bay {n} of row {k + 1} is {low:.0f} mm high, expected {tunnels[n]:.0f}")
            places += len(floors) * want
            counts.append(want)
    length, reach = bays * (bay + 100) + 100, levels[-1] + load
    found = []
    for k in aisles:
        low = max((stands[k, i][1][1] for i in range(bays + 1) if (k, i) in stands), default=lines[k] + deep) + over
        high = min((stands[k + 1, i][0][1] for i in range(bays + 1) if (k + 1, i) in stands), default=lines[k + 1]) - over
        found.append(round(high - low))
        if abs(high - low - asked["aisle"]) > 2:
            said.append(f"the aisle behind row {k + 1} is {high - low:.0f} mm wide between the pallets, expected {asked['aisle']:.0f}")
        if not truck.startswith("turret") and high - low < deep_load + 600 - 0.5:
            said.append(f"the aisle behind row {k + 1} is {high - low:.0f} mm wide, a load {deep_load:.0f} mm deep needs {deep_load + 600:.0f}")
        free.append(("aisle", [0.0, low, 0.0], [length, high, reach]))
    free += [("tunnel", [(n - 1) * (bay + 100) + 100, -over, 0.0], [n * (bay + 100), lines[-1] + deep + over, high]) for n, high in tunnels.items()]
    free += [("above", [0.0, y - over, reach], [length, y + deep + over, reach + asked.get("clear_above", 500)]) for y in lines]
    if min((b[2] for _, b in stands.values()), default=0) < max((b[2] for _, b in between.values()), default=0):
        said.append("a frame ends below the top beams")
    return {"places": places, "per_bay": min(counts, default=0), "aisles_mm": found, "high_mm": round(max((b[2] for _, b in stands.values()), default=0)), "free": free, "parts": len(parts), "problems": said}
