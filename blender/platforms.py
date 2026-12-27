"""A steel platform or walkway from its sizes: columns flush with the deck's edge, beams between them, joists the deck can span, a deck, a railing with knee
rail and toe plate, and ladders with their openings and cages. Plain numbers in mm, no Blender: elements.py builds the parts, check_job refuses with the same
code what can't be built, and the verifier measures the result with platformcheck.py. x runs along the platform, y across it to the left, z up from its foot.

Published sizes: rungs 250 to 360 mm apart and 180 mm or more in front of anything, 410 mm wide; stiles 1.07 m above the landing, 610 to 760 mm apart there, the
landing's edge 180 to 300 mm away (https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.23); a railing 1070 mm high give or take 80, no opening
in it over 480 mm, a toe plate of 90 mm or more (https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.29). No strength is calculated anywhere."""
import math

POST, TOE, TOE_HIGH, GAP = 40.0, 6.0, 100.0, 480.0  # square posts and rails; the toe plate at the deck's edge; the widest opening in a railing
POSTS = 1500.0  # posts are no further apart
STUMP = 150.0  # a shorter piece of railing makes no sense
SIDES = ("left", "right", "start", "end")  # looking along the platform
CLEAR, OPENING, OFF, STILE, RUNG = 450.0, 700.0, 200.0, (60.0, 12.0), 20.0  # a ladder: between its stiles, the same above the deck, its rungs to the deck's edge
BEYOND = 1100.0  # its stiles above the deck
CAGE_FROM, FIRST_HOOP, HOOPS = 3000.0, 2300.0, 1500.0  # a ladder that climbs more than the first has a cage


def _runs(size, gaps, side):
    """What is left of a side between its openings."""
    out, at = [], 0.0
    for a, b in [*gaps, (size, size)]:
        if 0 < a - at < STUMP:
            raise ValueError(f"only {a - at:g} mm of railing would be left on the {side} side: move the opening to the corner, or {STUMP:g} mm away from it")
        if a > at:
            out.append((at, a))
        at = b
    return out


def _openings(length, width, ladders, openings):
    """The gaps in every side's railing: {side: [(from, to)]}."""
    out = {s: [] for s in SIDES}
    for what, o, wide in [*(("ladder", x, OPENING) for x in ladders), *(("opening", x, x["width"]) for x in openings)]:
        if o["side"] not in SIDES:
            raise ValueError(f"there is no side {o['side']!r}: say left, right, start or end, looking along the platform")
        size = length if o["side"] in ("left", "right") else width
        a, b = o["at"] - wide / 2, o["at"] + wide / 2
        if a < 0 or b > size:
            raise ValueError(f"the {what} at {o['at']:g} mm of the {o['side']} side runs past the end of it: it takes {a:g} to {b:g} mm of {size:g}")
        out[o["side"]].append((a, b))
    for side, gaps in out.items():
        gaps.sort()
        for (_, b), (c, _) in zip(gaps, gaps[1:]):
            if c < b:
                raise ValueError(f"two openings on the {side} side overlap")
    return out


def _railing(side, a, b, size, height, corners):
    """One straight piece of railing: posts and bars along its side. corners: does the railing go on round the corner at either end?"""
    line, along = TOE + POST / 2, side in ("left", "right")
    first = a + (line if a == 0 else POST / 2)
    last = b - (line if b == size else POST / 2)
    n = max(1, math.ceil((last - first) / POSTS))
    posts = [first + (last - first) * i / n for i in range(n + 1)]
    low, high = a, b  # where its rails begin and end
    if not along:  # the posts in the corners belong to the long sides
        if corners[0] and a == 0:
            low, posts = TOE + POST, posts[1:]
        if corners[1] and b == size:
            high, posts = size - TOE - POST, posts[:-1]
    low, high = (max(low, TOE) if a == 0 else low), (min(high, size - TOE) if b == size else high)
    knees = 1
    while (height - POST - TOE_HIGH - knees * POST) / (knees + 1) > GAP:
        knees += 1
    gap = (height - POST - TOE_HIGH - knees * POST) / (knees + 1)
    bars = [{"what": "toe plate", "from": a if along else (TOE if a == 0 else a), "to": b if along else (size - TOE if b == size else b), "low": 0.0, "high": TOE_HIGH, "inset": TOE / 2, "thick": TOE},
            {"what": "top rail", "from": low, "to": high, "low": height - POST, "high": height, "inset": line, "thick": POST}]
    edges = [low, *(e for p in posts for e in (p - POST / 2, p + POST / 2)), high]
    for i in range(1, knees + 1):
        z = TOE_HIGH + i * gap + (i - 1) * POST
        bars += [{"what": "knee rail", "from": c, "to": d, "low": z, "high": z + POST, "inset": line, "thick": POST} for c, d in zip(edges[::2], edges[1::2]) if d - c > 1]
    return {"side": side, "from": a, "to": b, "height": height, "inset": line, "bars": bars, "posts": [{"at": p, "low": 0.0, "high": height - POST, "wide": POST} for p in posts]}


def _ladder(top, said):
    steps = math.ceil(top / 300 - 1e-9)
    if top / steps < 250:
        raise ValueError(f"a deck {top:g} mm up is too low for a ladder with even rungs: use a stair or a ramp")
    cage, hoops = said.get("cage", top > CAGE_FROM), []
    if cage:
        if top < FIRST_HOOP + 500:
            raise ValueError(f"a cage starts {FIRST_HOOP:g} mm up: a deck {top:g} mm up is too low for one")
        n = math.ceil((top + BEYOND - 50 - FIRST_HOOP) / HOOPS)
        hoops = [FIRST_HOOP + (top + BEYOND - 50 - FIRST_HOOP) * i / n for i in range(n + 1)]
    return {"side": said["side"], "at": said["at"], "top": top + BEYOND, "rungs": [top * i / steps for i in range(1, steps + 1)], "clear": CLEAR, "clear_above": OPENING,
            "opening": OPENING, "off": OFF, "hoops": hoops}


def layout(length, width, top, column, beam, joist, deck=30.0, bay=4000.0, span=6000.0, joists=1000.0, plate=20.0, railing=1100.0, ladders=(), openings=()):
    """{"under" (what is free below its beams), "parts", "railings", "ladders"}. top: the deck's surface above the platform's foot; column ... joist: framing.section();
    bay and span: the most between columns along it and between its rows of columns; joists: between joists. Parts have a kind and: column "at", "base", "height"; base_plate "at", "size"; beam (across), edge (along)
    and joist "start", "end" (the middle of its top, on plan) and "top"; deck "base", "size"."""
    if any(s["shape"] != "i" for s in (column, beam, joist)):
        raise ValueError("the column, the beam and the joist each have to be an I section (HEA, HEB, IPE or shape i)")
    if width < 600:
        raise ValueError(f"{width:g} mm is too narrow to walk on: a walkway is 600 mm wide or more, better 800")
    if length < width:
        raise ValueError("the length is the longer of the two sizes: turn the platform with direction_deg")
    if joist["depth"] > beam["depth"]:
        raise ValueError(f"the joist ({joist['depth']:g} mm) is deeper than the beam ({beam['depth']:g} mm) that carries it")
    for what, size, least in (("deck", deck, 3), ("bay", bay, 1000), ("span", span, 1000), ("joists", joists, 200)):
        if size < least:
            raise ValueError(f"{what}_mm has to be {least} or more, not {size:g}")
    room = 2 * (column["depth"] / 2 - column["flange"] - column.get("radius", 0))
    if beam["width"] > room:
        raise ValueError(f"the beam is {beam['width']:g} mm wide and has {room:g} mm between the column's flanges")
    if not 990 <= railing <= 1500:
        raise ValueError(f"a railing {railing:g} mm high: it has to be 990 to 1500 mm")
    steel, half = top - deck, column["depth"] / 2
    under = steel - beam["depth"]
    if under < plate + 100:
        raise ValueError(f"a deck {top:g} mm up is too low for this steel: {under:g} mm would be left under its beams")
    if width < 2 * column["depth"] + 100:
        raise ValueError(f"the platform is too narrow for its columns: {width:g} mm with two of {column['depth']:g} mm")
    near, far = column["width"] / 2, length - column["width"] / 2
    n = math.ceil((far - near) / bay - 1e-9)
    rows = math.ceil((width - 2 * half) / span - 1e-9)
    frames, lines = [near + (far - near) * i / n for i in range(n + 1)], [half + (width - 2 * half) * i / rows for i in range(rows + 1)]
    parts = [{"kind": "deck", "base": steel, "size": [length, width, deck]}]
    for i, x in enumerate(frames, 1):
        for k, y in enumerate(lines, 1):
            parts.append({"kind": "column", "frame": i, "line": k, "at": [x, y], "base": plate, "height": steel - plate})
            if plate:
                parts.append({"kind": "base_plate", "frame": i, "line": k, "at": [x, y], "size": [column["width"] + 100, column["depth"] + 100, plate]})
        parts += [{"kind": "beam", "frame": i, "field": k, "start": [x, y + half], "end": [x, on - half], "top": steel} for k, (y, on) in enumerate(zip(lines, lines[1:]), 1)]
    web, tip = column["web"] / 2, beam["width"] / 2
    for i, (x, on) in enumerate(zip(frames, frames[1:]), 1):
        parts += [{"kind": "edge", "bay": i, "line": k, "start": [x + web, y], "end": [on - web, y], "top": steel} for k, y in enumerate(lines, 1)]
        m = math.ceil((on - x) / joists - 1e-9)
        if (on - x) / m < joist["width"] + 100:
            raise ValueError(f"joists {joists:g} mm apart leave no room between them")
        parts += [{"kind": "joist", "bay": i, "field": k, "number": j, "start": [x + (on - x) * j / m, y + tip], "end": [x + (on - x) * j / m, next_ - tip], "top": steel}
                  for k, (y, next_) in enumerate(zip(lines, lines[1:]), 1) for j in range(1, m)]
    gaps = _openings(length, width, ladders, openings)
    runs = {s: _runs(length if s in ("left", "right") else width, g, s) for s, g in gaps.items()}
    # at the start and the end, y = 0 is the corner with the right side and y = width the one with the left
    meets = {s: tuple(any((a == 0) if s == "start" else (b == length) for a, b in runs[k]) for k in ("right", "left")) for s in ("start", "end")}
    railings = [_railing(s, a, b, length if s in ("left", "right") else width, railing, meets.get(s, (True, True))) for s in SIDES for a, b in runs[s]]
    return {"under": under, "frames": frames, "lines": lines, "parts": parts, "railings": railings, "ladders": [_ladder(top, x) for x in ladders], "gaps": gaps}


def hoop(off, wide, steps=16, gap=240.0):
    """A hoop of a ladder's cage on plan: its line from one stile round the climber to the other, and the points on it where the straps run up it.
    x across the ladder, y out from the deck; off: from the deck to the rungs."""
    r = wide / 2
    line = [(-r, off), *((-r * math.cos(math.pi * i / steps), off + r + r * math.sin(math.pi * i / steps)) for i in range(steps + 1)), (r, off)]
    long = [math.dist(a, b) for a, b in zip(line, line[1:])]
    n = 2 * math.ceil(sum(long) / gap / 2)  # an even number: none stands behind the climber's back
    straps, at = [], 0
    for i in range(n):
        want = sum(long) * (i + 0.5) / n
        while want > sum(long[:at + 1]):
            at += 1
        t, (a, b) = (want - sum(long[:at])) / long[at], (line[at], line[at + 1])
        straps.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return line, straps


def turned(side, length, width):
    """(along the side, out from the deck's edge) -> x, y of the platform."""
    return {"right": lambda a, out: (a, -out), "left": lambda a, out: (a, width + out), "start": lambda a, out: (-out, a), "end": lambda a, out: (length + out, a)}[side]


def ladder_solids(lad, top, deck):
    """The ladder's parts as upright prisms: (outline [(along the side from its middle, out from the deck)], from, to)."""
    box = lambda a, b, c, d: [(a, c), (b, c), (b, d), (a, d)]  # noqa: E731
    off, (deep, thick), out = lad["off"], STILE, []
    inner, outer = lad["clear"] / 2, lad["clear_above"] / 2
    for z in lad["rungs"]:
        out.append((box(-inner, inner, off - RUNG / 2, off + RUNG / 2), z - RUNG / 2, z + RUNG / 2))
    for s in (-1, 1):
        lines = sorted((s * inner, s * (inner + thick))), sorted((s * outer, s * (outer + thick)))
        out.append((box(*lines[0], off - deep / 2, off + deep / 2), 0.0, top - deep))
        out.append((box(*sorted((s * inner, s * (outer + thick))), off - deep / 2, off + deep / 2), top - deep, top))  # the stile steps out to let the climber through
        out.append((box(*lines[1], off - deep / 2, off + deep / 2), top, lad["top"]))
        out.append((box(*lines[1], 0.0, off - deep / 2), top - deck, top))  # held to the deck's edge
    if lad["hoops"]:
        line, straps = hoop(off, lad["clear_above"])
        flat, high = 8.0, 50.0
        grown = [(x * (1 + flat / outer) if y <= off else x / outer * (outer + flat), y if y <= off else off + outer + (y - off - outer) * (outer + flat) / outer) for x, y in line]
        for z in lad["hoops"]:
            out.append((line + grown[::-1], z - high / 2, z + high / 2))
            if z < top - deep:  # below the deck the stiles stand closer together than the cage is wide
                out += [(box(*sorted((s * (inner + thick), s * (outer + flat))), off - flat / 2, off + flat / 2), z - high / 2, z + high / 2) for s in (-1, 1)]
        for x, y in straps:
            away = math.hypot(x, max(y - off - outer, 0)) or 1.0
            ux, uy = (x / away, max(y - off - outer, 0) / away)
            wide = [(x - uy * 20, y + ux * 20), (x + uy * 20, y - ux * 20)]
            out.append(([*wide, *((a - ux * flat, b - uy * flat) for a, b in wide[::-1])], lad["hoops"][0], lad["hoops"][-1]))
    return out
