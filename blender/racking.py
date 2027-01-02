"""Pallet racking from its sizes: single and double rows with aisles between them, frames, beams, spacers, tunnels to drive through, and how many pallets it holds.
Plain numbers in mm, no Blender: elements.py builds the parts, check_job refuses with the same code what can't work, and the verifier measures the result with
rackingcheck.py. x runs along the rows, y across them to the left, z up from the floor.

Room beside and above a pallet by truck and height as published for EN 15620 (https://www.mecalux.com/warehouse-manual/warehouse-design/forklift-aisle-width, where the 3.9 in
the table is read as 100); from the same page: 500 mm of frame above the top level, the top level 200 mm below the truck's lift, and an aisle at least 600 mm wider than the
load unless a turret truck works in it. How wide an aisle a truck really needs is in its maker's data. No strength is calculated anywhere."""
import math

UPRIGHT, SHEET = (100.0, 70.0), 2.0  # an upright: along the row, across it, and its sheet
BEAM, FOOT, BRACE = (50.0, 1.5), (120.0, 140.0, 5.0), 30.0  # a beam's width and sheet; foot plate; the frame's bracing
SPACERS = 2500.0  # between the ties of a double row, at most
CLASS = {"counterbalance": "400", "reach": "400", "turret_man_up": "300A", "turret_man_down": "300B"}
BESIDE = {"400": ((9000, 75), (13000, 100)), "300A": ((15000, 75),), "300B": ((9000, 75), (15000, 100))}  # up to this height of a level: this much
ABOVE = {"400": ((3000, 75), (6000, 100), (9000, 125), (13000, 150)), "300A": ((15000, 75),), "300B": ((3000, 75), (6000, 100), (9000, 125), (12000, 150), (15000, 175))}


def _room(table, truck, z):
    for high, room in table[CLASS[truck]]:
        if z <= high:
            return float(room)
    raise ValueError(f"a level {z:g} mm up is too high for this truck: the clearances are published up to {table[CLASS[truck]][-1][0]} mm")


def layout(rows, bays, bay, aisle, levels, pallet, per_bay=None, truck="reach", frame_depth=1100.0, back_gap=200.0, beam=120.0, above=500.0, floor=True, lift=None, tunnels=()):
    """{"length", "width", "rows" and "aisles" ([(from, to)] across; aisles between the pallets), "frames", "beams", "spacers", "per_bay", "places", "frame_height", "flue"}.
    bay: between the uprights; levels: the tops of the beams; pallet: along the row, across it, and how high with its load."""
    wide, deep, high = pallet
    if truck not in CLASS:
        raise ValueError(f"there is no truck {truck!r}: say {', '.join(CLASS)}")
    if not rows or any(r not in ("single", "double") for r in rows):
        raise ValueError(f"every row has to be 'single' or 'double', and there has to be one: {rows}")
    if bays < 1:
        raise ValueError("a row needs at least one bay")
    if not levels or any(b <= a for a, b in zip(levels, levels[1:])) or levels[0] <= beam:
        raise ValueError("levels_mm has the tops of the beams, going upwards, the first above the depth of a beam")
    out = (deep - frame_depth) / 2  # how far a pallet stands out of the frames on either side
    if out < 0:
        raise ValueError(f"a pallet {deep:g} mm deep doesn't reach over the beams of frames {frame_depth:g} mm deep")
    if out > 100:
        raise ValueError(f"a pallet {deep:g} mm deep stands {out:g} mm out of frames {frame_depth:g} mm deep on either side: take deeper frames")
    beside = max(_room(BESIDE, truck, z) for z in levels)
    fits = math.floor((bay - beside) / (wide + beside) + 1e-9)
    if fits < 1:
        raise ValueError(f"no pallet {wide:g} mm wide fits a bay of {bay:g} mm with {beside:g} mm beside it")
    if per_bay is not None and not 1 <= per_bay <= fits:
        raise ValueError(f"{per_bay} pallets side by side need {per_bay * wide + (per_bay + 1) * beside:g} mm with {beside:g} mm beside each; {bay:g} mm has room for {fits}")
    per_bay = per_bay or fits
    for i, (z, on) in enumerate(zip([0.0, *levels], levels), 1):
        need, free = _room(ABOVE, truck, z), on - beam - z - high
        if (i > 1 or floor) and free < need - 1e-6:
            raise ValueError(f"under level {i} a load {high:g} mm high has {free:g} mm above it and needs {need:g}: put the level at {z + high + need + beam:g} mm or higher")
    if lift is not None and levels[-1] > lift - 200:
        raise ValueError(f"the top level is {levels[-1]:g} mm up; a truck that lifts {lift:g} mm serves levels up to {lift - 200:g}, 200 mm lower")
    if len(rows) > 1 and not truck.startswith("turret") and aisle < deep + 600:
        raise ValueError(f"the aisle is {aisle:g} mm wide: it has to be {deep + 600:g} at least, the load and 600 mm")
    if aisle <= wide and len(rows) > 1:
        raise ValueError(f"no pallet gets through an aisle of {aisle:g} mm")
    if "double" in rows and back_gap - 2 * out < 50:
        raise ValueError(f"back to back the pallets would be {back_gap - 2 * out:g} mm apart: make back_gap_mm {2 * out + 50:g} or more, better {2 * out + 100:g}")
    free = {}
    for t in tunnels:
        if not (isinstance(t["bay"], int) and 1 <= t["bay"] <= bays):
            raise ValueError(f"there is no bay {t['bay']} for a tunnel: the rows have {bays}")
        if t["bay"] in free:
            raise ValueError(f"bay {t['bay']} has a tunnel twice")
        free[t["bay"]] = next((i for i, z in enumerate(levels, 1) if z - beam >= t["height"]), None)
        if free[t["bay"]] is None:
            raise ValueError(f"the tunnel in bay {t['bay']} is {t['height']:g} mm high and no level is above it: leave the bay out instead, with two pieces of racking")

    lines, aisles, y = [], [], 0.0
    for i, r in enumerate(rows):
        if i:
            aisles.append((y + out, y + out + aisle))
            y += aisle + 2 * out
        lines.append((y, y + frame_depth))
        if r == "double":
            lines.append((y + frame_depth + back_gap, y + 2 * frame_depth + back_gap))
        y = lines[-1][1]
    top, step = levels[-1] + above, bay + UPRIGHT[0]
    frames, beams, spacers = [], [], []
    for k, (a, _) in enumerate(lines, 1):
        frames += [{"row": k, "line": i + 1, "at": (i * step, a), "braces": _braces(frame_depth, top)} for i in range(bays + 1)]
        beams += [{"row": k, "bay": n, "level": i, "from": (n - 1) * step + UPRIGHT[0], "to": n * step, "y": a, "top": z}
                  for n in range(1, bays + 1) for i, z in enumerate(levels, 1) if i >= free.get(n, 1)]
    ties = max(2, math.ceil(levels[-1] / SPACERS))
    for k, (one, two) in enumerate(zip(lines, lines[1:]), 1):
        if abs(two[0] - one[1] - back_gap) < 1e-6 and _paired(rows, k):
            spacers += [{"row": k, "line": i + 1, "x": i * step, "from": one[1], "to": two[0], "z": [levels[-1] * (j + 1) / ties for j in range(ties)]} for i in range(bays + 1)]
    places = len(beams) * per_bay + (len(lines) * (bays - len(free)) * per_bay if floor else 0)
    return {"length": bays * step + UPRIGHT[0], "width": y, "rows": lines, "aisles": aisles, "frames": frames, "beams": beams, "spacers": spacers, "per_bay": per_bay, "places": places,
            "frame_height": top, "flue": back_gap - 2 * out, "beside": beside, "out": out}


def _paired(rows, k):
    """Is line k the first of a double row?"""
    at = 0
    for r in rows:
        at += 1
        if r == "double":
            if at == k:
                return True
            at += 1
    return False


def _braces(deep, top):
    """The bracing of a frame between its uprights: [((y, z), (y, z))], middle lines; a tie at the foot and at the top and a zigzag between."""
    a, b = UPRIGHT[1], deep - UPRIGHT[1]
    low, high = 200.0, top - 100.0
    n = max(1, round((high - low) / 1000))
    z = [low + 40 + (high - low - 80) * i / n for i in range(n + 1)]
    return [((a, low), (b, low)), ((a, high), (b, high)), *(((a, p), (b, q)) if i % 2 == 0 else ((b, p), (a, q)) for i, (p, q) in enumerate(zip(z, z[1:])))]
