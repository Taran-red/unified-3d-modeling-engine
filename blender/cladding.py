"""The skin of a steel hall, worked out from the hall's own layout: purlins, side rails, gable posts, the frames of its doors and windows, and the
panels of its roof and walls.

Plain numbers in mm, no Blender: elements.py builds the parts, and check_job uses the same code to refuse what can't be built. The verifier measures
the result with claddingcheck.py. The axes are the hall's (halls.py): x along it from its first frame, y across it from its first line of columns.
Purlins lie on the rafters, square to the slope; rails stand on the outside of the columns; the panels lie on those. No strength is calculated.
"""
import math

WALLS = ("first_line", "last_line", "start", "end")  # along the two outer lines of columns, and the gables at the first and the last frame
CLEAR = 50.0  # from the end of a slope or the edge of a wall to the nearest purlin or rail
SHORTEST = 100.0  # a piece of rail shorter than this is left out
STEP = 300.0  # an opening that starts lower than this is one to go through, so nothing may stand in it


def layout(hall, purlin, rail, post, roof, wall, purlin_spacing=1500.0, rail_spacing=1800.0, post_spacing=6000.0, base=0.0, overhang=0.0, openings=()):
    """hall: halls.layout(); purlin, rail, post: framing.section(); roof, wall: how thick the panels are; base: where the wall panels start.
    openings: [{"wall", "name", "offset", "width", "height", "sill"}], offset from the first frame (first_line, last_line) or the first line of columns.

    {"parts", "roof", "walls", "openings"}. A part has a kind and: purlin, rail, jamb, head, sill: "from", "to" (the middle of its outer face) and "up"
    (square to that face); post: "at", "height". roof: per slope its "outline" on plan, the "z" of its underside and its "vertical" thickness. walls: "origin"
    and "turn" (degrees) of the panel's lower edge, its "outline" (along, height), "thick" to the left of that. openings as given, with "along" in the panel."""
    for what, s in (("purlin", purlin), ("rail", rail)):
        if s["shape"] not in ("box", "i", "rectangle"):
            raise ValueError(f"a {what} has to be a box, an I section or a rectangle: the panels lie flat on it")
    if post["shape"] != "i":
        raise ValueError("the gable posts have to be an I section (HEA, HEB, IPE or shape i)")
    for what, t in (("roof", roof), ("wall", wall)):
        if not 0 < t <= 500:
            raise ValueError(f"the {what} panels are {t:g} mm thick: it has to be more than 0, and 500 at most")
    for what, s in (("purlin_spacing_mm", purlin_spacing), ("rail_spacing_mm", rail_spacing), ("post_spacing_mm", post_spacing)):
        if s < 300:
            raise ValueError(f"{what} has to be 300 or more, not {s:g}")
    if overhang < 0:
        raise ValueError("the overhang can't be less than 0")
    h = _Hall(hall, purlin, rail, post, wall, post_spacing)
    if not 0 <= base <= h.wall_top - 1000:
        raise ValueError(f"the wall panels can't start at base_mm {base:g}: 0 to {h.wall_top - 1000:.0f} leaves them a metre")
    steps = _rows(base + rail["width"] / 2 + CLEAR, h.wall_top - rail["width"] / 2 - CLEAR, rail_spacing)
    openings = [_opening(h, o, base) for o in openings]
    parts = [*_purlins(h, purlin_spacing), *h.posts]
    for w in WALLS:
        parts += _framework(h, w, steps, [o for o in openings if o["wall"] == w])
    return {"parts": parts, "roof": _roof(h, roof, wall + overhang), "walls": _walls(h, wall, base), "openings": openings}


def _rows(low, high, most):
    count = max(1, math.ceil((high - low) / most - 1e-9))
    return [low + (high - low) * i / count for i in range(count + 1)]


class _Hall:
    """What the skin has to know of the steel under it."""

    def __init__(self, hall, purlin, rail, post, wall, post_spacing):
        self.frames, self.lines, self.rail, self.purlin, self.post = hall["frames"], hall["lines"], rail, purlin, post
        self.thick = wall
        self.eaves, self.t, self.braced = hall["eaves"], hall["steep"], hall["braced"]
        self.cos = 1 / math.hypot(1, self.t)
        self.half, self.side = hall["column"]["depth"] / 2, hall["column"]["width"] / 2  # of a column, across and along the hall
        self.x0, self.x1 = -self.side - rail["depth"], self.frames[-1] + self.side + rail["depth"]  # the panels' inner faces
        self.y0, self.y1 = -self.half - rail["depth"], self.lines[-1] + self.half + rail["depth"]
        self.on_top = purlin["depth"] / self.cos  # of the steel, upright
        self.wall_top = self.steel(self.y0 - wall) + self.on_top
        self.raft, (self.long, self.down), self.flat = hall["rafter"]["depth"] / self.cos, hall["haunch"], hall["apex"]
        self.posts = self._posts(post_spacing)

    def steel(self, y):
        """The height of the plane through the rafters' tops."""
        k = next((k for k in range(1, len(self.lines) - 1) if y < self.lines[k]), len(self.lines) - 1)
        return self.eaves + self.t * (min(y - self.lines[k - 1], self.lines[k] - y) + self.half)

    def under(self, y):
        """The lowest steel of a frame above a place between its columns: the rafter's underside, or its haunch."""
        k = next(k for k in range(1, len(self.lines)) if y <= self.lines[k])
        out, middle = min(y - self.lines[k - 1], self.lines[k] - y) - self.half, (self.lines[k] - self.lines[k - 1]) / 2 - self.half
        z = self.steel(y) - self.raft
        if self.long and out < self.long:
            z -= self.down * (1 - out / self.long)
        if self.flat and out > middle - self.flat:
            z = self.steel(self.lines[k - 1] + self.half + middle - self.flat) - self.raft
        return z

    def _posts(self, most):
        out, half = [], self.post["width"] / 2
        for w, x in (("start", -self.side + self.post["depth"] / 2), ("end", self.frames[-1] + self.side - self.post["depth"] / 2)):
            for a, b in zip(self.lines, self.lines[1:]):
                count = math.ceil((b - a) / most - 1e-9)
                for i in range(1, count):
                    y = a + (b - a) * i / count
                    if min(y - a, b - y) < self.half + half + 100:
                        raise ValueError(f"post_spacing_mm {most:g} puts a gable post against the column")
                    out.append({"kind": "post", "wall": w, "at": [x, y], "height": min(self.under(y - half), self.under(y), self.under(y + half))})
        return out

    def ends(self, w):
        """From where to where the rails of a wall run, along it."""
        return (-self.side, self.frames[-1] + self.side) if w in WALLS[:2] else (-self.half, self.lines[-1] + self.half)

    def supports(self, w):
        """What holds the rails of a wall: [(where, half its width, what it is)]."""
        if w in WALLS[:2]:
            return [(x, self.side, f"the column of frame {n}") for n, x in enumerate(self.frames, 1)]
        return sorted([(y, self.half, f"the column on line {n}") for n, y in enumerate(self.lines, 1)]
                      + [(p["at"][1], self.post["width"] / 2, f"the gable post at {p['at'][1]:.0f} mm") for p in self.posts if p["wall"] == w])

    def spot(self, w, along, z):
        """A place on the outside of a wall's rails."""
        return {"first_line": [along, self.y0, z], "last_line": [along, self.y1, z], "start": [self.x0, along, z], "end": [self.x1, along, z]}[w]

    def limit(self, w, along):
        """How high steel can reach in a wall: to the panel's top along the hall, to under the purlins in a gable."""
        return self.wall_top - CLEAR if w in WALLS[:2] else self.steel(along)


OUT = {"first_line": [0, -1, 0], "last_line": [0, 1, 0], "start": [-1, 0, 0], "end": [1, 0, 0]}


def _purlins(h, most):
    lean = h.purlin["width"] / 2 + h.purlin["depth"] * h.t + CLEAR  # two that meet in a valley lean towards each other
    xs, out = [h.x0, *h.frames[1:-1], h.x1], []
    for k, (a, b) in enumerate(zip(h.lines, h.lines[1:]), 1):
        middle = (a + b) / 2
        for side, way, foot in (("left", 1, a - (h.half if k == 1 else 0)), ("right", -1, b + (h.half if k == len(h.lines) - 1 else 0))):
            up = [0, -way * h.t * h.cos, h.cos]
            for i, s in enumerate(_rows(lean, abs(middle - foot) / h.cos - h.purlin["width"] / 2 - CLEAR, most), 1):
                y = foot + way * s * h.cos
                at = [y + up[1] * h.purlin["depth"], h.steel(y) + up[2] * h.purlin["depth"]]
                out += [{"kind": "purlin", "bay": n, "slope": f"{k} {side}", "row": i, "from": [x, *at], "to": [far, *at], "up": up} for n, (x, far) in enumerate(zip(xs, xs[1:]), 1)]
    return out


def _framework(h, w, steps, openings):
    """The rails of one wall, and the frames round its openings."""
    wide = h.rail["width"]
    rows = list(steps)
    while w not in WALLS[:2] and len(steps) > 1 and rows[-1] < h.eaves + h.t * (h.lines[1] / 2 + h.half):
        rows.append(rows[-1] + steps[1] - steps[0])  # and on into the gable
    held, out = [s[0] for s in h.supports(w)], []
    put = lambda kind, a, b, **more: out.append({"kind": kind, "wall": w, "from": h.spot(w, *a), "to": h.spot(w, *b), "up": OUT[w], **more})  # noqa: E731
    for row, z in enumerate(rows, 1):
        for a, b in _free(h, w, z + wide / 2):
            for o in openings:
                if z - wide / 2 < o["sill"] + o["height"] + wide - 1e-6 and (o["door"] or z + wide / 2 > o["sill"] - wide + 1e-6):
                    o["cuts"].add(z)
            stops = sorted({a, b, *(s for s in held if a < s < b)})
            for p, q in zip(stops, stops[1:]):
                for c, d in _without([(p, q)], [(o["offset"] - wide, o["offset"] + o["width"] + wide) for o in openings if z in o["cuts"]]):
                    if d - c >= SHORTEST:
                        put("rail", (c, z), (d, z), row=row)
    for o in openings:
        a, b, head = o["offset"], o["offset"] + o["width"], o["sill"] + o["height"]
        for along in (a - wide / 2, b + wide / 2):
            here = [z for z in rows if z not in o["cuts"] and any(p <= along - wide / 2 and along + wide / 2 <= q for p, q in _free(h, w, z + wide / 2))]
            low = 0.0 if o["door"] else max((z + wide / 2 for z in here if z < o["sill"]), default=0.0)
            high = min((z - wide / 2 for z in here if z > head), default=min(h.limit(w, along - wide / 2), h.limit(w, along + wide / 2)))
            put("jamb", (along, low), (along, high), of=o["name"])
        put("head", (a, head + wide / 2), (b, head + wide / 2), of=o["name"])
        if not o["door"]:
            put("sill", (a, o["sill"] - wide / 2), (b, o["sill"] - wide / 2), of=o["name"])
    _apart(out, w, wide)
    for o in openings:
        del o["cuts"]
    return out


def _free(h, w, top):
    """Where along a wall a rail that reaches up to `top` has room under the roof."""
    a, b = h.ends(w)
    if w in WALLS[:2]:
        return [(a, b)] if top <= h.wall_top else []
    if top <= h.eaves:
        return [(a, b)]
    if not h.t:
        return []
    out, back = [], (top - h.eaves) / h.t - h.half  # from the line of columns to where the steel is that high
    for p, q in zip(h.lines, h.lines[1:]):
        if p + back < q - back:
            if out and out[-1][1] >= p + back:
                out[-1] = (out[-1][0], q - back)
            else:
                out.append((p + back, q - back))
    return out


def _without(pieces, gaps):
    for a, b in gaps:
        pieces = [(p, q) for c, d in pieces for p, q in ((c, min(d, a)), (max(c, b), d)) if q > p]
    return pieces


def _apart(parts, w, wide):
    """Refuse openings whose frames run into each other."""
    along = 0 if w in WALLS[:2] else 1
    boxes = []
    for p in parts:
        (u0, z0), (u1, z1) = ((q[along], q[2]) for q in (p["from"], p["to"]))
        boxes.append((p, (u0 - wide / 2, u1 + wide / 2, z0, z1) if p["kind"] == "jamb" else (u0, u1, z0 - wide / 2, z0 + wide / 2)))
    framed = [b for b in boxes if "of" in b[0]]
    for p, a in framed:
        for q, b in framed:
            if p["of"] != q["of"] and min(a[1], b[1]) - max(a[0], b[0]) > 0.01 and min(a[3], b[3]) - max(a[2], b[2]) > 0.01:
                raise ValueError(f"{p['of']} and {q['of']} are too close together: their frames need {2 * wide:g} mm between the openings, and a rail between two above each other")


def _opening(h, o, base):
    a, b, head, wide, name = o["offset"], o["offset"] + o["width"], o["sill"] + o["height"], h.rail["width"], o["name"]
    if o["width"] <= 0 or o["height"] <= 0:
        raise ValueError(f"{name}: its width and height have to be positive")
    first, last = h.ends(o["wall"])
    if a - wide < first or b + wide > last:
        raise ValueError(f"{name}: runs past the end of the wall: with its frame it takes {a - wide:.0f} to {b + wide:.0f} mm, and there is {first:.0f} to {last:.0f}")
    if o["sill"] < 0:
        raise ValueError(f"{name}: starts at {o['sill']:g} mm, below the floor")
    if head <= base:
        raise ValueError(f"{name}: ends at {head:g} mm, and there is no wall to cut above the panels' lower edge, base_mm {base:g}")
    room = min(h.limit(o["wall"], a - wide), h.limit(o["wall"], b + wide)) - wide
    if head > room:
        raise ValueError(f"{name}: is too high: its top is at {head:.0f} mm, and with its frame there is room to {room:.0f}")
    if o["sill"] - base < STEP:
        for at, half, what in h.supports(o["wall"]):
            if a < at + half and b > at - half:
                raise ValueError(f"{name}: {what} would stand in it ({at - half:.0f} to {at + half:.0f} mm along the wall)")
        for n in h.braced if o["wall"] in WALLS[:2] else ():
            if a < h.frames[n] and b > h.frames[n - 1]:
                raise ValueError(f"{name}: bay {n} is braced, and the braces would cross it: put it in another bay, or give the hall other braced_bays")
    return {**o, "along": a - (h.x0 - h.thick if o["wall"] in WALLS[:2] else h.y0), "cuts": set(), "door": o["sill"] - base < STEP}


def _roof(h, thick, out):
    x, far, slopes = h.x0 - out, h.x1 + out, []
    for k, (a, b) in enumerate(zip(h.lines, h.lines[1:]), 1):
        middle = (a + b) / 2
        low, high = h.y0 - out if k == 1 else a, h.y1 + out if k == len(h.lines) - 1 else b
        for side, p, q in (("left", low, middle), ("right", middle, high)):
            zp, zq = h.steel(p) + h.on_top, h.steel(q) + h.on_top
            slopes.append({"slope": f"{k} {side}", "outline": [[x, p], [far, p], [far, q], [x, q]], "z": [zp, zp, zq, zq], "vertical": thick / h.cos})
    return slopes


def _walls(h, thick, base):
    long, wide = h.x1 - h.x0 + 2 * thick, h.y1 - h.y0
    flat = [[0, base], [long, base], [long, h.wall_top], [0, h.wall_top]]
    top = [h.y1, *(y for k in range(len(h.lines) - 1, 0, -1) for y in ((h.lines[k - 1] + h.lines[k]) / 2, h.lines[k - 1]))][:-1] + [h.y0]
    gable = [[0, base], [wide, base], *([y - h.y0, h.steel(y) + h.on_top] for y in top)]
    return [{"wall": w, "origin": at, "turn": turn, "outline": outline, "thick": thick} for w, at, turn, outline in (
        ("first_line", [h.x0 - thick, h.y0 - thick], 0, flat), ("last_line", [h.x0 - thick, h.y1], 0, flat),
        ("start", [h.x0, h.y0], 90, gable), ("end", [h.x1 + thick, h.y0], 90, gable))]
