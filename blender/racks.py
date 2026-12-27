"""A pipe rack from its sizes: frames of two columns with a beam at every level, stringers along it, beams between the frames for the smaller pipes, base
plates and braces; and where the lines lie on a level. Plain numbers in mm, no Blender: elements.py builds the parts, check_job refuses with the same code
what can't be built, and the verifier measures the result with rackcheck.py. x runs along the rack from its first frame, y across it from its first line of
columns, z up from its foot.

Usual sizes: frames 6 m apart, 6, 8 or 10 m wide, up to four levels; between two lines half of one's flange, half the other pipe and 25 mm
(https://www.whatispiping.com/rack-piping). No strength is calculated anywhere."""
import math

from halls import BEYOND, NODE, _zigzag

LEAST = 25  # mm between a line's flange and the next line's pipe


def layout(width, bays, levels, column, beam, stringer, brace, between=1, plate=25.0, braced=None):
    """{"frames", "levels", "under" (what is free below its lowest beam), "parts"}. width: between the middles of the columns; levels: the tops of the beams.
    column ... brace: framing.section(). Parts have a kind and: column "at", "base", "height"; base_plate "at", "size"; beam, stringer and between "start", "end"
    (the middle of its top, on plan) and "top"; brace "from", "to" (its axis)."""
    if any(s["shape"] != "i" for s in (column, beam, stringer)):
        raise ValueError("the column, the beam and the stringer each have to be an I section (HEA, HEB, IPE or shape i)")
    if brace["shape"] not in ("pipe", "circle"):
        raise ValueError("the brace has to be round: a pipe or a circle")
    if not levels:
        raise ValueError("a rack needs at least one level")
    if not bays:
        raise ValueError("a rack needs at least one bay")
    if sorted(levels) != list(levels):
        raise ValueError("give the levels from the lowest up")
    if between < 0 or between != int(between):
        raise ValueError(f"between is how many beams go between two frames: 0 or more, not {between:g}")
    deep, room = max(beam["depth"], stringer["depth"]), 2 * (column["depth"] / 2 - column["flange"] - column.get("radius", 0))
    if width < column["depth"] + stringer["width"] + 500:
        raise ValueError(f"the rack is too narrow: {width:g} mm wide between the middles of columns that are {column['depth']:g} mm deep")
    if stringer["width"] > room:
        raise ValueError(f"the stringer is {stringer['width']:g} mm wide and has {room:g} mm between the column's flanges")
    for i, bay in enumerate(bays, 1):
        if bay < column["width"] + (int(between) + 1) * (beam["width"] + 100):
            raise ValueError(f"bay {i} is only {bay:g} mm: too short for its columns and {int(between)} beam(s) between them")
    if levels[0] - deep < plate + 500:
        raise ValueError(f"the lowest level, {levels[0]:g} mm, is too low: {levels[0] - deep - plate:g} mm would be left under its beams")
    for low, high in zip(levels, levels[1:]):
        if high - deep - low < 200:
            raise ValueError(f"the levels {low:g} and {high:g} are too close: {high - deep - low:g} mm is left for pipes; put them at least {deep + 200:g} mm apart")
    frames = [0.0]
    for bay in bays:
        frames.append(frames[-1] + bay)
    lines, half, web, tip = (0.0, float(width)), column["depth"] / 2, column["web"] / 2, stringer["width"] / 2
    parts = []
    for n, x in enumerate(frames, 1):
        for k, y in enumerate(lines, 1):
            parts.append({"kind": "column", "frame": n, "line": k, "at": [x, y], "base": plate, "height": levels[-1] - plate})
            if plate:
                parts.append({"kind": "base_plate", "frame": n, "line": k, "at": [x, y], "size": [column["width"] + 2 * BEYOND, column["depth"] + 2 * BEYOND, plate]})
        parts += [{"kind": "beam", "frame": n, "level": i, "start": [x, half], "end": [x, width - half], "top": z} for i, z in enumerate(levels, 1)]
    for n, (x, far) in enumerate(zip(frames, frames[1:]), 1):
        for i, z in enumerate(levels, 1):
            parts += [{"kind": "stringer", "bay": n, "level": i, "line": k, "start": [x + web, y], "end": [far - web, y], "top": z} for k, y in enumerate(lines, 1)]
            for j in range(1, int(between) + 1):
                at = x + (far - x) * j / (int(between) + 1)
                parts.append({"kind": "between", "bay": n, "level": i, "number": j, "start": [at, tip], "end": [at, width - tip], "top": z})
    braced = [(len(bays) + 1) // 2] if braced is None else sorted(set(braced))
    for n in braced:
        if n != int(n) or not 1 <= n <= len(bays):
            raise ValueError(f"there is no bay {n:g} to brace: the rack has {len(bays)}")
        x, far = frames[int(n) - 1], frames[int(n)]
        for low, high in zip([plate, *levels], levels):
            for k, y in enumerate(lines, 1):
                gap = min(NODE, (high - stringer["depth"] - low) / 6)
                for a, b in _zigzag(x + web, far - web, low + gap, high - stringer["depth"] - gap, brace["width"], "rack"):
                    parts.append({"kind": "brace", "bay": int(n), "line": k, "from": [a[0], y, a[1]], "to": [b[0], y, b[1]]})
    return {"frames": frames, "levels": list(levels), "width": float(width), "under": levels[0] - deep, "parts": parts, "column": column}


def lanes(lines, room, first=None, spacing=None):
    """How far from the inner face of the first column the middle of each line lies. lines: [(outside diameter, its flange's)]; room: between the columns' inner faces."""
    up = lambda v: math.ceil(v / 10) * 10  # noqa: E731
    at = [up(lines[0][1] / 2 + LEAST) if first is None else first]
    for (od, ring), (next_od, next_ring) in zip(lines, lines[1:]):
        least = max(ring / 2 + next_od / 2, od / 2 + next_ring / 2) + LEAST
        if spacing is not None and spacing < least:
            raise ValueError(f"lines {spacing:g} mm apart are too close: with their flanges they need at least {math.ceil(least)} mm from middle to middle")
        at.append(at[-1] + (up(least) if spacing is None else spacing))
    if at[0] < lines[0][1] / 2 or at[-1] + lines[-1][1] / 2 > room:
        raise ValueError(f"there isn't room for {len(lines)} lines: they take {at[-1] + lines[-1][1] / 2:.0f} mm and there are {room:.0f} mm between the columns")
    return at
