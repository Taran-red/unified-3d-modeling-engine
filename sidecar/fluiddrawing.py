"""The check's own reading of a hydraulic or pneumatic diagram's sheets: what each symbol is by its lines, what each line joins, which component a tag names and
what the lists say about it; then fluidcheck.py operates what was read. Shares no code with fluidnet.py or fluidsheet.py."""
import math
import re
from xml.dom import minidom

import elecdrawing
import fluidcheck
from elecdrawing import NEAR, diagonal, is_box, off, width_of

LETTERS = {"pump": "P", "source": "P", "electric_motor": "M", "coil": "M", "cylinder": "A", "motor": "A", "switch": "S",
           **dict.fromkeys(("valve", "relief", "regulator", "check", "pilot_check", "throttle", "shutoff"), "V"),
           **dict.fromkeys(("tank", "filter", "cooler", "lubricator", "gauge", "accumulator", "exhaust"), "Z")}
ARROWS = ("relief", "regulator", "restrictor", "cooler", "gauge")
CALLED = {"pump": "Pump", "source": "", "electric_motor": "Pump motor", "coil": "Coil: ", "switch": "Limit switch: ", "relief": "Pressure relief valve", "regulator": "Pressure regulator",
          "check": "Check valve", "pilot_check": "Pilot-operated check valve", "throttle": "One-way throttle: ", "tank": "Tank", "cooler": "Oil cooler", "lubricator": "Lubricator",
          "gauge": "Pressure gauge", "accumulator": "Accumulator", "exhaust": "Exhaust with silencer"}
SETS = {"hydraulic": {"3/2": ("A", "PT"), "4/2": ("AB", "PT"), "4/3": ("AB", "PT")}, "pneumatic": {"3/2": ("2", "13"), "5/2": ("42", "513"), "5/3": ("42", "513")}}  # ports at the top, below


def _closed(q):
    return len(q) > 3 and math.dist(q[0], q[-1]) < NEAR


def _tip(q):
    """The apex of a triangle, and the middle of the side opposite to it."""
    a, b, c = q[:3]
    sides = [(abs(math.dist(a, b) - math.dist(a, c)), a, b, c), (abs(math.dist(b, a) - math.dist(b, c)), b, a, c), (abs(math.dist(c, a) - math.dist(c, b)), c, a, b)]
    _, tip, p, r = min(sides)
    return tip, ((p[0] + r[0]) / 2, (p[1] + r[1]) / 2)


def _tall(q):
    return max(y for _, y in q) - min(y for _, y in q)


def _way(q):
    """Which way a filled triangle points."""
    tip, foot = _tip(q)
    d = math.dist(tip, foot)
    return tip, ((tip[0] - foot[0]) / d, (tip[1] - foot[1]) / d)


class Symbol(elecdrawing.Symbol):
    """kind: what it is; at: {port: where its line meets it}. For symbols whose two ends are alike, in is the upper or left one."""

    def _what(self):
        self.at, self.boxes, self.where = {}, [], self.box
        found = [f() for f in (self._valve, self._box, self._closed_shapes, self._ringed, self._plain)]
        kinds = [k for k in found if k]
        if len(kinds) != 1 or kinds[0] in ARROWS and any(min((math.dist(_way(m)[0], e) for q in self.lines for e in (q[0], q[-1])), default=9) > NEAR for m in self.solid):
            return None  # an arrowhead has to sit on its line's end
        return kinds[0]

    def _counts(self, lines=None, rings=None, dashed=None, solid=None):
        return all(n is None or n == len(v) for n, v in ((lines, self.lines), (rings, self.rings), (dashed, self.dashed), (solid, self.solid)))

    def _valve(self):
        boxes = sorted((q for q in self.lines if is_box(q) and abs(width_of(q) - 12) < NEAR and abs(_tall(q) - 12) < NEAR), key=lambda q: min(x for x, _ in q))
        if len(boxes) not in (2, 3) or self.rings or self.dashed:
            return None
        self.boxes = [(min(x for x, _ in q), min(y for _, y in q)) for q in boxes]
        if any(abs(b[0] - a[0] - 12) > NEAR or abs(b[1] - a[1]) > NEAR for a, b in zip(self.boxes, self.boxes[1:])):
            return None
        self.inner = [q for q in self.lines if q not in boxes]
        return "valve"

    def positions(self):
        """For each box {place on it: the places it is joined to}, places as (x, "top" or "foot") from its left edge; and what is wrong inside."""
        out, wrong = [], []
        for x0, y0 in self.boxes:
            lines = [q for q in self.inner if all(x0 - NEAR < x < x0 + 12 + NEAR and y0 - NEAR < y < y0 + 12 + NEAR for x, y in q) and x0 + NEAR < sum(x for x, _ in q) / len(q) < x0 + 12 - NEAR]
            marks = [q for q in self.solid if x0 - NEAR < sum(x for x, _ in q) / len(q) < x0 + 12]
            sets = []
            for q in lines:
                hit = [s for s in sets if any(off(p, a, b) < NEAR for r in s for p in (q[0], q[-1]) for a, b in zip(r, r[1:])) or any(off(p, a, b) < NEAR for r in s for p in (r[0], r[-1]) for a, b in zip(q, q[1:]))]
                sets = [s for s in sets if s not in hit] + [[q, *(r for s in hit for r in s)]]
            joined = {}
            for s in sets:
                ports = {(round(x - x0, 1), "top" if abs(y - y0) < NEAR else "foot") for q in s for x, y in (q[0], q[-1]) if min(abs(y - y0), abs(y - y0 - 12)) < NEAR}
                heads = [_way(m)[0] for m in marks if len(m) == 3 and any(math.dist(_way(m)[0], p) < NEAR for q in s for p in q)]
                for p in ports:
                    joined[p] = (ports - {p}, [(round(x - x0, 1), "top" if abs(y - y0) < NEAR else "foot") for x, y in heads])
                if len(ports) == 1 and len(s) != 2 or not ports:
                    wrong.append("a line in it ends at nothing")
                if len(ports) > 1 and len(s) == 1 and len(heads) != 1:
                    wrong.append("a line in it has no arrowhead")
            out.append(joined)
        return out, wrong

    def _box(self):
        boxes = [q for q in self.lines if is_box(q)]
        if len(boxes) != 1:
            return None
        q, rest = boxes[0], [r for r in self.lines if not is_box(r)]
        x0, x1, y0, y1 = min(x for x, _ in q), max(x for x, _ in q), min(y for _, y in q), max(y for _, y in q)
        wide, high, mid = x1 - x0, y1 - y0, ((x0 + x1) / 2, (y0 + y1) / 2)
        self.where = self.box if abs(wide - 8) < NEAR else (x0, y0, x1, y1)
        if wide > 25 and self._counts(rings=0, dashed=0, solid=0):
            return self._cylinder(rest, x0, x1, y0, y1)
        if abs(wide - 7) < NEAR and abs(high - 6) < NEAR and self._counts(2, 0, 0, 0):
            r = rest[0]
            return "coil" if len(r) == 2 and {round(p[1], 2) for p in r} == {round(y0, 2), round(y1, 2)} and abs(r[0][0] - r[1][0]) > 1 else None
        if abs(wide - 7) < NEAR and abs(high - 7) < NEAR and self._counts(4, 1, 0, 0):
            if not self._seat(rest):
                return None
            self.at["pilot"] = None
            return "pilot_check"
        if abs(wide - 8) < NEAR and abs(high - 8) < NEAR and self._counts(6, 0, 1, 2):
            return self._pressure(rest, (x0, y0, x1, y1), mid)
        return None

    def _cylinder(self, rest, x0, x1, y0, y1):
        ups = sorted(q[0][0] for q in rest if len(q) == 2 and abs(q[0][0] - q[1][0]) < NEAR and abs(_tall(q) - (y1 - y0)) < NEAR)
        rods = [q for q in rest if len(q) == 2 and abs(q[0][1] - q[1][1]) < NEAR]
        springs = [q for q in rest if len(q) > 6]
        if len(ups) != 2 or len(rods) != 2 or len(rest) != 5 + len(springs) or len(springs) > 1:
            return None
        end = max((p[0] for q in rods for p in q), key=lambda x: abs(x - (x0 + x1) / 2))
        if x0 < end < x1:
            return None
        self.rod, self.piston, self.sprung, self.foot = end, ups, bool(springs), y1
        if springs and not min(x for x, _ in springs[0]) > ups[1] - NEAR:  # it must push the piston back
            return None
        return "cylinder"

    def _pressure(self, rest, box, mid):
        """A relief valve (closed at rest: its arrow stands beside its ports) or a regulator (open: the arrow joins them)."""
        springs = [q for q in rest if len(q) > 6]
        lines = [q for q in rest if len(q) == 2]
        inside = [q for q in lines if all(box[0] - NEAR < x < box[2] + NEAR and box[1] - NEAR < y < box[3] + NEAR for x, y in q)]
        stubs = [q for q in lines if q not in inside and min(math.dist(p, (max(box[0], min(p[0], box[2])), max(box[1], min(p[1], box[3])))) for p in q) < NEAR
                 and any(min(abs(p[0] - mid[0]), abs(p[1] - mid[1])) < NEAR for p in q) and min(abs(q[0][0] - q[1][0]), abs(q[0][1] - q[1][1])) < NEAR]
        if len(springs) != 1 or len(inside) != 1 or len(stubs) != 2:
            return None
        ends = [max(q, key=lambda p: math.dist(p, mid)) for q in stubs]
        tip = next((_way(m)[0] for m in self.solid if any(math.dist(_way(m)[0], p) < NEAR for p in inside[0])), None)
        if tip is None:
            return None
        pilot, corners = (self.dashed[0][0], self.dashed[0][-1]), [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
        taps = [e for e, q in zip(ends, stubs) if any(off(p, *q) < NEAR for p in pilot)]  # where the pressure is taken that moves it
        if len(taps) != 1 or not any(off(p, corners[k - 1], corners[k]) < NEAR for p in pilot for k in range(4)):
            return None
        ends.sort(key=lambda p: math.dist(p, tip))
        self.at = {"in": ends[1], "out": ends[0]}
        shut = all(min(math.dist(p, r) for q in stubs for r in q) > 1 for p in inside[0])
        if shut and taps[0] == ends[1]:
            return "relief"
        return "regulator" if not shut and taps[0] == ends[0] else None

    def _seat(self, rest):
        """A ball and its seat: flow gets past only when it pushes the ball off the seat, from its apex."""
        x, y, r = self.rings[0]
        seats = [q for q in rest if len(q) == 3]
        stubs = [q for q in rest if len(q) == 2]
        if len(seats) != 1 or len(stubs) != 2 or not 1 < r < 1.6:
            return False
        a, apex, b = seats[0]
        if any(abs(off((x, y), p, apex) - r) > 0.05 for p in (a, b)):
            return False
        far = [max(q, key=lambda p: math.dist(p, (x, y))) for q in stubs]
        if any(abs(p[0] - x) > NEAR for p in far):
            return False
        far.sort(key=lambda p: math.dist(p, apex))
        self.at = {"in": far[0], "out": far[1]}
        return (far[0][1] - y) * (apex[1] - y) > 0 > (far[1][1] - y) * (apex[1] - y)

    def _closed_shapes(self):
        shapes = [q for q in self.lines if _closed(q) and not is_box(q)]
        rest = [q for q in self.lines if not _closed(q)]
        three = [q for q in shapes if len(q) == 4]
        if any(is_box(q) for q in self.lines) or self.rings:
            return None
        filled = [q for q in self.solid if len(q) == 3]
        two = filled if self._counts(0, 0, 0, 2) else [q[:3] for q in three] if self._counts(2, 0, 0, 0) and len(three) == 2 else []
        if two:  # a stop cock: filled when it is closed
            (t0, f0), (t1, f1) = sorted(map(_tip, two), key=lambda v: v[1][1])
            if math.dist(t0, t1) > NEAR:
                return None
            self.at, self.open = {"in": f0, "out": f1}, not filled
            return "shutoff"
        if self._counts(1, 0, 0, 0) and three:
            tip, foot = _tip(three[0])
            if abs(tip[0] - foot[0]) < NEAR:
                self.at = {"in": foot}
                return "exhaust" if tip[1] > foot[1] else None
            self.at = {"out": tip}
            return "source" if tip[0] > foot[0] else None
        if len(shapes) == 2 and len(three) == 1 and self._counts(3, 0, 0, 0) and len(rest) == 1:
            body = next(q for q in shapes if len(q) > 8)
            self.at = {"in": max(body, key=lambda p: p[1])}
            low = [p for p in body if abs(p[1] - self.at["in"][1]) < NEAR]
            self.at["in"] = (sum(p[0] for p in low) / len(low), low[0][1])
            return "accumulator" if max(y for _, y in three[0]) < rest[0][0][1] < self.at["in"][1] else None  # the gas above, the oil below
        if len(shapes) == 1 and len(shapes[0]) == 5:
            return self._diamond(shapes[0][:4], rest)
        return None

    def _diamond(self, q, rest):
        left, right, top, foot = min(q), max(q), min(q, key=lambda p: p[1]), max(q, key=lambda p: p[1])
        self.corners = {"left": left, "right": right, "top": top, "foot": foot}
        across = lambda r, a, b: {tuple(p) for p in r} == {a, b}  # noqa: E731
        if len(self.dashed) == 1 and not self.solid:
            level = across(self.dashed[0], left, right)
            self.at = {"in": top, "out": foot} if level else {"in": left, "out": right}
            trap = len(rest) == 1 and abs(rest[0][0][1] - rest[0][1][1]) < NEAR and rest[0][0][1] > left[1] + 1
            return "filter" if level and not rest or not level and trap and self.dashed[0][0] == top else None
        if len(self.solid) == 2 and not self.dashed and len(rest) == 3 and any(across(r, top, foot) for r in rest):
            self.at = {"in": top, "out": foot}
            return "cooler" if {tuple(_way(m)[0]) for m in self.solid} == {left, right} else None
        if self._counts(2, 0, 0, 0) and len(rest) == 1 and top in rest[0] and abs(rest[0][0][0] - rest[0][1][0]) < NEAR and _tall(rest[0]) < 4:
            self.at = {"in": left, "out": right}
            return "lubricator"
        return None

    def _ringed(self):
        if len(self.rings) != 1 or any(is_box(q) for q in self.lines) or self.dashed:
            return None
        x, y, r = self.rings[0]
        if r < 1.2:
            return "lever" if self._counts(2, 1, 0, 0) and any(min(math.dist(p, (x, y)) for p in q) < r + 0.1 for q in self.lines) else None
        if r < 1.6:
            return "check" if self._counts(3, 1, 0, 0) and self._seat(self.lines) else None
        if abs(r - 3.2) < NEAR and self._counts(1, 1, 0, 1):
            self.at = {"in": None}
            return "gauge" if any(math.dist(_way(self.solid[0])[0], p) < NEAR for p in self.lines[0]) else None
        if abs(r - 4) < NEAR and self._counts(0, 1, 0, 0):
            return "electric_motor"
        open_ = [q[:3] for q in self.lines if _closed(q)]
        three = self.solid + open_
        if abs(r - 5) > NEAR or self.solid and open_:
            return None
        self.gas = bool(open_)
        ways = [(_tip(q), _way(q)) for q in three]
        if len(ways) == 1 and len(self.lines) == 2 + len(open_):
            (tip, _), (_, (_, up)) = ways[0]
            self.at = {"in": (x, y + r), "out": (x, y - r)}
            return "pump" if abs(tip[0] - x) < NEAR and abs(tip[1] - y + r) < NEAR and up < 0 else None
        if len(ways) == 2 and len(self.lines) == len(open_):
            self.at = {"left": (x - r, y), "right": (x + r, y)}
            return "motor" if all(math.dist(tip, (x, y)) < math.dist(foot, (x, y)) and abs(tip[1] - y) < NEAR for (tip, foot), _ in ways) and {tip[0] > x for (tip, _), _ in ways} == {True, False} else None
        return None

    def _plain(self):
        if self.rings or self.dashed or any(_closed(q) for q in self.lines):
            return None
        if self._counts(1, 0, 0, 0):
            q = self.lines[0]
            if len(q) > 6:
                return "spring"
            return "switch" if len(q) == 2 and abs(q[0][0] - q[1][0]) < NEAR else None
        if self._counts(2, 0, 0, 0):
            cup, stub = max(self.lines, key=len), min(self.lines, key=len)
            if len(cup) == 4 and len(stub) == 2 and cup[0][1] < cup[1][1] and cup[3][1] < cup[2][1] and cup[0][0] < stub[1][0] < cup[2][0]:
                self.at = {"in": min(stub, key=lambda p: p[1])}
                return "tank" if cup[0][1] < max(p[1] for p in stub) < cup[1][1] else None
        if self._counts(4, 0, 0, 1):
            ups = [q for q in self.lines if len(q) == 2 and abs(q[0][0] - q[1][0]) < NEAR]
            arcs = [q for q in self.lines if len(q) > 4]
            slants = [q for q in self.lines if len(q) == 2 and abs(q[0][0] - q[1][0]) > 2]
            if len(ups) == 1 and len(arcs) == 2 and len(slants) == 1 and all(min(abs(x - ups[0][0][0]) for x, _ in q) > 0.3 for q in arcs):
                a, b = sorted(ups[0], key=lambda p: p[1])
                self.at = {"in": a, "out": b}
                return "restrictor"
        return None


class Sheet(elecdrawing.Sheet):
    symbol = Symbol

    def __init__(self, name, root):
        super().__init__(name, root)
        self.pilot = [e.getAttribute("class") == "pilot" for g in root.getElementsByTagName("g") if g.getAttribute("class") == "u3d-wire" for e in g.getElementsByTagName("path")]


def expected(kind, tag, job):
    """The size or setting that has to stand at a component."""
    s, n = job["supply"], int(tag[0]) if tag[:1].isdigit() else 0
    a = job["axes"][n - 1] if 1 <= n <= len(job["axes"]) else {}
    say = {"pump": ("pump_lpm", "l/min"), "electric_motor": ("motor_kw", "kW"), "relief": ("relief_bar", "bar"), "tank": ("tank_l", "l"), "filter": ("filter_um", "µm"),
           "accumulator": ("accumulator_l", "l"), "source": ("pressure_bar", "bar"), "regulator": ("set_bar", "bar")}.get(kind)
    if say:
        return f"{s[say[0]]:g} {say[1]}" if say[0] in s else ""
    if kind == "cylinder" and "bore_mm" in a:
        return f"{a['bore_mm']:g}/{a['rod_mm']:g} x {a['stroke_mm']:g} mm"
    if kind == "motor" and "displacement_cc" in a:
        return f"{a['displacement_cc']:g} cm³"
    return ""


class Reading:
    """A circuit's sheet as components with their ports, for fluidcheck.py."""

    def __init__(self, s, job):
        self.s, self.job, self.symbols, self.wiring, self.words, self.components = s, job, [], [], [], []
        self.air = job["medium"] == "pneumatic"
        for q in s.symbols:
            if q.kind is None:
                self.symbols.append(f"a symbol at ({q.x:.0f}, {q.y:.0f}) isn't one that this diagram may have")
        self.known = [q for q in s.symbols if q.kind]
        self.met = set()
        self._pair_throttles()
        self._name()
        self.nets = {id(q): self._ends(q) for q in self.known if q.kind not in ("valve", "coil", "spring", "lever", "electric_motor", "switch")}
        for q in self.known:
            if q.kind == "valve":
                self._valve(q)
            elif q.kind not in ("spring", "lever"):
                self._other(q)
        self._throttles()
        self._leftovers()

    def line(self, p, who, port, dashed=False):
        """The line that begins at a point."""
        got = self.s.ending(p)
        if not got:
            self.wiring.append(f"nothing is joined to port {port} of {who}")
            return None
        if any(self.s.pilot[k] != dashed for k in got):
            self.wiring.append(f"port {port} of {who} is on a {'pressure' if dashed else 'pilot'} line")
        self.met |= {(k, e) for k in got for e in (0, -1) if math.dist(self.s.wires[k][e], p) < NEAR}
        return f"line {self.s.net(got[0])}"

    def _pair_throttles(self):
        """A throttle and a check valve that stands beside it on the same two lines are one valve."""
        self.pairs = {}
        for q in (q for q in self.known if q.kind == "restrictor"):
            beside = [c for c in self.known if c.kind == "check" and abs(c.y - q.y) < 2 and abs(c.x - q.x) < 12]
            if len(beside) != 1:
                self.symbols.append(f"the throttle at ({q.x:.0f}, {q.y:.0f}) has no check valve beside it")
            else:
                self.pairs[id(q)] = beside[0]

    def _name(self):
        """Each tag to the symbol that it stands at."""
        s, free = self.s, {id(c) for c in self.pairs.values()}
        want = [q for q in self.known if q.kind not in ("spring", "lever") and id(q) not in free]
        gap = lambda w, q: math.hypot(max(q.where[0] - w.box[2], w.box[0] - q.where[2], 0), max(q.where[1] - w.box[3], w.box[1] - q.where[3], 0))  # noqa: E731
        letter = lambda q: LETTERS["throttle" if q.kind == "restrictor" else q.kind]  # noqa: E731
        pairs = sorted((gap(w, q), i, j) for i, w in enumerate(s.of_kind("tag")) for j, q in enumerate(want) if re.fullmatch(rf"\d{letter(q)}\d+", w.said) and gap(w, q) < 5.2)
        tags, taken = s.of_kind("tag"), set()
        for _, i, j in pairs:
            if i not in taken and want[j].tag is None:
                taken.add(i)
                want[j].tag, want[j].word = tags[i].said, tags[i]
        self.symbols += [f"the tag {w.said} stands at nothing it could name" for i, w in enumerate(tags) if i not in taken]
        for q in (q for q in want if q.tag):
            if min((gap(q.word, o) for o in want if o is not q), default=9) <= gap(q.word, q):
                self.symbols.append(f"the tag {q.tag} stands nearer to something else")
        spare = [q for q in want if q.kind == "tank" and q.tag is None]
        if spare and not any(q.kind == "tank" and q.tag for q in want):
            self.symbols.append("no tank has a tag")
        for q in spare:
            q.tag = "tank"
        self.symbols += [f"the {q.kind.replace('_', ' ')} at ({q.x:.0f}, {q.y:.0f}) has no tag" for q in want if q.tag is None]
        for q in want:
            q.tag = q.tag or f"{q.kind} at ({q.x:.0f}, {q.y:.0f})"
        has = [q.tag for q in want if q.tag != "tank"]
        self.symbols += [f"the tag {t} is there twice" for t in dict.fromkeys(has) if has.count(t) > 1]
        self.named = want
        notes = s.of_kind("rating")
        for q in want:
            near = [w for w in notes if q.tag != "tank" and hasattr(q, "word") and 0 < w.y - q.word.y < 4 and abs(self._edge(w, q.word)) < 0.6]
            said, right = near[0].said if near else "", expected(q.kind, q.tag, self.job) if q.tag != "tank" else ""
            if said != right:
                self.words.append(f"{q.tag} says {said or 'nothing'}, not {right or 'nothing'}")
            notes = [w for w in notes if w not in near[:1]]
        self.words += [f"{w.said!r} stands at nothing" for w in notes]

    @staticmethod
    def _edge(w, t):
        """How far two words are from lining up at the left, the right or the middle."""
        return min((w.box[0] - t.box[0], w.box[2] - t.box[2], w.x - t.x), key=abs)

    def _ends(self, q):
        out = {}
        if q.kind == "cylinder":
            at = sorted({p for w in self.s.wires for p in (w[0], w[-1]) if abs(p[1] - q.foot) < NEAR and q.where[0] < p[0] < q.where[2]})
            cap, right = sorted((x for x in (q.where[0], q.where[2])), key=lambda x: -abs(x - q.rod))[0], q.rod > q.x or q.rod > q.where[2]
            for p in at:
                behind = min(q.piston) > p[0] if right else max(q.piston) < p[0]
                out["A" if behind else "B"] = p
            if len(at) != (1 if q.sprung else 2) or "A" not in out or len(out) != len(at) or abs(cap - out["A"][0]) > 5:
                self.wiring.append(f"{q.tag} has its lines in the wrong places")
        elif q.kind == "motor":
            for side, p in q.at.items():
                word = [w for w in self.s.of_kind("port") if math.dist((w.x, w.y), p) < 3.5]
                if len(word) != 1:
                    self.words.append(f"the {side} port of {q.tag} has no name")
                out[word[0].said if word else side] = p
        elif q.kind == "gauge":
            x, y, r = q.rings[0]
            at = [p for p in ((x, y - r), (x, y + r), (x - r, y), (x + r, y)) if self.s.ending(p)]
            out["in"] = at[0] if at else (x, y + r)
        elif q.kind == "pilot_check":
            sides = [p for w in self.s.wires for p in (w[0], w[-1]) if min(abs(p[0] - q.where[0]), abs(p[0] - q.where[2])) < NEAR and q.where[1] < p[1] < q.where[3]]
            out = {**q.at, "pilot": sides[0] if sides else (q.where[2], q.y)}
        else:
            out = dict(q.at)
        return {port: self.line(p, q.tag, port, port == "pilot") for port, p in out.items()}

    def _other(self, q):
        ports, more = dict(self.nets.get(id(q), {})), {}
        if q.kind in ("restrictor",) or id(q) in {id(c) for c in self.pairs.values()}:
            return
        if q.kind == "shutoff":
            more["open"] = q.open
        if q.kind == "cylinder":
            more["acting"] = "single" if q.sprung else "double"
        if q.kind in ("motor", "source", "exhaust") and (q.gas if q.kind == "motor" else True) != self.air:
            self.symbols.append(f"{q.tag} is drawn for {'oil' if self.air else 'air'}")
        if q.kind in ("pump", "tank", "relief", "accumulator", "cooler", "electric_motor", "pilot_check") and self.air:
            self.symbols.append(f"{q.tag} has no place in a pneumatic circuit")
        self._add(q, q.kind, ports, **more)

    def _add(self, q, kind, ports, **more):
        circuit = int(q.tag[0]) if q.tag[0].isdigit() else 0
        self.components.append({"kind": kind, "tag": q.tag, "circuit": circuit, "ports": {p: n for p, n in ports.items()}, "symbol": q, **more})

    def _throttles(self):
        for q in (q for q in self.known if q.kind == "restrictor" and id(q) in self.pairs):
            c = self.nets[id(self.pairs[id(q)])]
            if set(c.values()) != set(self.nets[id(q)].values()):
                self.wiring.append(f"the check valve beside {q.tag} doesn't bypass it")
            self._add(q, "throttle", c)

    def _valve(self, q):
        """Its ports by the names at the lines that meet it, what its positions join, and what moves it."""
        s, wired = self.s, {}
        for k, (x0, y0) in enumerate(q.boxes):
            for w in s.wires:
                for p in (w[0], w[-1]):
                    if x0 + NEAR < p[0] < x0 + 12 - NEAR and min(abs(p[1] - y0), abs(p[1] - y0 - 12)) < NEAR:
                        wired.setdefault(k, {})[round(p[0] - x0, 1), "top" if abs(p[1] - y0) < NEAR else "foot"] = p
        if len(wired) != 1:
            self.wiring.append(f"the lines of {q.tag} don't all meet one of its positions")
            return
        rest, at = next(iter(wired.items()))
        names = {}
        for place, p in at.items():
            up = place[1] == "top"
            word = sorted((abs(w.x - p[0]) + abs(w.y - p[1]), w.said) for w in s.of_kind("port") if abs(w.x - p[0]) < 2.2 and 0 < (p[1] - w.y if up else w.y - p[1]) < 3.4)
            if not word:
                self.words.append(f"a port of {q.tag} has no name")
            names[place] = word[0][1] if word else f"{place}"
        kind = self.job["axes"][int(q.tag[0]) - 1]["valve"] if q.tag[0].isdigit() and 0 < int(q.tag[0]) <= len(self.job["axes"]) else "3/2"
        row = lambda side: "".join(names[p] for p in sorted(names) if p[1] == side)  # noqa: E731
        if (row("top"), row("foot")) != SETS[self.job["medium"]].get(kind) or len(q.boxes) != int(kind[-1]):
            self.symbols.append(f"{q.tag} is a valve with {len(q.boxes)} positions and ports {row('top')} over {row('foot')}, not a {kind} valve")
        places, wrong = q.positions()
        self.symbols += [f"{q.tag}: {w}" for w in dict.fromkeys(wrong)]
        boxes = []
        for box in places:
            if set(box) != set(names):
                self.symbols.append(f"{q.tag}: one of its positions doesn't show each port")
            pairs = set()
            for p, (others, heads) in box.items():
                pairs |= {tuple(sorted((names.get(p, "?"), names.get(o, "?")))) for o in others}
                if names.get(p) in ("P", "1") and p in heads:
                    self.symbols.append(f"{q.tag}: an arrow points into its supply port")
            boxes.append(sorted(pairs))
        left, right = (q.boxes[0][0], q.boxes[0][1] + 6), (q.boxes[-1][0] + 12, q.boxes[0][1] + 6)
        sides, springs = [], []
        for x, y in (left, right):
            by = [c for c in self.known if c.kind in ("coil", "spring", "lever") and min(abs(c.box[0] - x), abs(c.box[2] - x)) < NEAR and abs(c.y - y) < 6]
            coils = [c for c in by if c.kind == "coil"]
            springs.append(any(c.kind == "spring" for c in by))
            sides.append(coils[0].tag if len(coils) == 1 else "lever" if any(c.kind == "lever" for c in by) else "spring" if springs[-1] else None)
        if len(q.boxes) == 3 and not all(springs):
            self.symbols.append(f"{q.tag}: nothing brings it to its middle position")
        if len(q.boxes) == 2 and any(springs) and "spring" not in sides:
            self.symbols.append(f"{q.tag}: a valve with two positions and two coils has no spring")
        if q.tag.startswith("0") and "lever" not in sides:
            self.symbols.append(f"{q.tag}: nobody can shut it, for it has no lever")
        self._add(q, "valve", {names[p]: self.line(at[p], q.tag, names[p]) for p in names}, boxes=boxes, rest=rest, left=sides[0], right=sides[1])

    def _leftovers(self):
        """Lines that end at nothing."""
        s = self.s
        ends = {(k, e): s.wires[k][e] for k in range(len(s.wires)) for e in (0, -1)}
        for (k, e), p in ends.items():
            if (k, e) not in self.met and len(s.through(p)) < 2:
                self.wiring.append(f"a line ends at nothing at ({p[0]:.0f}, {p[1]:.0f})")
        joined = [q for q in self.known if q.kind in ("coil", "spring", "lever")]
        valves = [q for q in self.known if q.kind == "valve"]
        for q in joined:
            if not any(min(abs(q.box[0] - v.boxes[-1][0] - 12), abs(q.box[2] - v.boxes[0][0])) < NEAR and abs(q.y - v.boxes[0][1] - 6) < 6 for v in valves):
                self.symbols.append(f"the {q.kind} at ({q.x:.0f}, {q.y:.0f}) moves no valve")


def _what_stands(r, job):
    """Motors, names and limit switches."""
    out, s = [], r.s
    for q in (q for q in r.known if q.kind == "electric_motor"):
        said = [w.said for w in s.of_kind("inside") if math.dist((w.x, w.y), (q.x, q.y)) < q.rings[0][2]]
        if said != ["M"]:
            out.append(f"{q.tag} says {' '.join(said) or 'nothing'} inside, not M")
    if job["medium"] == "hydraulic" and sum(q.kind == "electric_motor" for q in r.known) != 1:
        out.append("the pump has no motor")
    names = s.of_kind("name")
    for q in (q for q in r.known if q.kind == "source"):
        said = [w for w in names if abs(w.box[0] - q.box[0]) < 1 and 0 < w.y - q.y < 8]
        if [w.said for w in said] != [job["supply"].get("from")]:
            out.append(f"{q.tag} says {' '.join(w.said for w in said) or 'nothing'}, not {job['supply'].get('from')}")
        names = [w for w in names if w not in said]
    for n, a in enumerate(job["axes"], 1):
        act = next((q for q in r.named if q.kind in ("cylinder", "motor") and q.tag == f"{n}A1"), None)
        if act is None:
            out.append(f"there is no {n}A1 for {a['name']}")
            continue
        if (act.kind == "motor") != (a["kind"] == "motor") or act.kind == "cylinder" and act.sprung != (a["kind"] == "single"):
            out.append(f"{act.tag} isn't drawn as a {a['kind']}" + ("" if a["kind"] == "motor" else "-acting cylinder"))
        said = [w for w in names if abs(w.box[0] - act.where[0]) < 1 and 0 < act.where[1] - w.box[3] < 10]
        if [w.said for w in said] != [a["name"]]:
            out.append(f"{act.tag} says {' '.join(w.said for w in said) or 'nothing'}, not {a['name']}")
        names = [w for w in names if w not in said]
        marks = sorted((q.x, q.tag) for q in r.named if q.kind == "switch" and q.tag.startswith(f"{n}S"))
        asked = [w for w in ("retracted", "extended") if w in a.get("switches", ())]
        where = ["retracted" if abs(x - act.rod) < 1 else "extended" for x, _ in marks] if act.kind == "cylinder" else []
        if where != asked or [t for _, t in marks] != [f"{n}S{k}" for k in range(1, len(asked) + 1)]:
            out.append(f"{act.tag} has limit switches {', '.join(f'{t} {w}' for (_, t), w in zip(marks, where)) or 'nowhere'}, not {' and '.join(asked) or 'any'}")
    return out + [f"the name {w.said} stands at nothing" for w in names]


def _size(v, unit):
    return "" if v is None else f"{v:.3g} {unit}" if v < 100 else f"{v:.0f} {unit}"


def axes_table(job):
    """What each axis can do, worked out again from the job."""
    s, out = job["supply"], []
    pa, flow = s.get("relief_bar", s.get("set_bar", 0)) * 1e5, s.get("pump_lpm", 0) / 60000 or None
    for n, a in enumerate(job["axes"], 1):
        if a["kind"] == "motor":
            turn, speed = _size(pa * a["displacement_cc"] / 1e6 / math.tau, "Nm"), _size(flow and flow * 60 / (a["displacement_cc"] / 1e6), "1/min")
            out.append([f"{n}A1", a["name"], turn, turn, speed, speed])
            continue
        cap = math.pi / 4 * (a["bore_mm"] / 1000) ** 2
        ring = cap - math.pi / 4 * (a["rod_mm"] / 1000) ** 2 if a["kind"] == "double" else None
        out.append([f"{n}A1", a["name"], _size(pa * cap / 1000, "kN"), _size(ring and pa * ring / 1000, "kN"), _size(flow and flow / cap * 1000, "mm/s"), _size(flow and ring and flow / ring * 1000, "mm/s")])
    return out


def _lists(sheets, folder, r, job):
    out, seen = [], {}
    for s in sheets:
        head, rows = elecdrawing._cells(s)
        title = next((w.said for w in s.of_kind("heading")), "")
        name = "axes" if "Name" in head else "components"
        if name not in seen:
            seen[name] = (head, [])
        seen[name][1].extend(rows)
        if not title:
            out.append(f"sheet {s.number} has no heading")
    for name in ("components", "axes"):
        head, rows = elecdrawing._read_csv(folder, name, out)
        on = seen.get(name, ([], []))
        if on[0] != head or on[1] != rows:
            out.append(f"the sheet of {name} doesn't say what {name}.csv says")
        if name == "axes":
            right = axes_table(job)
            out += [f"axes.csv says {', '.join(v or '-' for v in a)}, and the job gives {', '.join(v or '-' for v in b)}" for a, b in zip(rows, right) if a != b] + (["axes.csv doesn't have a row for each axis"] if len(rows) != len(right) else [])
            continue
        drawn = {c["tag"]: c["kind"] for c in r.components if c["tag"] != "tank"}
        listed = [v[0] for v in rows]
        out += [f"components.csv {'lacks' if t in drawn else 'has'} {t}" for t in sorted(drawn.keys() ^ set(listed))] + [f"components.csv has {t} twice" for t in sorted({t for t in listed if listed.count(t) > 1})]
        for tag, what, size in (v for v in rows if v[0] in drawn):
            kind = drawn[tag]
            if size != (right := expected(kind, tag, job)):
                out.append(f"components.csv: {tag} has the size {size or 'nothing'}, not {right or 'nothing'}")
            if not (wrong := _called(tag, kind, what, job, r)) is None:
                out.append(f"components.csv: {tag} is called {what!r}, not {wrong!r}")
    return out


def _called(tag, kind, what, job, r):
    """What the parts list should call a component when it calls it something else, or None."""
    n = int(tag[0]) if tag[0].isdigit() else 0
    a = job["axes"][n - 1] if 0 < n <= len(job["axes"]) else None
    turn = a and a["kind"] == "motor"
    if kind == "source":
        right = job["supply"]["from"]
    elif kind in ("cylinder", "motor"):
        right = a and a["name"]
    elif kind == "valve":
        right = a and f"{a['valve']} directional valve" + (f", {a['centre']} centre" if "centre" in a else "") or "Shut-off valve, vents the circuit"
    elif kind == "filter":
        right = "Filter with water trap" if job["medium"] == "pneumatic" else "Return filter"
    elif kind == "shutoff":
        right = "Accumulator shut-off" if next(c for c in r.components if c["tag"] == tag)["open"] else "Accumulator drain, closed"
    elif kind == "coil":
        out = tag.endswith("M1")
        right = a and ("Coil: " + (f"turns {a['name']} {'forward' if out else 'back'}" if turn else f"{'extend' if out else 'retract'}s {a['name']}"))
    elif kind == "switch":
        asked = [w for w in ("retracted", "extended") if a and w in a.get("switches", ())]
        k = int(tag[2:]) - 1
        right = f"Limit switch: {a['name']} {asked[k]}" if k < len(asked) else "nothing"
    elif kind == "throttle":
        move = r.moves.get(tag)
        right = "One-way throttle: " + ({"extend": "forward", "retract": "back"}.get(move, "?") if turn else f"slows it when it {move}s")
    else:
        right = CALLED.get(kind)
    return None if what == right else right


def _moves(r, job):
    """{a throttle's tag: the move that it slows}, as the drawn circuit works."""
    c, out = fluidcheck.Circuit(r.components), {}
    for n, a in enumerate(job["axes"], 1):
        act = next((q for q in c.of("cylinder", "motor") if q["circuit"] == n), None)
        if act is None or c.source is None:
            continue
        for move, coil in (("extend", f"{n}M1"), ("retract", f"{n}M2")):
            on = (coil,) if any(q["tag"] == coil for q in c.all) else ()
            A, B = act["ports"].get("A"), act["ports"].get("B")
            _, _, into, outof, _ = fluidcheck._move(c, on, *((A, B) if move == "extend" else (B, A)))
            out.update(dict.fromkeys(into + outof, move))
    return out


def check(folder, job):
    """{check: (problems, what was looked at)}."""
    sheets = [Sheet(p.name, minidom.parse(str(p)).documentElement) for p in sorted(folder.glob("drawing-*.svg"))]
    sheets.sort(key=lambda s: s.number)
    count, has = max((s.of for s in sheets), default=0), [s.number for s in sheets]
    lost = [f"sheet {n} of {count} is missing" for n in range(1, count + 1) if n not in has]
    circuits = [s for s in sheets if s.kind != "list"]
    if len(circuits) != 1 or lost:
        return {"symbols": (lost or ["there is no circuit diagram" if not circuits else "there are two circuit diagrams"], {})}
    r = Reading(circuits[0], job)
    r.moves = _moves(r, job)
    out = {"symbols": (r.symbols + _what_stands(r, job), {"components": len(r.components)}), "wiring": (r.wiring, {"lines": len({r.s.net(k) for k in range(len(r.s.wires))})}),
           "words": (r.words, {}), "behaviour": (fluidcheck.behaviour(r.components, job), {}), "lists": (_lists([s for s in sheets if s.kind == "list"], folder, r, job), {}),
           "readable": (elecdrawing.readable(sheets), {"sheets": len(sheets)})}
    return {k: (list(dict.fromkeys(p)), more) for k, (p, more) in out.items()}
