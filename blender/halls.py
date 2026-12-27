"""The steel of a hall with portal frames, worked out from its sizes: every column, rafter, haunch, base plate, eaves beam and brace.

Plain numbers in mm, no Blender: elements.py builds the parts, and check_job uses the same code to refuse a hall that can't be built. The verifier
measures the result with hallcheck.py. x runs along the hall from its first frame, y across it from the first line of columns, z up from the floor.
Sizes that the job leaves out follow common proportions (https://steelconstruction.info/topics/design/portal-frames/): the haunch at the eaves is
a tenth of the span long and reaches 2 % of the span below the rafter's axis. No strength is calculated anywhere.
"""
import math

BEYOND = 50.0  # how far a base plate stands out from its column on every side
NODE = 200.0  # from the end of a wall or a roof slope to the first brace


def layout(span, bays, eaves, pitch, column, rafter, eaves_beam, brace, spans=1, haunch_length=None, haunch_depth=None, apex_haunch=None, plate=25.0, braced=None):
    """{"frames": where they stand along x, "lines": where the columns stand along y, "ridge": the height of the rafters' tops there, "parts"}.
    column, rafter, eaves_beam, brace: framing.section(). eaves: the height of the steel at the outer edge of the columns; span: between the middles of
    the columns. A part has a kind, its frame or bay and line (from 1), and: column "at", "base", "height"; rafter "start", "end" (its top's middle
    line on plan), "top", "end_top"; haunches "web", "flange" ((y, z) outlines) and their thickness; base_plate "at", "size"; eaves_beam as a
    rafter; braces "from", "to" (their axis)."""
    if column["shape"] != "i" or rafter["shape"] != "i":
        raise ValueError("the column and the rafter have to be I sections (HEA, HEB, IPE or shape i): haunches and braces join their webs")
    if brace["shape"] not in ("pipe", "circle"):
        raise ValueError("the brace has to be round: a pipe or a circle")
    if spans < 1 or spans != int(spans):
        raise ValueError(f"spans is how many stand side by side: 1 or more, not {spans:g}")
    if not 0 <= pitch <= 45:
        raise ValueError(f"the pitch is 0 to 45 degrees, not {pitch:g}")
    if not bays:
        raise ValueError("a hall needs at least one bay")
    half, wide = column["depth"] / 2, brace["width"]
    if span < 2 * column["depth"] + 1000:
        raise ValueError(f"the span of {span:g} mm leaves less than a metre between columns {column['depth']:g} mm deep")
    for i, bay in enumerate(bays, 1):
        if bay < column["width"] + 500:
            raise ValueError(f"bay {i} is only {bay:g} mm: the columns alone are {column['width']:g} mm wide")
    if plate < 0:
        raise ValueError("a base plate can't be thinner than 0")
    room = 2 * (half - column["flange"] - column.get("radius", 0))
    if eaves_beam["width"] > room:
        raise ValueError(f"the eaves beam is {eaves_beam['width']:g} mm wide and has {room:g} mm between the column's flanges")
    if wide > room or wide > rafter["depth"] - 2 * rafter["flange"] - 2 * rafter.get("radius", 0):
        raise ValueError(f"the brace is {wide:g} mm thick, too much to fit between the flanges of the column or the rafter")

    steep = math.tan(math.radians(pitch))
    deep = rafter["depth"] / math.cos(math.radians(pitch))  # measured upright
    head = eaves + 2 * half * steep  # the rafter's top where it leaves the column
    long = 0.1 * span if haunch_length is None else haunch_length
    down = max(0.02 * span - deep / 2, rafter["depth"] / 2) if haunch_depth is None else haunch_depth  # below the rafter, at the column
    flat = long / 2 if apex_haunch is None else apex_haunch
    if long < 0 or flat < 0 or long + flat > span / 2 - half:
        raise ValueError(f"the haunches ({long:g} mm at the eaves, {flat:g} mm each way at the ridge) don't fit on half a span of {span / 2 - half:g} mm")
    lowest = head - deep - (down if long else 0)
    if lowest < plate + 500:
        raise ValueError(f"eaves at {eaves:g} mm are too low: the rafter and its haunch would come down to {lowest:.0f} mm")

    frames, lines = [0.0], [span * i for i in range(int(spans) + 1)]
    for bay in bays:
        frames.append(frames[-1] + bay)
    parts = []
    for n, x in enumerate(frames, 1):
        for k, y in enumerate(lines, 1):
            parts.append({"kind": "column", "frame": n, "line": k, "at": [x, y], "base": plate, "height": eaves - plate})
            if plate:
                parts.append({"kind": "base_plate", "frame": n, "line": k, "at": [x, y], "size": [column["width"] + 2 * BEYOND, column["depth"] + 2 * BEYOND, plate]})
        for k in range(int(spans)):
            middle = lines[k] + span / 2
            for side, way in (("left", 1), ("right", -1)):
                foot = middle - way * (span / 2 - half)
                parts.append({"kind": "rafter", "frame": n, "slope": f"{k + 1} {side}", "start": [x, foot], "end": [x, middle], "top": head,
                              "end_top": head + (span / 2 - half) * steep})
                if long:
                    web, flange = _eaves_haunch(long, down, steep, rafter["flange"], head - deep)
                    put = lambda shape, foot=foot, way=way: [[foot + way * u, z] for u, z in shape]  # noqa: E731
                    parts.append({"kind": "eaves_haunch", "frame": n, "slope": f"{k + 1} {side}", "web": put(web), "flange": put(flange),
                                  "web_mm": rafter["web"], "flange_mm": rafter["width"]})
            if flat * steep > 2 * rafter["flange"]:
                top, thick = head + (span / 2 - half) * steep - deep, rafter["flange"]
                low, short = top - flat * steep, flat - thick / steep
                parts.append({"kind": "apex_haunch", "frame": n, "slope": str(k + 1), "web_mm": rafter["web"], "flange_mm": rafter["width"],
                              "web": [[middle - short, low + thick], [middle + short, low + thick], [middle, top]],
                              "flange": [[middle - flat, low], [middle + flat, low], [middle + short, low + thick], [middle - short, low + thick]]})
            elif apex_haunch:
                raise ValueError(f"the apex haunch would be only {flat * steep:.0f} mm deep at {pitch:g} degrees: make it longer, or 0 to leave it out")

    web = column["web"] / 2
    for n, (x, far) in enumerate(zip(frames, frames[1:]), 1):
        for k, y in enumerate(lines, 1):
            parts.append({"kind": "eaves_beam", "bay": n, "line": k, "start": [x + web, y], "end": [far - web, y], "top": eaves, "end_top": eaves})
    braced = sorted({1, len(bays)}) if braced is None else sorted(set(braced))
    for n in braced:
        if not 1 <= n <= len(bays) or n != int(n):
            raise ValueError(f"there is no bay {n:g} to brace: the hall has {len(bays)}")
        n = int(n)
        x, far = frames[n - 1], frames[n]
        for k, y in ((1, lines[0]), (len(lines), lines[-1])):
            for a, b in _zigzag(x + web, far - web, plate + NODE, eaves - eaves_beam["depth"] - NODE, wide, "wall"):
                parts.append({"kind": "wall_brace", "bay": n, "line": k, "from": [a[0], y, a[1]], "to": [b[0], y, b[1]]})
        slant = (span / 2 - half) * math.hypot(1, steep)
        for k in range(int(spans)):
            for side, way in (("left", 1), ("right", -1)):
                foot = lines[k] + span / 2 - way * (span / 2 - half)
                c, s = 1 / math.hypot(1, steep), steep / math.hypot(1, steep)
                in_roof = lambda p: [p[0], foot + way * (p[1] * c + rafter["depth"] / 2 * s), head + p[1] * s - rafter["depth"] / 2 * c]  # noqa: E731, B023
                for a, b in _zigzag(x + rafter["web"] / 2, far - rafter["web"] / 2, NODE, slant - NODE - rafter["depth"] * s, wide, "roof"):
                    parts.append({"kind": "roof_brace", "bay": n, "slope": f"{k + 1} {side}", "from": in_roof(a), "to": in_roof(b)})
    return {"frames": frames, "lines": lines, "ridge": head + (span / 2 - half) * steep, "under": lowest, "parts": parts, "eaves": eaves, "steep": steep, "column": column,
            "rafter": rafter, "haunch": (long, down), "apex": flat if any(p["kind"] == "apex_haunch" for p in parts) else 0.0, "braced": [int(n) for n in braced]}


def _eaves_haunch(long, down, steep, thick, under):
    """(web, flange) outlines of a haunch under a rafter that rises by `steep` from height `under` at the column: (from the column, height)."""
    slope = steep + down / long  # of its own underside
    thick *= math.hypot(1, slope)  # measured upright
    if down < 2 * thick:
        raise ValueError(f"a haunch {down:g} mm deep is thinner than its own flange needs ({2 * thick:.0f} mm)")
    end = long * (1 - thick / down)  # where the flange's upper side meets the rafter
    return ([[0, under - down + thick], [end, under + end * steep], [0, under]],
            [[0, under - down], [long, under + long * steep], [end, under + end * steep], [0, under - down + thick]])


def _zigzag(x0, x1, low, high, thick, where):
    """Braces from web to web, one after another from low to high, at about 45 degrees: [((x, v), (x, v))] of their axes. Each end just
    touches its web, and two that meet at one keep clear of each other."""
    apart = thick / 2 + 25
    count = max(1, round((high - low) / (x1 - x0)))
    step = (high - low) / count
    if step - 2 * apart < 300:
        raise ValueError(f"there is no room for a brace in the {where}: {max(high - low, 0):.0f} mm")
    out = []
    for i in range(count):
        a, b = low + i * step + apart, low + (i + 1) * step - apart
        out_by = 0.0
        for _ in range(30):  # how far the end's edge stands out depends on the slope, and the slope on that
            run = x1 - x0 - 2 * out_by
            if run < 300:
                raise ValueError(f"there is no room for a brace in the {where}")
            out_by = thick / 2 * (b - a) / math.hypot(run, b - a)
        ends = (x0 + out_by, a), (x1 - out_by, b)
        out.append(ends if i % 2 == 0 else ((ends[1][0], a), (ends[0][0], b)))
    return out
