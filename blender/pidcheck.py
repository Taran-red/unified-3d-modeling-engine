"""The verifier's own reading of a P&ID sheet: what each symbol is by its shape, what it is called by the words beside it, and what is joined to what
by where the lines run. Compared with what was asked. Shares no code with pid.py."""
import math
import re

NEAR = 0.15  # mm: touching
EDGE = 10.0  # mm: from the paper's edge to the frame
SAYS = {"gate": "Gate valve", "globe": "Globe valve", "ball": "Ball valve", "check": "Check valve", "control": "Control valve", "reducer": "Reducer", "field": "Instrument, in the field",
        "panel": "Instrument, on the panel", "dcs": "Instrument, on the control system's screen", "electric": "Electric signal", "pneumatic": "Pneumatic signal"}


def _classes(e):
    return e.getAttribute("class").split()


def _moved(e, top):
    """Where a point of an element lands on the sheet, all its transforms and its parents' applied."""
    steps = []
    while e is not None and e.nodeType == 1:
        steps += [(k, [float(v) for v in re.findall(r"-?[\d.]+", a)]) for k, a in reversed(re.findall(r"(\w+)\(([^)]*)\)", e.getAttribute("transform")))]
        if e is top:
            break
        e = e.parentNode

    def at(p):
        x, y = p
        for k, v in steps:
            if k == "translate":
                x, y = x + v[0], y + (v[1] if len(v) > 1 else 0)
            elif k == "rotate":
                c, s = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
                x, y = c * x - s * y, s * x + c * y
        return x, y
    return at, sum(v[0] for k, v in steps if k == "rotate")


def _strokes(d):
    """A path's pieces: [(points, closed, how many curves)]; a curve as 32 short pieces."""
    out, points, curves = [], [], 0
    for c, a in re.findall(r"([MLQZ])([^MLQZ]*)", d):
        n = [float(v) for v in re.findall(r"-?[\d.]+", a)]
        q = list(zip(n[::2], n[1::2]))
        if c == "M":
            if points:
                out.append((points, False, curves))
            points, curves = q, 0
        elif c == "L":
            points = points + q
        elif c == "Q":
            for h, e in zip(q[::2], q[1::2]):
                s = points[-1]
                points = [*points, *((((1 - t) ** 2 * s[0] + 2 * t * (1 - t) * h[0] + t * t * e[0]), ((1 - t) ** 2 * s[1] + 2 * t * (1 - t) * h[1] + t * t * e[1])) for t in (k / 32 for k in range(1, 33)))]
                curves += 1
        elif c == "Z":
            out.append((points, True, curves))
            points, curves = [], 0
    return out + ([(points, False, curves)] if points else [])


class Shape:
    """A symbol: its strokes and circles where they are on the sheet."""

    def __init__(self, g, top):
        self.lines, self.rings, self.words = [], [], []
        for e in g.getElementsByTagName("*"):
            at, _ = _moved(e, top)
            if e.tagName == "path" and "gap" not in _classes(e):
                self.lines += [([at(p) for p in pts], shut, n) for pts, shut, n in _strokes(e.getAttribute("d"))]
            elif e.tagName == "circle":
                self.rings.append((at((float(e.getAttribute("cx")), float(e.getAttribute("cy")))), float(e.getAttribute("r")), "full" in _classes(e)))
        xs = [p[0] for pts, _, _ in self.lines for p in pts] + [c[0] + s * r for c, r, _ in self.rings for s in (-1, 1)]
        ys = [p[1] for pts, _, _ in self.lines for p in pts] + [c[1] + s * r for c, r, _ in self.rings for s in (-1, 1)]
        self.box = (min(xs), min(ys), max(xs), max(ys))
        self.mid = ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)
        self.boxes = [(min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)) for q, _, _ in self.lines]  # each stroke's own
        self.tag = None

    def off(self, p):
        """How far a point is from its box; 0 inside."""
        x0, y0, x1, y1 = self.box
        return math.hypot(max(x0 - p[0], 0, p[0] - x1), max(y0 - p[1], 0, p[1] - y1))

    def rim(self, p):
        """How far a point is from its outline's edge."""
        if self.rings and not self.lines or len(self.rings) == 1 and abs(self.rings[0][1] * 2 - (self.box[2] - self.box[0])) < NEAR:
            c, r, _ = self.rings[0]
            return abs(math.dist(c, p) - r)
        pts, _, _ = max(self.lines, key=lambda s: len(s[0]) * s[1])
        return min(_off(p, a, b) for a, b in zip(pts, [*pts[1:], pts[0]]))


    def inside(self, p):
        """Whether a point is inside its outline."""
        if self.rings:
            return math.dist(self.rings[0][0], p) < self.rings[0][1]
        pts, _, _ = max(self.lines, key=lambda s: len(s[0]) * s[1])
        return sum((a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) for a, b in zip(pts, [*pts[1:], pts[0]])) % 2 == 1


def _off(p, a, b):
    """From a point to a straight piece."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def equipment_kind(s):
    x0, y0, x1, y1 = s.box
    w, h = x1 - x0, y1 - y0
    shut = [(pts, n) for pts, closed, n in s.lines if closed]
    inner = [pts for pts, closed, _ in s.lines if not closed]
    if s.rings:
        if len(inner) == 2:
            return "compressor"
        if len(inner) == 1 and len(inner[0]) == 3 and abs(max(p[0] for p in inner[0]) - x1) < 0.2:
            return "pump"  # its triangle points along the flow
        return "exchanger" if len(inner) == 1 and len(inner[0]) == 6 else None
    if len(shut) != 1:
        return None
    pts, curves = shut[0]
    if curves == 2:
        level = [p for p in inner if abs(p[0][1] - p[-1][1]) < NEAR]
        return "drum" if w > h and not inner else "column" if len(level) >= 3 else "vessel" if not inner else None
    if curves:
        return None
    if len(inner) == 1 and len(inner[0]) == 8 and len({(round(x, 1), round(y, 1)) for x, y in pts}) == 5:  # two triangles from one point, and a zigzag over it
        c = inner[0][0]
        return "relief" if sum(math.dist(p, c) < NEAR for p in pts) >= 2 and abs(inner[0][-1][0] - c[0]) < NEAR and inner[0][-1][1] < c[1] else None
    if len(pts) == 5 and abs(min(pts, key=lambda p: p[1])[0] - (x0 + x1) / 2) < 0.2:
        return "tank"
    if len(pts) == 6 and max(p[1] for p in pts) == y1 and sum(abs(p[1] - y1) < NEAR for p in pts) == 2 and max(abs(p[0] - s.mid[0]) for p in pts if abs(p[1] - y1) < NEAR) < w / 4:
        return "silo"
    if len(pts) == 4:
        return "filter" if len(inner) == 1 and abs(inner[0][0][0] - inner[0][-1][0]) > w * 0.9 else "box" if not inner else None
    return None


def part_kind(s, along):
    """What a symbol on a line is, seen along the line; and the middle that must lie on it."""
    tall = (-along[1], along[0])
    own = lambda c: lambda p: (round((p[0] - c[0]) * along[0] + (p[1] - c[1]) * along[1], 1), round((p[0] - c[0]) * tall[0] + (p[1] - c[1]) * tall[1], 1))  # noqa: E731
    tie = next((pts for pts, shut, n in s.lines if shut and len(pts) == 4 and not n), None)
    if tie:
        c = (sum(p[0] for p in tie) / 4, sum(p[1] for p in tie) / 4)
        at = [own(c)(p) for p in tie]
        if {(abs(a), abs(b)) for a, b in at} == {(5.0, 2.5)} and at[0][0] == -at[1][0] and at[0][1] == -at[1][1]:
            dome = [1 for pts, shut, n in s.lines if shut and n == 2]
            if dome:
                return ("control", c) if not s.rings else (None, c)
            if not s.rings:
                return "gate", c
            return ("globe" if s.rings[0][2] else "ball", c) if math.dist(s.rings[0][0], c) < NEAR else (None, c)
        ends = {a: max(abs(b) for x, b in at if x == a) for a in {a for a, _ in at}}
        return ("reducer" if len(ends) == 2 and len(set(ends.values())) == 2 else None), s.mid
    pieces = sorted(tuple(sorted(own(s.mid)(p) for p in pts)) for pts, _, _ in s.lines)
    slant = [p for p in pieces if p[0][0] != p[-1][0]]
    return ("check" if len(pieces) == 3 and len(slant) == 1 and {abs(q[0]) for q in slant[0]} == {5.0} else None), s.mid


class Sheet:
    def __init__(self, root):
        self.top = next(g for g in root.getElementsByTagName("g") if "blender-mcp-pid" in _classes(g))
        self.equipment, self.parts, self.bubbles, self.flags, self.runs, self.signals = [], [], [], [], [], []
        self.streams, self.thin = [], set()  # diamonds with a number in them; which runs are drawn thin
        self.arrows, self.leaders, self.dots, self.words, self.key, self.key_words, self.key_shapes = [], [], [], [], set(), [], []
        own = {"equipment": self.equipment, "valve": self.parts, "reducer": self.parts, "bubble": self.bubbles, "flag": self.flags, "stream": self.streams}
        self._walk(self.top, own)

    def _walk(self, node, own):
        for e in node.childNodes:
            if e.nodeType != 1:
                continue
            cls = _classes(e)
            at, turned = _moved(e, self.top)
            if e.tagName == "g":
                if "legend" in cls:
                    for t in e.childNodes:
                        if t.tagName == "text":
                            said = "".join(c.data for c in t.childNodes)
                            x, y = _moved(t, self.top)[0]((float(t.getAttribute("x")), float(t.getAttribute("y"))))
                            self.key.add(said)
                            self.key_words.append((said, x, x + 0.45 * (3 if "head" in _classes(t) else 2.5) * len(said), y))  # Arial is a little wider than that
                        elif t.tagName == "g":
                            self.key_shapes.append(Shape(t, self.top).box)
                    continue
                kind = next((k for k in own if k in cls), None)
                if kind:
                    own[kind].append(Shape(e, self.top))
                    if kind == "stream":
                        own[kind][-1].tag = " ".join("".join(c.data for c in t.childNodes) for t in e.getElementsByTagName("text"))
                    if kind == "bubble":
                        s = own[kind][-1]
                        s.words = [("".join(c.data for c in t.childNodes), float(t.getAttribute("y"))) for t in e.getElementsByTagName("text")]
                        s.tag = "-".join(w for w, _ in sorted(s.words, key=lambda w: w[1]))
                        ring = s.rings[0]
                        bar = [p for p, shut, _ in s.lines if not shut and abs(p[0][1] - ring[0][1]) < NEAR and abs(abs(p[0][0] - p[-1][0]) - 2 * ring[1]) < NEAR]
                        square = [p for p, shut, _ in s.lines if shut and len(p) == 4]
                        s.place = "dcs" if square and bar else "panel" if bar else "field" if not s.lines else None
                    continue
                self._walk(e, own)
            elif e.tagName == "text":
                size = float((re.search(r"font-size:([\d.]+)", e.getAttribute("style")) or [0, {"tag": 3, "small": 2}.get(cls[0] if cls else "", 2.5)])[1])
                said = "".join(c.data for c in e.childNodes)
                x, y = at((float(e.getAttribute("x")), float(e.getAttribute("y")) - 0.36 * size))
                a, b = 0.55 * size * len(said) / 2, 0.36 * size
                self.words.append({"said": said, "at": (x, y), "box": (x - b, y - a, x + b, y + a) if turned else (x - a, y - b, x + a, y + b), "kind": cls[0] if cls else ""})
            elif e.tagName == "circle" and "dot" in cls:
                self.dots.append(at((float(e.getAttribute("cx")), float(e.getAttribute("cy")))))
            elif e.tagName == "path":
                for pts, _, _ in _strokes(e.getAttribute("d")):
                    pts = [at(p) for p in pts]
                    if "run" in cls:
                        self.thin |= {len(self.runs)} if "thin" in cls else set()
                        self.runs.append(pts)
                    elif "signal" in cls:
                        self.signals.append((pts, next((c for c in cls if c != "signal"), "")))
                    elif "arrow" in cls:
                        self.arrows.append(pts)
                    elif "leader" in cls:
                        self.leaders.append(pts)


def _along(path, p):
    """How far along a path a point is, how far off it, and which way the path goes there."""
    best, gone = (math.inf, 0.0, (1, 0)), 0.0
    for a, b in zip(path, path[1:]):
        long = math.dist(a, b)
        u = ((b[0] - a[0]) / (long or 1), (b[1] - a[1]) / (long or 1))
        t = max(0.0, min(long, (p[0] - a[0]) * u[0] + (p[1] - a[1]) * u[1]))
        off = math.dist(p, (a[0] + t * u[0], a[1] + t * u[1]))
        if off < best[0] - 1e-9:
            best = (off, gone + t, u)
        gone += long
    return best[1], best[0], best[2]


def _end(end):
    return end.get("equipment") or (f"line {end['line']}" if "line" in end else f"the flag {end['sheet']!r}")


def problems(root, want):
    """What a sheet says otherwise than asked: want is {"equipment", "lines", "instruments", "signals"} as pid.py takes it."""
    s, out = Sheet(root), []
    said = [w["said"] for w in s.words]

    # equipment: named by the bold word right below it
    for w in s.words:
        if w["kind"] == "tag":
            off = lambda e: min(e.off((x, w["at"][1])) for x in (w["box"][0], w["at"][0], w["box"][2]))  # noqa: E731, B023  a line may leave where its middle would be
            near = min(s.equipment, key=off, default=None)
            if near is None or off(near) > 5:
                out.append(f"{w['said']} stands beside no equipment")
            elif near.tag:
                out.append(f"{near.tag} and {w['said']} name the same equipment")
            else:
                near.tag = w["said"]
    asked = {e["tag"]: e for e in want["equipment"]}
    out += [f"{t} isn't on the sheet" for t in asked if t not in [e.tag for e in s.equipment]]
    out += [f"the sheet has {e.tag or 'equipment without a name'}, which wasn't asked for" for e in s.equipment if e.tag not in asked]
    for e in s.equipment:
        if e.tag in asked and equipment_kind(e) != asked[e.tag]["kind"]:
            out.append(f"{e.tag} is drawn as {equipment_kind(e) or 'something unknown'}, not {asked[e.tag]['kind']}")
        if e.tag in asked and asked[e.tag].get("name") and asked[e.tag]["name"] not in said:
            out.append(f"{e.tag} has lost its name {asked[e.tag]['name']}")

    # lines: each found by its number, which stands right beside it and nearer to it than to any other
    runs, taken = {}, set()
    for ln in want["lines"]:
        number = ln["tag"] or ln["name"]
        at = [w for w in s.words if w["said"] == number]
        if len(at) != 1:
            out.append(f"{ln['name']}: its number {number} is on the sheet {len(at)} times")
            continue
        off = sorted((_along(p, at[0]["at"])[1], n) for n, p in enumerate(s.runs))
        if not off or off[0][0] > 4 or off[0][1] in taken:
            out.append(f"{ln['name']}: no line beside its number {number}")
            continue
        if len(off) > 1 and off[1][0] - off[0][0] < 0.5:
            out.append(f"{ln['name']}: its number stands between two lines")
        taken.add(off[0][1])
        runs[ln["name"]] = s.runs[off[0][1]]
    if len(s.runs) != len(want["lines"]):
        out.append(f"the sheet has {len(s.runs)} lines, {len(want['lines'])} were asked for")

    def ends_at(p, own):
        e = next((e for e in s.equipment if e.rim(p) < NEAR), None)
        if e:
            return e.tag
        f = next((f for f in s.flags if f.off(p) < NEAR), None)
        if f:
            inside = [w["said"] for w in s.words if f.off(w["at"]) == 0]
            return f"the flag {inside[0]!r}" if inside else "a flag without words"
        q = next((n for n, r in runs.items() if n != own and _along(r, p)[1] < NEAR), None)
        if q:
            return f"line {q}" if any(math.dist(d, p) < NEAR for d in s.dots) else f"line {q} without the dot of a tee"
        return "nothing"

    # what is on them, in order
    where, controls = {}, {}
    numbers = {ln["tag"] or ln["name"] for ln in want["lines"]}
    free = [w for w in s.words if w["kind"] == "" and w["said"] not in numbers and not any(f.off(w["at"]) == 0 for f in s.flags)]
    apart = lambda p, q: math.hypot(max(q[0] - p[2], p[0] - q[2], 0), max(q[1] - p[3], p[1] - q[3], 0))  # noqa: E731
    pairs = sorted((round(min(apart(w["box"], b) for b in v.boxes), 2), math.dist(w["at"], v.mid), k, n) for k, w in enumerate(free) for n, v in enumerate(s.parts))
    given = set()
    for off, _, k, n in pairs:  # the closest word and symbol first, each once
        if off < 4 and k not in given and s.parts[n].tag is None:
            s.parts[n].tag = free[k]["said"]
            given.add(k)
    out += [f"{w['said']!r} stands beside nothing" for k, w in enumerate(free) if k not in given]
    for k, w in enumerate(free):
        near = [(off, s.parts[n]) for off, _, k2, n in pairs if k2 == k][:2]
        if len(near) == 2 and near[1][0] - near[0][0] < 0.5 and near[0][1].tag != near[1][1].tag:
            out.append(f"{w['said']!r} stands between {near[0][1].tag} and {near[1][1].tag}")
    for v in s.parts:
        on = min(runs, key=lambda n: _along(runs[n], v.mid)[1], default=None)
        if on is None:
            continue
        _, _, way = _along(runs[on], v.mid)
        kind, c = part_kind(v, way)
        station, off, _ = _along(runs[on], c)
        if off > NEAR:
            out.append(f"{v.tag or 'a valve'} is {off:.1f} mm beside every line")
            continue
        v.way = way
        where.setdefault(on, []).append((station, kind, v.tag))
        if kind == "control":
            controls[v.tag] = v
    round_ = {p["line"] for ln in want["lines"] for p in ln["parts"] if "end" in p}  # bypasses: which of their ends is where counts
    which = lambda m, end: f"{m} ({'its start' if end == 'from' else 'its end'})" if m in round_ else m  # noqa: E731
    for n, r in runs.items():
        for m, q in runs.items():
            for p, end in ((q[0], "from"), (q[-1], "to")) if m != n else ():
                if _along(r, p)[1] < NEAR:
                    where.setdefault(n, []).append((_along(r, p)[0], "tee", which(m, end)))
        for foot in s.leaders:
            if _along(r, foot[0])[1] < NEAR:
                b = next((b for b in s.bubbles if b.off(foot[-1]) == 0), None)
                where.setdefault(n, []).append((_along(r, foot[0])[0], "tap", b.tag if b else None))
    for ln in want["lines"]:
        n = ln["name"]
        if n not in runs:
            continue
        r = runs[n]
        for way, p in (("from", r[0]), ("to", r[-1])):
            is_ = ends_at(p, n)
            if is_ != _end(ln[way]):
                out.append(f"{n} {'starts at' if way == 'from' else 'ends at'} {is_}, not {_end(ln[way])}")
            elif "equipment" in ln[way] and any(e.tag == is_ and equipment_kind(e) == "relief" for e in s.equipment):
                e = next(e for e in s.equipment if e.tag == is_)
                if (abs(p[1] - e.box[3]) < NEAR) != (way == "to"):
                    out.append(f"{n} {'leaves' if way == 'from' else 'enters'} {is_} on the wrong side: a relief valve is entered from below")
            elif ln[way].get("side") in ("tube", "shell"):  # an exchanger's zigzag, across it, is its tubes
                (cx, cy), *_ = next(e for e in s.equipment if e.tag == is_).rings[0]
                drawn = "tube" if abs(p[0] - cx) > abs(p[1] - cy) else "shell"
                if drawn != ln[way]["side"]:
                    out.append(f"{n} meets the {drawn} side of {is_} on the sheet, not its {ln[way]['side']} side")
        has = [(k, t) for _, k, t in sorted(where.get(n, []), key=lambda w: w[0])]
        should = [(p["kind"], which(p["line"], p.get("end")) if p["kind"] == "tee" else p["tag"]) for p in ln["parts"]]
        if has != should:
            tell = lambda v: ", ".join(f"{k or 'unknown'} {t or 'without a name'}" for k, t in v) or "nothing"  # noqa: E731
            out.append(f"{n} carries {tell(has)}; asked was {tell(should)}")
        (ax, ay), (bx, by) = r[-2], r[-1]
        long = math.dist((ax, ay), (bx, by))
        way = ((bx - ax) / long, (by - ay) / long)
        good = [a for a in s.arrows if math.dist(a[0], (bx, by)) < 1.5 and _along(r, a[0])[1] < NEAR
                and ((a[0][0] - (a[1][0] + a[2][0]) / 2) * way[0] + (a[0][1] - (a[1][1] + a[2][1]) / 2) * way[1]) > 2]
        if len(good) != 1:
            out.append(f"{n} has {'no' if not good else 'more than one'} arrow at its end")

    # instruments and signals
    bubbles = {b.tag: b for b in s.bubbles}
    out += [f"{i['tag']} isn't on the sheet" for i in want["instruments"] if i["tag"] not in bubbles]
    out += [f"the sheet has instrument {b.tag}, which wasn't asked for" for b in s.bubbles if b.tag not in {i["tag"] for i in want["instruments"]}]
    if len(bubbles) != len(s.bubbles):
        out.append("two instruments have the same name")
    for i in want["instruments"]:
        b = bubbles.get(i["tag"])
        if b is None:
            continue
        if b.place != i["place"]:
            out.append(f"{i['tag']} is drawn as {b.place or 'something unknown'}, not {i['place']}")
        if i.get("on"):
            foot = next((q[0] for q in s.leaders if b.off(q[-1]) == 0), None)
            e = next((e for e in s.equipment if foot and e.rim(foot) < NEAR), None)
            if e is None or e.tag != i["on"]:
                out.append(f"{i['tag']} hangs on {e.tag if e else 'nothing'}, not {i['on']}")

    def wired(p):
        b = next((b for b in s.bubbles if abs(math.dist(b.rings[0][0], p) - b.rings[0][1]) < NEAR), None)
        c = next((t for t, v in controls.items() if v.off(p) < NEAR and _off(p, v.mid, v.mid) > 2), None)
        return b.tag if b else c
    has = [(wired(p[0]), wired(p[-1]), k) for p, k in s.signals]
    should = [(q["from"], q["to"], q["kind"]) for q in want["signals"]]
    out += [f"no {k} signal from {a} to {b}" for a, b, k in should if (a, b, k) not in has]
    out += [f"a {k} signal goes from {a or 'nothing'} to {b or 'nothing'}, which wasn't asked for" for a, b, k in has if (a, b, k) not in should]

    # can it be read
    ways = [(n, r) for n, r in runs.items()] + [("a signal", p) for p, _ in s.signals]
    pieces = [(n, k, a, b) for k, (n, r) in enumerate(ways) for a, b in zip(r, r[1:])]
    for i, (n, k, a, b) in enumerate(pieces):
        if abs(a[0] - b[0]) > NEAR and abs(a[1] - b[1]) > NEAR:
            out.append(f"{n} runs at a slant")
        for m, k2, c, d in pieces[i + 1:]:
            if k == k2:
                continue
            for u in (0, 1):
                if abs(a[u] - b[u]) < NEAR and abs(c[u] - d[u]) < NEAR and abs(a[u] - c[u]) < 1:
                    lap = min(max(a[1 - u], b[1 - u]), max(c[1 - u], d[1 - u])) - max(min(a[1 - u], b[1 - u]), min(c[1 - u], d[1 - u]))
                    if lap > 0.5:
                        out.append(f"{n} and {m} lie on each other")
    for n, _, a, b in pieces:
        steps = max(2, int(math.dist(a, b)))
        on = [(a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps) for k in range(steps + 1)]
        out += [f"{n} runs through {e.tag}" for e in s.equipment if any(e.inside(p) and e.rim(p) > 0.3 for p in on if e.off(p) == 0)]
    solids = [("a flag", f.box) for f in s.flags] + [(b.tag, b.box) for b in s.bubbles]
    hit = lambda p, q, room=0.0: min(p[2], q[2]) - max(p[0], q[0]) > room and min(p[3], q[3]) - max(p[1], q[1]) > room  # noqa: E731
    for n, _, a, b in pieces:
        line = (min(a[0], b[0]) - 0.2, min(a[1], b[1]) - 0.2, max(a[0], b[0]) + 0.2, max(a[1], b[1]) + 0.2)
        out += [f"{n} runs through {t}" for t, box in solids if hit(line, (box[0] + 0.5, box[1] + 0.5, box[2] - 0.5, box[3] - 0.5))]
        out += [f"{n} runs over the words {w['said']!r}" for w in s.words if hit(line, w["box"])]
    solids += [(v.tag, v.box) for v in s.parts] + [(e.tag, e.box) for e in s.equipment]
    for i, (t, box) in enumerate(solids):
        out += [f"{t} is drawn over {u}" for u, other in solids[i + 1:] if hit(box, other, 0.1)]
    flags = [f.box for f in s.flags]
    for i, w in enumerate(s.words):
        out += [f"{w['said']!r} is written over {v['said']!r}" for v in s.words[i + 1:] if hit(w["box"], v["box"])]
        out += [f"{w['said']!r} is written over {t}" for t, box in solids if box not in flags and hit(w["box"], box)]
    used = {p["kind"] for ln in want["lines"] for p in ln["parts"]} - {"tee", "tap"} | {i["place"] for i in want["instruments"]} | {q["kind"] for q in want["signals"]}
    out += [f"the list of symbols leaves out {SAYS[k]}" for k in sorted(used) if SAYS[k] not in s.key]
    out += [f"two symbols in the list of symbols stand less than 1 mm apart, {a[1]:.0f} mm down" for i, a in enumerate(s.key_shapes) for b in s.key_shapes[i + 1:] if hit(a, b, -1.0)]
    if root.getAttribute("viewBox"):
        wide, high = [float(x) for x in root.getAttribute("viewBox").split()][2:]
        for said, x0, x1, y0, y1 in [(t, a, b, y, y) for t, a, b, y in s.key_words] + [(w["said"], *(w["box"][k] for k in (0, 2, 1, 3))) for w in s.words]:
            if x0 < EDGE or x1 > wide - EDGE or y0 < EDGE or y1 > high - EDGE:
                out.append(f"{said!r} runs out of the frame of the sheet")
    return list(dict.fromkeys(out))


def from_model(lines, asked, kinds):
    """What the sheet should show, as problems() takes it: from the lines measured in the finished model and the job's own words. lines: [{"name", "tag",
    "ends": [("equipment" | "line", name) or ("open", None)], "pieces": [(a valve's kind, name) | ("tee", the branch, and which end of it) | ("reducer", its sizes)] from its
    start to its end}]; kinds: {equipment: what the job made it}."""
    more = asked if isinstance(asked, dict) else {}
    out = {"equipment": [], "lines": [], "instruments": [], "signals": []}
    taps = {}
    for i in more.get("instruments", []):
        out["instruments"].append({"tag": i["tag"], "place": i.get("place", "field")} | ({"on": i["on"]} if i.get("on") else {}))
        if i.get("line"):
            taps.setdefault((i["line"], i.get("after")), []).append({"kind": "tap", "tag": i["tag"]})
    on_pipes = []
    met, round_ = [], {ln["name"] for ln in lines if ln["ends"][0][0] == "line" and ln["ends"][0][:2] == ln["ends"][1][:2]}  # both ends on one line
    for ln in lines:
        met += [name for kind, name, *_ in ln["ends"] if kind == "equipment" and name not in met]
        parts = list(taps.get((ln["name"], None), []))
        for kind, what, *which in ln["pieces"]:
            if kind == "gauge":  # an instrument of the model itself
                parts.append({"kind": "tap", "tag": what})
                on_pipes.append({"tag": what, "place": "field"})
                continue
            if kind == "reducer":
                parts.append({"kind": kind, "tag": " x ".join(sorted(what, key=lambda s: -int(re.sub(r"\D", "", s) or 0)))})
                continue
            parts.append({"kind": "tee", "line": what, **({"end": which[0]} if what in round_ else {})} if kind == "tee" else {"kind": "control" if what in more.get("control_valves", []) else kind, "tag": what})
            parts += taps.pop((ln["name"], what), [])
        ends = [{"sheet": more.get("open_ends", {}).get(ln["name"], "Open end")} if kind == "open" else {kind: name, **({"side": side[0]} if side and side[0] else {})} for kind, name, *side in ln["ends"]]
        out["lines"].append({"name": ln["name"], "tag": ln["tag"] or "", "from": ends[0], "to": ends[1], "parts": parts})
    for t in met:
        said = more.get("equipment", {}).get(t, {})
        said = said if isinstance(said, dict) else {"kind": said}
        out["equipment"].append({"tag": t, "kind": said.get("kind", kinds.get(t, "box")), "name": said.get("name", "")})
    out["instruments"] = on_pipes + out["instruments"]
    out["signals"] = [{"from": q["from"], "to": q["to"], "kind": q.get("kind", "electric")} for q in more.get("signals", [])]
    return out


def unseen(root, ink, word_ink):
    """What is in the file but can't be made out on the rendered picture. ink(points), word_ink((middle, half its length, half its height, its way)): shares of dark."""
    s, out = Sheet(root), []
    for what, paths, least in (("a line", s.runs, 0.8), ("a signal", [p for p, _ in s.signals], 0.4)):
        for pts in paths:
            on = [(a[0] + (b[0] - a[0]) * k / 10, a[1] + (b[1] - a[1]) * k / 10) for a, b in zip(pts, pts[1:]) for k in range(1, 10)]
            on = [p for p in on if not any(v.box[0] <= p[0] <= v.box[2] and v.box[1] <= p[1] <= v.box[3] for v in s.parts)]  # a valve stands in its line: looked for below
            if on and ink(on) < least:
                out.append(f"{what} from {pts[0][0]:.0f}, {pts[0][1]:.0f} mm is in the file but not visible on the rendered sheet")
    for w in s.words:
        x0, y0, x1, y1 = w["box"]
        wide, high = (x1 - x0) / 2, (y1 - y0) / 2
        if not 0.03 < word_ink((((x0 + x1) / 2, (y0 + y1) / 2), max(wide, high), min(wide, high), (1.0, 0.0) if wide >= high else (0.0, -1.0))) < 0.7:
            out.append(f"{w['said']!r} can't be read on the rendered sheet")
    for e in s.equipment + s.parts + s.bubbles:
        edge = [p for pts, _, _ in e.lines for p in pts] + [(c[0] + r * math.cos(t), c[1] + r * math.sin(t)) for c, r, *_ in e.rings for t in (0.3, 1.9, 3.5, 5.1)]
        if edge and ink(edge) < 0.5:
            out.append(f"{e.tag or 'a symbol'} is in the file but not visible on the rendered sheet")
    return list(dict.fromkeys(out))


def against_flow(lines, flow, kinds):
    """What a flow diagram says otherwise than the model: messages. lines: measured, as from_model() takes them; flow: the flow diagram's job; kinds: {equipment
    of the model: its kind}. Every stream needs lines of its own that lead from its start to its end
    without passing other equipment, at least at one of its ends; lines without a stream are fine."""
    if flow["diagram"]["kind"] == "block":
        return ["it is a block diagram, which names no equipment: compare with a process diagram"]
    has = {t: k for t, k in kinds.items() if k != "relief"}  # flow diagrams leave safety valves out
    drawn = {e["tag"]: e["kind"] for e in flow["equipment"]}
    out = [f"{t} is on the flow diagram, not in the model" for t in drawn if t not in has] + [f"{t} is in the model, not on the flow diagram" for t in has if t not in drawn]
    out += [f"{t} is a {drawn[t]} on the flow diagram, a {has[t]} in the model" for t in drawn if t in has and drawn[t] != has[t] and "box" not in (drawn[t], has[t])]
    ports = [("open", (ln["name"], n)) if end[0] == "open" else tuple(end[:2]) for ln in lines for n, end in enumerate(ln["ends"])]
    ways = {ln["name"]: ports[2 * k:2 * k + 2] for k, ln in enumerate(lines)}
    off = {}
    for name, (a, _) in ways.items():
        if a[0] == "line":
            off.setdefault(a[1], []).append(name)
    routes = []  # (the line it starts with, where that starts, the line it ends with, where that ends)
    for name, (start, _) in ways.items():
        if start[0] == "line":
            continue
        seen, left = set(), [name]
        while left:
            at = left.pop()
            if at in seen or at not in ways:
                continue
            seen.add(at)
            left += off.get(at, [])
            if ways[at][1][0] == "line":
                left.append(ways[at][1][1])
            else:
                routes.append((name, start, at, ways[at][1]))
    fits = lambda said, end: end == ("equipment", said["equipment"]) if "equipment" in said else end[0] == "open"  # noqa: E731
    can = {s["number"]: [k for k, (_, a, _, b) in enumerate(routes) if fits(s["from"], a) and fits(s["to"], b)] for s in flow["streams"]}
    taken = {}  # {route: the stream that has it}: one each, so that two streams can't both be the same pipe

    def give(number, tried):
        for k in can[number]:
            if k not in tried:
                tried.add(k)
                if k not in taken or give(taken[k], tried):
                    taken[k] = number
                    return True
        return False
    for s in flow["streams"]:
        a, b = s["from"].get("equipment"), s["to"].get("equipment")
        if any(t and t not in has for t in (a, b)):
            continue  # said above
        if not give(s["number"], set()):
            what = f"goes from {a} to {b}" if a and b else f"leaves {a}" if a else f"comes into {b}"
            others = [taken[k] for k in can[s["number"]] if k in taken]
            out.append(f"stream {s['number']} {what}, but no line of the model does" + (f" that isn't stream {' or '.join(dict.fromkeys(others))} already" if others else ""))
    return out


def differences(lines, said, equipment):
    """What a diagram written into the job says otherwise than the model: messages. lines: measured, as from_model() takes them, with their "size"; said:
    {"equipment": [tags], "lines": [{"line", "size", "from", "to", "has": [tag, {"tag", "kind"} or "reducer", in order]}]}, what it leaves out isn't compared;
    equipment: the names of the model's."""
    out, model = [], {ln["name"]: ln for ln in lines}
    if "equipment" in said:
        out += [f"{t} is on the diagram, not in the model" for t in said["equipment"] if t not in equipment]
        out += [f"{t} is in the model, not on the diagram" for t in equipment if t not in said["equipment"]]
    out += [f"line {ln['line']} is on the diagram, not in the model" for ln in said["lines"] if ln["line"] not in model]
    out += [f"line {n} is in the model, not on the diagram" for n in model if n not in [ln["line"] for ln in said["lines"]]]
    for ln in said["lines"]:
        if ln["line"] not in model:
            continue
        n, real = ln["line"], model[ln["line"]]
        if ln.get("size", real["size"]).upper() != real["size"].upper():
            out.append(f"{n} is {ln['size']} on the diagram, {real['size']} in the model")
        ends = [name or "open end" for _, name, *_ in real["ends"]]
        asked = [ln["from"], ln["to"]]
        back = asked != ends and asked == ends[::-1]
        if back:
            out.append(f"{n} runs the other way: from {asked[0]} to {asked[1]} on the diagram, from {ends[0]} to {ends[1]} in the model")
        else:
            out += [f"{n} {verb} {a} on the diagram, {word} {b} in the model" for a, b, verb, word in zip(asked, ends, ("comes from", "goes to"), ("from", "to")) if a != b]
        if "has" not in ln:
            continue
        kinds = {what: kind for kind, what, *_ in real["pieces"] if kind not in ("tee", "reducer")}
        has = ["reducer" if kind == "reducer" else what for kind, what, *_ in real["pieces"]]
        wanted = [h if isinstance(h, str) else h["tag"] for h in ln["has"]]
        lost, more = list(wanted), list(has)
        for h in has:
            if h in lost:
                lost.remove(h)
                more.remove(h)
        out += [f"{n} has {h} on the diagram, not in the model" for h in lost] + [f"{n} has {h} in the model, not on the diagram" for h in more]
        if not lost and not more and wanted not in ([has, has[::-1]] if back else [has]):
            out.append(f"{n} has {', '.join(wanted)} on the diagram, {', '.join(has)} in the model")
        out += [f"{h['tag']} is a {h['kind']} valve on the diagram, a {kinds[h['tag']]} valve in the model" for h in ln["has"]
                if isinstance(h, dict) and h["tag"] in kinds and h.get("kind", kinds[h["tag"]]) != kinds[h["tag"]]]
    return out
