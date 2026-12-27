"""What stands under a steel hall, worked out from its sizes: a pad under every column and gable post, and ground beams between them under the walls.
Plain numbers in mm, no IFC; elements.py builds what this says. Sizes only: nothing is calculated for the ground or for strength.

In the hall's own axes, like halls.py: x along it from the first frame, y across it from the first line of columns, z up from the hall's base."""

BUILT = set()  # GlobalIds of the footings this job made: the foundation plan shows them


def layout(hall, pad, top=0.0, pedestal=None, skin=None, post_pad=None, beam=None):
    """hall: halls.layout(); skin: cladding.layout() or None; pad, post_pad: {"size": [along the hall, across it], "depth"}; top: where the columns stand on it;
    pedestal: {"size", "height"}, between the pad and `top`; beam: {"width", "depth", "top"}.
    [{"kind": "pad", "of", "at", "size", "depth", "top", "pedestal"} or {"kind": "beam", "wall", "from", "to", "width", "depth", "top"}], from and to in its middle."""
    column = hall["column"]
    if top > 0:
        raise ValueError(f"the top of the pads is at {top:g} mm, above the hall's base: the columns would stand in them")
    plate = next((p["size"][:2] for p in hall["parts"] if p["kind"] == "base_plate"), [column["width"], column["depth"]])
    feet = [(f"column {p['frame']}.{p['line']}", p["at"], pad, plate) for p in hall["parts"] if p["kind"] == "column"]
    for p in skin["parts"] if skin else ():
        if p["kind"] == "post":
            feet.append((f"post at {p['at'][1]:.0f} mm in the {'first' if p['wall'] == 'start' else 'last'} frame", p["at"], post_pad or pad, [0, 0]))
    out = []
    for of, at, size, stands in feet:
        _fits(of, size, stands, pedestal)
        out.append({"kind": "pad", "of": of, "at": [float(v) for v in at], "size": list(size["size"]), "depth": size["depth"], "top": top, "pedestal": pedestal})
    for i, p in enumerate(out):
        for q in out[i + 1:]:
            if all(abs(a - b) < (s + t) / 2 for a, b, s, t in zip(p["at"], q["at"], p["size"], q["size"])):
                raise ValueError(f"the pads under {p['of']} and {q['of']} run into each other: make them smaller")
    return out + (_beams(hall, out, beam, skin, column) if beam else [])


def _fits(of, pad, stands, pedestal):
    for what, s, high in (("pad", pad["size"], pad["depth"]), *([("pedestal", pedestal["size"], pedestal["height"])] if pedestal else [])):
        if min(*s, high) <= 0:
            raise ValueError(f"the sizes of the {what} under {of} have to be more than 0")
        if s[0] < stands[0] or s[1] < stands[1]:
            raise ValueError(f"the {what} of {s[0]:g} x {s[1]:g} mm under {of} is narrower than the base plate on it, {stands[0]:g} x {stands[1]:g} mm")
    if pedestal and (pedestal["size"][0] > pad["size"][0] or pedestal["size"][1] > pad["size"][1]):
        raise ValueError(f"the pedestal under {of} is wider than its pad")


def _beams(hall, pads, beam, skin, column):
    if min(beam["width"], beam["depth"]) <= 0:
        raise ValueError("the width and depth of the ground beam have to be more than 0")
    if skin:  # their outer face under the panels'
        x, y = next(w["origin"] for w in skin["walls"] if w["wall"] == "first_line")  # its outer corner
        away = (-y, -x)  # from the first line of columns, and from the first frame
    else:
        away = (column["depth"] / 2, column["width"] / 2)
    lines, frames, half, out = hall["lines"], hall["frames"], beam["width"] / 2, []
    for wall, axis, level, line in (("first_line", 0, half - away[0], lines[0]), ("last_line", 0, lines[-1] + away[0] - half, lines[-1]),
                                    ("start", 1, half - away[1], frames[0]), ("end", 1, frames[-1] + away[1] - half, frames[-1])):
        row = sorted((p for p in pads if abs(p["at"][1 - axis] - line) < column["depth"]), key=lambda p: p["at"][axis])
        for a, b in zip(row, row[1:]):
            u0, u1 = a["at"][axis] + _reach(a, axis, level, beam), b["at"][axis] - _reach(b, axis, level, beam)
            if u1 > u0:
                put = lambda u: [u, level] if axis == 0 else [level, u]  # noqa: E731, B023
                out.append({"kind": "beam", "wall": wall, "from": put(u0), "to": put(u1), "width": beam["width"], "depth": beam["depth"], "top": beam["top"]})
    return out


def _reach(pad, axis, level, beam):
    """How far from the middle of a pad a ground beam ends: at the side of its pedestal, or of the pad when the beam reaches down beside that."""
    neck = pad["pedestal"]
    block = pad["top"] - (neck["height"] if neck else 0)
    low = beam["top"] - beam["depth"]
    if beam["top"] <= block - pad["depth"]:
        raise ValueError(f"the ground beam, with its top at {beam['top']:g} mm, would pass under the pad of {pad['of']}")
    if low >= pad["top"]:
        raise ValueError(f"the ground beam, from {low:g} mm up, would pass over the pad of {pad['of']}")
    size, what = (neck["size"], "pedestal") if low >= block else (pad["size"], "pad")
    if abs(level - pad["at"][1 - axis]) + beam["width"] / 2 > size[1 - axis] / 2 + 0.01:
        raise ValueError(f"the ground beam would pass beside the {what} of {pad['of']}, which reaches {size[1 - axis] / 2:g} mm out: make that wider")
    return size[axis] / 2
