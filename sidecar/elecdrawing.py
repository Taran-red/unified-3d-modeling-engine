"""The check's own reading of an electrical diagram's sheets: what each symbol is by its lines, what each wire joins, which device a tag names and what the lists
say about it; then it operates what it read (eleccheck.py). Shares no code with elecnet.py or elecsheet.py."""
import csv
import math
import re
from xml.dom import minidom

import eleccheck

NEAR = 0.06  # mm: two ends that meet
FRAME, COLUMNS = 10.0, 10
SMALLEST = 1.3  # mm: a word's size
WIDTHS = {**dict.fromkeys(" .,:;/|'!", 0.28), **dict.fromkeys("iljI", 0.25), **dict.fromkeys("-()frt", 0.33), **dict.fromkeys("mwMW", 0.85), **dict.fromkeys("ABCDEFGHJKLNOPQRSTUVXYZ&", 0.69), "~": 0.58, "²": 0.33}


def width(said, size, bold=False):
    return sum(WIDTHS.get(c, 0.55) for c in said) * size * (1.06 if bold else 1)


class Word:
    def __init__(self, t):
        style = dict((k.strip(), v.strip()) for k, _, v in (p.partition(":") for p in t.getAttribute("style").split(";")) if v)
        self.said = "".join(c.data for c in t.childNodes)
        self.size = float(style.get("font-size", "2.5px").rstrip("px"))
        self.kind, self.bold = t.getAttribute("class"), style.get("font-weight") == "bold"
        self.x, self.y = float(t.getAttribute("x")), float(t.getAttribute("y")) - 0.36 * self.size
        long = width(self.said, self.size, self.bold)
        left = self.x - long * {"start": 0, "middle": 0.5, "end": 1}[style.get("text-anchor", "start")]
        self.box = (left, self.y - 0.36 * self.size, left + long, self.y + 0.36 * self.size)


class Symbol:
    """One group of lines. kind: what it is; ends: where wires meet it."""

    def __init__(self, g):
        self.lines, self.rings, self.dashed, self.solid = [], [], [], []
        for e in g.childNodes:
            if e.nodeName == "circle":
                self.rings.append(tuple(float(e.getAttribute(k)) for k in ("cx", "cy", "r")))
            elif e.nodeName == "path":
                {"link": self.dashed, "solid": self.solid}.get(e.getAttribute("class"), self.lines).append(points(e))
        pts = [p for q in (self.lines, self.dashed, self.solid) for line in q for p in line] + [(x + a * r, y + b * r) for x, y, r in self.rings for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        self.box = (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts))
        self.x, self.y = (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2
        self.ends, self.tag, self.pins, self.notes = [], None, [], []
        self.kind = self._what()

    def _what(self):
        lines, rings, only = self.lines, self.rings, sum(map(bool, (self.lines, self.rings, self.dashed, self.solid))) == 1
        if self.solid:
            q = self.solid[0]
            tip = max(q, key=lambda p: p[1])
            base = [p for p in q if p[1] < tip[1] - 1]
            if not only or len(self.solid) != 1 or len(base) < 2:
                return None
            self.ends = [(sum(p[0] for p in base[:2]) / 2, base[0][1])]
            return "arrow"
        if rings and only:
            if len(rings) == 1:
                return "terminal" if rings[0][2] < 1.2 else "motor" if rings[0][2] > 5 else None
            (x0, y0, r0), (x1, y1, r1) = sorted(rings, key=lambda r: r[1]) if len(rings) == 2 else [(0, 0, 0), (9, 9, 0)]
            if abs(x0 - x1) < NEAR and abs(r0 - r1) < NEAR and r0 < y1 - y0 < 2 * r0:
                self.ends = [(x0, y0 - r0), (x1, y1 + r1)]
                return "transformer"
            return None
        if self.dashed and only:
            return "yoke" if len(self.dashed) == 1 and flat(self.dashed[0]) else None
        boxes = [q for q in lines if is_box(q)]
        if len(lines) == 1:
            if boxes:
                return "box"
            if len(lines[0]) == 2:
                (ax, ay), (bx, by) = lines[0]
                return "bar" if abs(ay - by) < NEAR else "slash" if abs(ax - bx) > 1 and math.dist(*lines[0]) < 5 else None
        if len(lines) == 2 and len(boxes) == 1 and diagonal(lines, boxes[0]):
            x = (boxes[0][0][0] + boxes[0][1][0]) / 2
            self.ends = [(x, self.box[1]), (x, self.box[3])]
            return "power_supply"
        top = [p for q in lines for p in (q[0], q[-1]) if abs(p[1] - self.box[1]) < NEAR]
        low = [p for q in lines for p in (q[0], q[-1]) if abs(p[1] - self.box[3]) < NEAR]
        self.ends = sorted(set(top)) + sorted(set(low))
        if len(top) == len(low) == 2:
            return self._supply(boxes)
        if len(top) != 1 or len(low) != 1 or abs(top[0][0] - low[0][0]) > NEAR or abs(low[0][1] - top[0][1] - 12) > NEAR:
            return None
        self.x, self.y = top[0][0], (top[0][1] + low[0][1]) / 2
        return self._between(boxes)

    def _supply(self, boxes):
        if len(boxes) == 1 and diagonal(self.lines, boxes[0]) and len(self.lines) == 6:
            return "power_supply"
        humps = [q for q in self.lines if len(q) > 12]
        core = [q for q in self.lines if len(q) == 2 and flat(q)]
        return "transformer" if len(humps) == 2 and len(core) == 1 and len(self.lines) == 3 else None

    def _between(self, boxes):
        """A symbol with one end above and one below."""
        rel = [[(x - self.x, y - self.y) for x, y in q] for q in self.lines]
        rings = [(x - self.x, y - self.y, r) for x, y, r in self.rings]
        sizes = sorted(((max(x for x, _ in q) - min(x for x, _ in q)), max(y for _, y in q) - min(y for _, y in q)) for q in boxes)
        if boxes:
            if len(boxes) == 1 and sizes[0][0] < 3 and len(rel) == 2 and any(len(q) == 2 and abs(q[0][1] - q[1][1]) > 11.9 for q in rel):
                return "fuse"
            if sizes[-1][0] < 9 or any(rings):
                return None
            return "coil" if len(boxes) == 1 and len(rel) == 3 else "timer" if len(boxes) == 2 and len(rel) == 6 and all(diagonal(self.lines, b) for b in boxes if width_of(b) < 4) else None
        slant = [q for q in rel if len(q) == 2 and abs(q[0][0] - q[1][0]) > 0.5 and abs(q[0][1] - q[1][1]) > 0.5]
        if len(rings) == 1 and rings[0][2] > 2.5:
            return "lamp" if len(slant) == 2 and slope(slant[0]) * slope(slant[1]) < 0 and len(rel) == 4 else None
        if len(rings) == 2 and len(rel) == 3 and not slant:
            return "link"
        if len(rel) == 1:
            return "heater" if len(rel[0]) == 6 and all(abs(a[0] - b[0]) < NEAR or abs(a[1] - b[1]) < NEAR for a, b in zip(rel[0], rel[0][1:])) and not rings else None
        foot = next((q for q in rel if any(abs(p[1] - 6) < NEAR for p in (q[0], q[-1]))), None)
        head = next((q for q in rel if any(abs(p[1] + 6) < NEAR for p in (q[0], q[-1]))), None)
        if foot is None or head is None or foot is head or len(foot) != 3:
            return None
        tip = foot[-1] if abs(foot[0][1] - 6) < NEAR else foot[0]
        seat = head[-1] if len(head) == 3 else None
        if seat and flat(head[1:]):
            at = tip[0] * (3 - seat[1]) / (3 - tip[1])  # where the blade passes the seat's height
            if not (tip[1] < seat[1] and 0.5 < at <= seat[0] + NEAR):
                return None
            shut = True
        elif len(head) == 2 and tip[0] < -1.5:
            shut = False
        else:
            return None
        return self._drive(shut, [q for q in rel if q is not foot and q is not head], rings)

    def _drive(self, shut, rest, rings):
        """What moves a contact, or what it can break."""
        joined = any(flat(q) and min(q[0][0], q[1][0]) - self.x < -4 and max(q[0][0], q[1][0]) - self.x > -2 for q in self.dashed)
        if not rest and not rings and not self.dashed:
            return "nc" if shut else "no"
        curved = [q for q in rest if len(q) > 5]
        plain = [q for q in rest if len(q) <= 5]
        if rings:
            bar = len(plain) == 1 and len(rest) == 1 and flat(plain[0]) and abs(plain[0][0][1] + 3) < NEAR
            return "switch" if bar and len(rings) == 1 and rings[0][1] > -3 and not shut and not self.dashed else None
        if not curved and len(plain) == 2 and not self.dashed and all(len(q) == 2 for q in plain) and slope(plain[0]) * slope(plain[1]) < 0 and all(abs(q[0][1] + q[1][1] + 6) < NEAR for q in plain):
            return "breaker" if not shut else None
        if len(curved) == 1:
            q = curved[0]
            apex, ends = min(x for x, _ in q), (q[0], q[-1])
            if not plain and not self.dashed and all(abs(p[0]) < NEAR for p in ends) and -1.5 < apex < -0.5 and max(y for _, y in q) < -2.9:
                return "contactor" if not shut else None
            if not plain and joined and math.dist(*ends) < NEAR:
                return "estop" if shut else None
            if len(plain) == 2 and not self.dashed and all(len(p) == 2 and flat(p) for p in plain) and apex < min(p[0] for p in ends) - 0.3:  # slow to the right: when it is operated
                return "nc_delay" if shut else "no_delay"
            return None
        if len(plain) == 1 and len(plain[0]) == 4 and joined and max(plain[0][1][0], plain[0][2][0]) < min(plain[0][0][0], plain[0][3][0]):
            return "button_nc" if shut else "button_no"
        return None


def points(e):
    return [(float(a), float(b)) for a, b in re.findall(r"(-?[\d.]+),(-?[\d.]+)", e.getAttribute("d"))]


def flat(q):
    return abs(q[0][1] - q[-1][1]) < NEAR and abs(q[0][0] - q[-1][0]) > NEAR


def slope(q):
    return (q[1][1] - q[0][1]) * (q[1][0] - q[0][0])


def is_box(q):
    return len(q) == 5 and math.dist(q[0], q[4]) < NEAR and all(min(abs(a[0] - b[0]), abs(a[1] - b[1])) < NEAR for a, b in zip(q, q[1:]))


def width_of(q):
    return max(x for x, _ in q) - min(x for x, _ in q)


def diagonal(lines, box):
    """Does a line run from corner to corner of this box?"""
    return any(len(q) == 2 and abs(slope(q)) > 1 and all(any(math.dist(p, c) < NEAR for c in box) for p in q) for q in lines)


def off(p, a, b):
    """How far a point is from a piece of wire."""
    long = math.dist(a, b)
    t = max(0, min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / (long * long))) if long else 0
    return math.dist(p, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))


class Sheet:
    symbol = Symbol

    def __init__(self, name, root):
        self.name, self.root, self.found = name, root, []
        groups = {}
        for g in (g for g in root.childNodes if g.nodeName == "g"):
            groups.setdefault(g.getAttribute("class"), []).append(g)
        paths = [e for g in groups.get("u3d-wire", ()) for e in g.childNodes]
        self.wires = [points(e) for e in paths if e.nodeName == "path"]
        self.heavy = [e.getAttribute("class") == "power" for e in paths if e.nodeName == "path"]
        self.dots = [(float(e.getAttribute("cx")), float(e.getAttribute("cy"))) for e in paths if e.nodeName == "circle"]
        self.symbols = [self.symbol(g) for g in groups.get("u3d-electrical", ()) if g.childNodes]
        self.words = [Word(t) for g in groups.get("u3d-electrical-words", ()) for t in g.getElementsByTagName("text")]
        self.rules = [points(e) for g in groups.get("u3d-list", ()) for e in g.getElementsByTagName("path")]
        fields = {t.getAttribute("data-field"): "".join(c.data for c in t.childNodes) for g in groups.get("u3d-title", ()) for t in g.getElementsByTagName("text") if t.getAttribute("data-field")}
        self.fields, m = fields, re.fullmatch(r"(\d+) of (\d+)", fields.get("sheet", ""))
        self.number, self.of = (int(m[1]), int(m[2])) if m else (0, 0)
        self.kind = "list" if self.rules else "single-line" if any(w.kind == "panel" for w in self.words) or any(s.kind == "slash" for s in self.symbols) else "circuit"
        self.up = list(range(len(self.wires)))
        self._join()

    def say(self, what):
        self.found.append(f"sheet {self.number}: {what}")

    def of_kind(self, kind):
        return [w for w in self.words if w.kind == kind]

    def place(self, x):
        return f"/{self.number}.{1 + min(COLUMNS - 1, int((x - FRAME) / ((float(self.root.getAttribute('viewBox').split()[2]) - 2 * FRAME) / COLUMNS)))}"

    def net(self, k):
        while self.up[k] != k:
            k = self.up[k]
        return k

    def through(self, p, near=NEAR):
        """The wires on which a point lies."""
        return [k for k, q in enumerate(self.wires) if any(off(p, a, b) < near for a, b in zip(q, q[1:]))]

    def ending(self, p, near=NEAR):
        return [k for k, q in enumerate(self.wires) if math.dist(p, q[0]) < near or math.dist(p, q[-1]) < near]

    def _join(self):
        """Wires are joined where one goes on from another's end, and at dots; not where they merely cross."""
        dotted, seen = set(), set()
        for p in [q for w in self.wires for q in (w[0], w[-1])] + self.dots:
            key = (round(p[0], 2), round(p[1], 2))
            if key in seen:
                continue
            seen.add(key)
            on, ways = self.through(p), set()
            for k in on:
                for a, b in zip(self.wires[k], self.wires[k][1:]):
                    if off(p, a, b) < NEAR:
                        ways |= {(round((q[0] - p[0]) / math.dist(p, q)), round((q[1] - p[1]) / math.dist(p, q))) for q in (a, b) if math.dist(p, q) > NEAR}
            dot = any(math.dist(p, d) < NEAR for d in self.dots)
            if dot:
                dotted.add(key)
                if len(ways) < 3:
                    self.say(f"a dot at {key} where no wires meet")
            elif len(ways) > 2:
                self.say(f"wires meet at {key} without a dot")
            for k in on[1:]:
                self.up[self.net(k)] = self.net(on[0])
        for i, q in enumerate(self.wires):
            for a, b in zip(q, q[1:]):
                if min(abs(a[0] - b[0]), abs(a[1] - b[1])) > NEAR:
                    self.say(f"a wire runs at a slant at {a}")
                for j in range(i):
                    if self.net(i) != self.net(j) and any(_overlap(a, b, c, d) > 0.5 for c, d in zip(self.wires[j], self.wires[j][1:])):
                        self.say(f"two wires lie on each other at {a}")

    def beside(self, w):
        """The wire that a number stands at: right of an upright one, or above a level one."""
        best = (9, None)
        for k, q in enumerate(self.wires):
            for a, b in zip(q, q[1:]):
                lo, hi = (min(a[0], b[0]), min(a[1], b[1])), (max(a[0], b[0]), max(a[1], b[1]))
                if hi[0] - lo[0] < NEAR:
                    d, room = w.box[0] - lo[0], max(lo[1] - w.y, w.y - hi[1], 0)
                else:
                    d, room = lo[1] - w.y, max(lo[0] - w.box[0], w.box[0] - hi[0], 0)
                if 0 < d < 2.4 and room < 1.8:
                    best = min(best, (d + room, k))
        return best[1]


def _overlap(a, b, c, d):
    for u, v in ((0, 1), (1, 0)):
        if abs(a[u] - b[u]) < NEAR and abs(c[u] - d[u]) < NEAR and abs(a[u] - c[u]) < NEAR:
            return min(max(a[v], b[v]), max(c[v], d[v])) - max(min(a[v], b[v]), min(c[v], d[v]))
    return 0


# ---- the circuits

CONTACTS = ("no", "nc", "no_delay", "nc_delay")
TWO_ENDS = ("no", "nc", "no_delay", "nc_delay", "button_no", "button_nc", "estop", "contactor", "breaker", "switch", "heater", "coil", "timer", "lamp", "fuse", "link")


class Circuits:
    """Every device and wire of all circuit sheets together."""

    def __init__(self, sheets, job):
        self.job, self.sheets, self.found = job, [s for s in sheets if s.kind == "circuit"], []
        self.kinds, self.at, self.where, self.places = [], {}, {}, {}  # places: {(tag, kind or pins): where it stands}
        self.node, self.nodes, self.numbers, self.rails, self.beyond, self.devices, self.arrows = {}, {}, {}, {}, {}, [], []
        for s in self.sheets:
            self._sheet(s)
        self._numbers()
        for s in self.sheets:
            self.found += s.found
            s.found = []

    def _put(self, s, point, k):
        """This terminal or pin is on this wire's net."""
        node = (s.number, s.net(k))
        self.nodes.setdefault(node, set()).add(point)
        return node

    def _sheet(self, s):
        loose = {(k, e) for k in range(len(s.wires)) for e in (0, -1)}

        def meet(p, what, near=NEAR):
            """The wires that end at this place."""
            got = s.ending(p, near)
            loose.difference_update((k, e) for k in got for e in (0, -1) if math.dist(p, s.wires[k][e]) < near)
            if not got:
                s.say(f"{what} meets no wire")
            return got
        for q in s.symbols:
            if q.kind is None:
                s.say(f"an unknown symbol at ({q.x:.0f}, {q.y:.0f})")
        self._name(s)
        self._terminals(s, loose)
        for q in (q for q in s.symbols if q.kind in (*TWO_ENDS, "transformer", "power_supply")):
            name = q.tag or f"the {q.kind} at ({q.x:.0f}, {q.y:.0f})"
            for x, y in q.ends:
                pins = [w for w in s.of_kind("pin") if 0 < w.box[0] - x < 1.6 and abs(w.y - y) < 1.8]
                pin = pins[0].said if len(pins) == 1 else None
                if pin is None:
                    s.say(f"{name} has {len(pins) or 'no'} pin numbers at one of its ends")
                q.pins.append(pin)
                for k in meet((x, y), f"{name}:{pin}")[:1]:
                    self._pin(s, q, pin, k)
        for q in (q for q in s.symbols if q.kind in ("motor", "box") and q.tag):
            on = []
            for k, w in enumerate(s.wires):
                for e in (0, -1):
                    p = w[e]
                    if (abs(math.dist(p, (q.x, q.y)) - (q.box[2] - q.box[0]) / 2) < 0.02) if q.kind == "motor" else abs(p[1] - q.box[1]) < NEAR and q.box[0] < p[0] < q.box[2]:
                        on.append(k)
                        loose.discard((k, e))
            for k in on:
                pins = [w.said for w in s.of_kind("pin") if s.beside(w) == k]
                if len(pins) != 1:
                    s.say(f"a wire at {q.tag} has {len(pins) or 'no'} pin names")
                else:
                    q.pins.append(pins[0])
                    self._pin(s, q, pins[0], k)
            if not on:
                s.say(f"{q.tag} meets no wire")
        for q in (q for q in s.symbols if q.kind == "arrow"):
            said = [w.said for w in s.of_kind("goes") if abs(w.x - q.x) < 0.5 and 0 < w.y - q.box[3] < 4]
            for k in meet(q.ends[0], "an arrow")[:1]:
                if len(said) != 1:
                    s.say("an arrow doesn't say which wire goes on")
                else:
                    self.rails.setdefault(said[0], []).append((s, s.net(k), q.x, "arrow"))
                    self.arrows.append((s, said[0], q))

        # what is left loose: the ends of rails, and the cores of the incoming cable
        for k, e in sorted(loose):
            p = s.wires[k][e]
            if len(s.through(p)) > 1:
                continue
            rail = flat(s.wires[k]) and len(s.wires[k]) == 2
            label = next((w for w in s.of_kind("number") if rail and 0 < s.wires[k][0][1] - w.y < 3 and abs(w.box[0] - s.wires[k][0][0]) < 1.5), None)
            if label and e == 0:
                self.rails.setdefault(label.said, []).append((s, s.net(k), p[0], "rail"))
            elif not label and not any(w.said == self.job["supply"]["from"] and 0 < w.y - p[1] < 9 for w in s.of_kind("equipment")):
                s.say(f"a wire ends in nothing at ({p[0]:.0f}, {p[1]:.0f})")
        for w in s.of_kind("number"):
            k = s.beside(w)
            if k is None:
                s.say(f"the number {w.said} stands at no wire")
            else:
                self.numbers.setdefault((s.number, s.net(k)), []).append(w.said)
                self.nodes.setdefault((s.number, s.net(k)), set())
        for k in range(len(s.wires)):
            self.nodes.setdefault((s.number, s.net(k)), set())

    def _pin(self, s, q, pin, k):
        if q.kind.endswith("delay") and self.node.get((q.tag, pin)) == (s.number, s.net(k)):
            return  # a changeover contact is drawn as two that share one pin
        if (q.tag, pin) in self.node:
            s.say(f"{q.tag}:{pin} is drawn twice")
        elif q.tag and pin:
            self.node[q.tag, pin] = self._put(s, (q.tag, pin), k)

    def _name(self, s):
        """Which poles are one device, and which tag stands beside it."""
        tags, devices, taken = s.of_kind("tag"), [], set()
        poles = [q for q in s.symbols if q.kind in TWO_ENDS]
        for y in (y for y in s.symbols if y.kind in ("yoke", "box")):
            if y.kind == "yoke":
                (ax, ay), (bx, _) = sorted(y.dashed[0])
                these = [q for q in poles if abs(q.y - ay) < NEAR and ax - 0.1 < q.x - 1.5 < bx + 0.1]
            else:
                these = [q for q in poles if q.kind == "heater" and abs(q.y - y.y) < NEAR and y.box[0] < q.x < y.box[2]]
            if len({q.kind for q in these}) > 1:
                s.say(f"{' and '.join(sorted({q.kind for q in these}))} are joined at ({y.x:.0f}, {y.y:.0f})")
            if these:
                devices.append((sorted(these, key=lambda q: q.x), min(y.box[0], *(q.box[0] for q in these)), these[0].y))
                taken |= set(map(id, these))
            elif y.kind == "yoke":
                s.say(f"a dashed line at ({y.x:.0f}, {y.y:.0f}) joins nothing")
            else:
                devices.append(([y], y.box[0], y.y))
        devices += [([q], q.box[0], q.y) for q in s.symbols if id(q) not in taken and q.kind in (*TWO_ENDS, "motor", "transformer", "power_supply")]
        for w in tags:
            near = min(((d[1] - w.x, n) for n, d in enumerate(devices) if -0.5 < d[1] - w.x < 5 and abs(d[2] - w.y) < 6.5), default=None)
            if near is None:
                s.say(f"{w.said} stands beside nothing")
                continue
            these = devices[near[1]][0]
            if these[0].tag:
                s.say(f"{these[0].tag} and {w.said} name the same device")
                continue
            notes = sorted((q for q in s.words if q.kind in ("function", "ref") and abs(q.x - w.x) < 0.01 and 0 < q.y - w.y < 9), key=lambda q: q.y)
            for q in these:
                q.tag, q.notes = w.said, notes
        for these, _, _ in devices:
            q = these[0]
            if not q.tag:
                s.say(f"the {'load' if q.kind == 'box' else q.kind} at ({q.x:.0f}, {q.y:.0f}) has no tag")
                continue
            self.devices.append((s, these))

    def _terminals(self, s, loose):
        rings = [q for q in s.symbols if q.kind == "terminal"]
        strips = s.of_kind("strip")
        for q in rings:
            left = [w for w in s.of_kind("terminal") if abs(w.y - q.y) < 0.5 and -3 < w.x - q.x < 0 and ":" in w.said]
            right = [w for w in s.of_kind("terminal") if abs(w.y - q.y) < 0.5 and 0 < w.x - q.x < 2]
            strip = max((w for w in strips if abs(w.y - q.y) < 0.5 and w.x < q.x), key=lambda w: w.x, default=None)
            if len(left) == 1:
                name = tuple(left[0].said.split(":", 1))
            elif len(right) == 1 and strip:
                name = (strip.said, right[0].said)
            else:
                s.say(f"the terminal at ({q.x:.0f}, {q.y:.0f}) has no name")
                continue
            r, sides = q.rings[0][2], []
            for end in ((q.x, q.y - r), (q.x, q.y + r)):
                got = s.ending(end)
                loose.difference_update((k, e) for k in got for e in (0, -1) if math.dist(end, s.wires[k][e]) < NEAR)
                if len(got) != 1:
                    s.say(f"{name[0]}:{name[1]} has {len(got) or 'no'} wires on one side")
                sides += got[:1]
            if name in self.beyond:
                s.say(f"{name[0]}:{name[1]} is drawn twice")
            elif len(sides) == 2:
                self.beyond[name] = (self._put(s, name, sides[0]), self._put(s, name, sides[1]))

    def _numbers(self):
        """One number for each potential: a net with those behind its terminals and those its rails lead to on other sheets."""
        up = {n: n for n in self.nodes}

        def root(n):
            while up[n] != n:
                n = up[n]
            return n
        self.same = {}
        for name, ends in self.rails.items():
            nodes = [(s.number, k) for s, k, _, _ in ends]
            for s in {n[0] for n in nodes}:
                if len({n for n in nodes if n[0] == s}) > 1:
                    self.found.append(f"sheet {s}: two wires are called {name}")
            for n in nodes:
                self.same[n] = nodes[0]
                up[root(n)] = root(nodes[0])
        for a, b in self.beyond.values():
            up[root(a)] = root(b)
        said, names = {}, {}
        for n in self.nodes:
            said.setdefault(root(n), []).extend(self.numbers.get(n, []))
            names.setdefault(root(n), set()).update(self.nodes[n])
        used = {}
        for n, numbers in said.items():
            which = ", ".join(sorted(f"{t}:{p}" for t, p in names[n])[:3]) or f"sheet {n[0]}"
            if len(set(numbers)) != 1:
                self.found.append(f"the wire at {which} has {'no number' if not numbers else 'the numbers ' + ' and '.join(sorted(set(numbers)))}")
            elif numbers[0] in used:
                self.found.append(f"the number {numbers[0]} is on two wires that aren't joined, at {used[numbers[0]]} and {which}")
            else:
                used[numbers[0]] = which
        self.number = {n: (said[root(n)] or ["?"])[0] for n in self.nodes}
        self.potential = {n: root(n) for n in self.nodes}
        # what the operator needs, by potentials as they are drawn, whatever number they say
        for s, these in self.devices:
            for q in these:
                if q.kind == "yoke" or None in q.pins:
                    continue
                self.kinds.append(({"box": "load"}.get(q.kind, q.kind), q.tag, tuple(q.pins)))
                self.at |= {(q.tag, p): self.potential[self.node[q.tag, p]] for p in q.pins if (q.tag, p) in self.node}
        feed = {pin: ends for (strip, pin), ends in self.beyond.items() if strip == "-X0"}
        self.kinds.append(("supply", "-X0", tuple(feed)))
        self.at |= {("-X0", p): self.potential[a] for p, (a, _) in feed.items()}
        self.kinds = [q for q in self.kinds if all((q[1], p) in self.at for p in q[2])]

    def joined(self, node):
        """A net and those its rails lead to on other sheets."""
        return self.same.get(node, node)


# ---- what should stand on the sheets, worked out from the job alone

def expected(job):
    """{tag: (what it is, its words on the power sheet, None where it only stands on control sheets)}."""
    s, c = job["supply"], job.get("control")
    out = {"-Q0": ("switch", f"Main switch {s['main_switch_a']:g} A")}
    if c:
        out["-Q91"] = ("breaker", f"Control supply {c['breaker_a']:g} A")
        if c["source"] != "phase":
            dc = c["source"] == "power_supply"
            out["-G1" if dc else "-T1"] = (c["source"], " ".join(v for v in (f"{s['voltage_v']:g} / {c['voltage_v']:g} V{' DC' if dc else ''}", c.get("size")) if v))
            out |= {"-F91": ("fuse", f"{c['fuse_a']:g} A"), "-XE": ("link", "")}
        if c.get("emergency_stop", True):
            out["-S0"] = ("estop", "Emergency stop")
    for n, f in enumerate(job["feeders"], 1):
        out[f"-Q{n}"] = ("breaker", f"{f['breaker_a']:g} A")
        if f["kind"] == "outgoing":
            out[f"-E{n}"] = ("load", "")
            continue
        out |= {f"-M{n}": ("motor", ""), f"-F{n}": ("heater", f"{f['overload_a'][0]:g}-{f['overload_a'][1]:g} A")}
        amps = f"{f['contactor_a']:g} A"
        names = {"direct": {f"-K{n}": "Run"}, "reversing": {f"-K{n}.1": "Forward", f"-K{n}.2": "Reverse"}, "star_delta": {f"-K{n}.1": "Main", f"-K{n}.2": "Delta", f"-K{n}.3": "Star"}}[f["kind"]]
        out |= {t: ("contactor", f"{v} {amps}") for t, v in names.items()}
        if f["kind"] == "star_delta":
            out[f"-K{n}.4"] = ("timer", None)
        by_contact = isinstance(f.get("start"), dict)
        if not by_contact:
            out[f"-S{n}.1"] = ("button_nc", None)
            out |= {f"-S{n}.{k}": ("button_no", None) for k in ((2, 3) if f["kind"] == "reversing" else (2,))}
        out |= {w["tag"]: ("contact", None) for w in [*f.get("interlocks", ()), *([f["start"]] if by_contact else [])] if "tag" in w}
        out |= {f"-P{n}.{k}": ("lamp", None) for k, v in ((1, "running"), (2, "tripped")) if v in f.get("lamps", ())}
    return out


def _owner(tag, job):
    """The number of the feeder that a device belongs to, or None."""
    for n, f in enumerate(job["feeders"], 1):
        if re.fullmatch(rf"-[QKFMWSPE]{n}(\.\d)?", tag) or any(w.get("tag") == tag for w in [*f.get("interlocks", ()), f["start"] if isinstance(f.get("start"), dict) else {}]):
            return n
    return None


def _on_control(q, n, job):
    """The words beside a symbol in feeder n's control circuit."""
    f, own = job["feeders"][n - 1], _owner(q.tag, job)
    late = f"{f.get('changeover_s', 8):g} s"
    if q.kind in ("timer", "no_delay", "nc_delay"):
        return late
    if q.kind == "coil":
        return {"direct": ["Run"], "reversing": ["Forward", "Reverse"], "star_delta": ["Main", "Delta", "Star"]}[f["kind"]][int((q.tag.partition(".")[2] or "1")) - 1]
    if q.kind == "lamp":
        return "Running" if q.tag.endswith(".1") else "Tripped"
    if q.kind.startswith("button"):
        return ["Stop", "Forward" if f["kind"] == "reversing" else "Start", "Reverse"][int(q.tag.rpartition(".")[2]) - 1]
    if q.tag.startswith("-F"):
        return "Overload"
    if q.tag.startswith("-K"):
        return job["feeders"][own - 1]["tag"] if own and own != n else ""
    return next((w["name"] for w in [*f.get("interlocks", ()), f["start"] if isinstance(f.get("start"), dict) else {}] if w.get("tag") == q.tag), "")


def ratings(c, job):
    """Tags and what is said about them, against the job."""
    out, asked, drawn = [], expected(job), {}
    for s, these in c.devices:
        q = these[0]
        kind = {"box": "load", "coil": "contactor"}.get(q.kind, q.kind)
        said = " ".join(w.said for w in q.notes if w.kind == "function")
        want = asked.get(q.tag)
        if want is None:
            out.append(f"{q.tag} wasn't asked for")
            continue
        aux = q.kind in CONTACTS
        drawn.setdefault(q.tag, set()).add("aux" if aux and want[0] != "contact" else q.kind)
        if not aux and kind != want[0] or aux and want[0] not in ("contact", "contactor", "heater", "timer") or q.kind.endswith("delay") != (aux and want[0] == "timer"):
            out.append(f"{q.tag} is drawn as {kind.replace('_', ' ')}, not {want[0].replace('_', ' ')}")
            continue
        head = max((w for w in s.of_kind("equipment") if w.x <= q.x), key=lambda w: w.x, default=None) if q.kind in (*CONTACTS, "coil", "timer", "lamp") or q.kind.startswith("button") else None
        if head is None:
            right = want[1] or ""
        else:
            title = " ".join([head.said] + [w.said for w in s.of_kind("load") if abs(w.x - head.x) < 0.01 and 0 < w.y - head.y < 5])
            n = next((k for k, f in enumerate(job["feeders"], 1) if title == " ".join(v for v in (f["tag"], f.get("name")) if v)), None)
            if n is None:
                out.append(f"sheet {s.number}: {title} is no feeder's name")
                continue
            if q.kind not in CONTACTS and _owner(q.tag, job) != n:
                out.append(f"{q.tag} stands in the circuit of {head.said}")
                continue
            right = _on_control(q, n, job)
        if said != right:
            out.append(f"{q.tag} says {said!r}, not {right!r}")
        if want[0] == "contact":
            w = next(w for f in job["feeders"] for w in [*f.get("interlocks", ()), f["start"] if isinstance(f.get("start"), dict) else {}] if w.get("tag") == q.tag)
            if (q.kind == "no") != (w.get("contact") == "no" or "contact" not in w and any(f.get("start") == w for f in job["feeders"])):
                out.append(f"{q.tag} is drawn {'open' if q.kind == 'no' else 'closed'} at rest")
    for t, (kind, _) in asked.items():
        parts = {"contactor": {"contactor", "coil"}, "heater": {"heater"}, "contact": set()}.get(kind, {"box" if kind == "load" else kind})
        if not parts <= drawn.get(t, set()) or t not in drawn:
            out.append(f"{t} isn't drawn" + (f" with its {' and '.join(sorted(parts - drawn[t]))}" if t in drawn else ""))

    # what each motor and circuit is, and its cable
    for s, these in c.devices:
        q = these[0]
        if q.kind in ("motor", "box"):
            n = _owner(q.tag, job)
            if n:
                name = min((w for w in s.of_kind("equipment") if w.y > q.y and -14 < w.x - q.box[0] < 0), key=lambda w: q.box[0] - w.x, default=None)
                out += _load(s, name, job["feeders"][n - 1], q.tag)
    sizes = {t: r for t, r in cables(job).items() if not t.endswith(".2")}
    bars = [(s, q) for s in c.sheets for q in s.symbols if q.kind == "bar"]
    crossed = {}
    for s, q in bars:
        w = [w for w in s.of_kind("cable") if 0 < q.box[0] - w.x < 4 and abs(w.y - q.y) < 2.5]
        if len(w) != 1:
            out.append(f"sheet {s.number}: a cable has {len(w) or 'no'} names")
            continue
        said = [v.said for v in sorted(s.of_kind("cable-size"), key=lambda v: v.y) if abs(v.x - w[0].x) < 0.01 and 0 < v.y - w[0].y < 7]
        row = sizes.get(w[0].said)
        first = w[0].said not in crossed
        if row is None:
            out.append(f"there is no cable {w[0].said}")
        elif (said if first or said else None) is not None and said != [v for v in (row[2], row[4]) if v]:
            out.append(f"{w[0].said} says {', '.join(said) or 'nothing'}, not {', '.join(v for v in (row[2], row[4]) if v)}")
        nets = set()
        for k, wire in enumerate(s.wires):
            if any(abs(a[0] - b[0]) < NEAR and q.box[0] < a[0] < q.box[2] and min(a[1], b[1]) < q.y < max(a[1], b[1]) for a, b in zip(wire, wire[1:])):
                nets.add((s.number, k))
        crossed.setdefault(w[0].said, set()).update(nets)
    c.crossed = crossed
    out += [f"{t} isn't on the power sheets" for t in sizes if t not in crossed]
    c.cable_of = {}
    for t, wires in crossed.items():
        for name, (_, below) in c.beyond.items():
            s = next(s for s in c.sheets if s.number == below[0])
            if any(n == s.number and s.net(k) == below[1] for n, k in wires):
                c.cable_of[name] = t
    return out


def _load(s, name, f, what):
    if name is None:
        return [f"sheet {s.number}: {what} has no name below it"]
    said = [name.said] + [w.said for w in sorted(s.of_kind("load"), key=lambda w: w.y) if abs(w.x - name.x) < 0.01 and 0 < w.y - name.y < 9]
    right = [f["tag"], *([f["name"]] if f.get("name") else []), f"{f['power_kw']:g} kW, {f['current_a']:g} A" if f["kind"] != "outgoing" else f"Single phase, {f['phase']}" if "phase" in f else "3 phases"]
    return [] if said == right else [f"sheet {s.number}: below {what} stands {', '.join(said)!r}, not {', '.join(right)!r}"]


def cables(job):
    """{tag: [from, to, size, type, length, cores]}."""
    def row(a, b, c):
        n = c.get("runs", 1)
        return [a, b, (f"{n} x " if n > 1 else "") + f"{c['cores']} x {c['mm2']:g} mm²", c.get("type", ""), f"{c['length_m']:g} m" if "length_m" in c else "", c["cores"] * n]
    here, out = job["panel"]["tag"], {"-W0": row(job["supply"]["from"], job["panel"]["tag"], job["supply"]["cable"])}
    for n, f in enumerate(job["feeders"], 1):
        out[f"-W{n}"] = row(here, f["tag"], f["cable"])
        if f["kind"] != "outgoing" and (f.get("buttons") == "field" or isinstance(f.get("start"), dict) or any("tag" in w for w in f.get("interlocks", ()))):
            out[f"-W{n}.2"] = row(here, f["tag"], f["control_cable"])
    return out


# ---- references between the sheets

def references(c, count):
    out, places = [], {}
    for s, these in c.devices:
        q = these[0]
        places.setdefault((q.tag, "-".join(str(p) for p in q.pins) if q.kind in CONTACTS else q.kind), s.place(q.x))
    for s, these in c.devices:
        q = these[0]
        refs = [w.said for w in q.notes if w.kind == "ref"]
        to = {"contactor": "coil", "no_delay": "timer", "nc_delay": "timer"}.get(q.kind) or ({"-K": "coil", "-F": "heater"}.get(q.tag[:2]) if q.kind in CONTACTS else None)
        want = [places.get((q.tag, to), "nowhere")] if to else []
        if refs != want:
            out.append(f"sheet {s.number}: {q.tag} refers to {', '.join(refs) or 'nothing'}, not {', '.join(want) or 'nothing'}")
        if q.kind in ("coil", "timer"):
            said = [w.said for w in s.of_kind("mirror") if abs(w.x - q.x + 9) < 1 and w.y > q.y]
            right = [f"{k} {v}" for (t, k), v in places.items() if t == q.tag and re.match(r"\d+-\d+$", k)] + [f"1-6 {places[q.tag, 'contactor']}" for _ in [0] if (q.tag, "contactor") in places]
            out += [f"sheet {s.number}: the contacts below {q.tag}'s coil {'lack' if v in right else 'have'} {v}" for v in sorted(set(said) ^ set(right))]
    chains = [(name, [e for e in ends if (e[3] == "rail" and e[0].heavy[next(n for n, w in enumerate(e[0].wires) if e[0].net(n) == e[1] and flat(w) and abs(w[0][0] - e[2]) < NEAR)]) == heavy]) for name, ends in c.rails.items() for heavy in (True, False)]
    for name, ends in chains:  # the neutral may run along the power sheets and, by itself, along the control sheets
        rails = [(s, k, x) for s, k, x, what in ends if what == "rail"]
        arrows = [(s, x) for s, _, x, what in ends if what == "arrow"]
        numbers = [s.number for s, _, _ in rails]
        for s, k, x in rails:
            wire = next(w for n, w in enumerate(s.wires) if s.net(n) == k and flat(w) and abs(w[0][0] - x) < NEAR)
            (x0, y), (x1, _) = wire
            said = " ".join(w.said for w in s.of_kind("ref") if (abs(w.x - x0) < 1.5 and 0 < w.y - y < 3) or (0 < w.x - x1 < 2 and abs(w.y - y) < 0.5))
            at = numbers.index(s.number)
            want = [f"/{numbers[at - 1]}"] if at else [a.place(ax) for a, ax in arrows][:1] if s is not next((a for a, _ in arrows), None) else []
            want += [f"/{numbers[at + 1]}"] if at + 1 < len(numbers) else []
            if at == 0 and arrows and name != "3":  # both rails start where the control supply ends, one column at most apart
                want[0] = next((a.place(q.x) for a, w, q in c.arrows if w == "3"), "nowhere")
            if said.split() != want:
                out.append(f"sheet {s.number}: the wire {name} goes on to {said or 'nowhere'}, not {' '.join(want) or 'nowhere'}")
        if arrows and rails and name != "3":
            s, x = arrows[0]
            said = [w.said for w in s.of_kind("ref") if 0 < w.x - x < 5 and any(q.kind == "arrow" and 0 < w.y - q.box[3] < 4 for q in s.symbols)]
            if said != [rails[0][0].place(rails[0][2])]:
                out.append(f"sheet {s.number}: the control supply goes on to {', '.join(said) or 'nowhere'}, not {rails[0][0].place(rails[0][2])}")
        if arrows and not rails:
            out.append(f"the wire {name} goes on to no other sheet")
    return out


# ---- the single line diagram

def single_line(sheets, job):
    """Each column from the busbar down, or up for the incoming one: which symbols in which order, and what is said beside them."""
    out, c, seen = [], job.get("control"), []
    sizes = cables(job)
    said_size = lambda t: [sizes[t][2], ", ".join(v for v in sizes[t][3:5] if v)]  # noqa: E731

    def want(n, f):
        yield "breaker", f"-Q{n}", [f"{f['breaker_a']:g} A"]
        if f["kind"] != "outgoing":
            tags = {"direct": f"-K{n}", "reversing": f"-K{n}.1 .2", "star_delta": f"-K{n}.1 .2 .3"}[f["kind"]]
            yield "contactor", tags, [f"{f['contactor_a']:g} A" + {"reversing": ", reversing", "star_delta": ", star-delta"}.get(f["kind"], "")]
            yield "heater", f"-F{n}", [f"{f['overload_a'][0]:g}-{f['overload_a'][1]:g} A"]
        yield "1 core" if "phase" in f else "3 cores", f"-W{n}", [v for v in said_size(f"-W{n}") if v]
        yield "motor" if f["kind"] != "outgoing" else "arrow", None, None
    asked = {"-Q0": [("3 cores", "-W0", [v for v in said_size("-W0") if v]), ("switch", "-Q0", [f"{job['supply']['main_switch_a']:g} A"])]}
    if c:
        asked["-Q91"] = [("breaker", "-Q91", [f"{c['breaker_a']:g} A"])]
        if c["source"] != "phase":
            asked["-Q91"] += [(c["source"], "-T1" if c["source"] == "transformer" else "-G1", [c["size"]] if c.get("size") else []), ("fuse", "-F91", [f"{c['fuse_a']:g} A"])]
        asked["-Q91"].append(("arrow", None, None))
    asked |= {f"-Q{n}": list(want(n, f)) for n, f in enumerate(job["feeders"], 1)}
    for s in sheets:
        bus = next((k for k, q in enumerate(s.wires) if flat(q)), None)
        if bus is None:
            s.say("there is no busbar")
            continue
        level = s.wires[bus][0][1]
        columns = {}
        for q in s.symbols:
            if q.kind is None:
                s.say(f"an unknown symbol at ({q.x:.0f}, {q.y:.0f})")
                continue
            columns.setdefault((round(q.x, 1), q.y > level), []).append(q)
        for (x, below), these in sorted(columns.items()):
            row, k = [], 0
            these.sort(key=lambda q: q.y)
            while k < len(these):
                cores = 1
                while these[k].kind == "slash" and k + 1 < len(these) and these[k + 1].kind == "slash":
                    k, cores = k + 1, cores + 1
                q = these[k]
                k += 1
                kind = {"slash": f"{cores} core{'s' * (cores > 1)}"}.get(q.kind, q.kind)
                tag = next((w for w in s.words if w.kind in ("tag", "cable") and 2 < w.x - x < 8 and abs(w.y - q.y) < 4.5), None) if kind not in ("motor", "arrow") else None
                notes = [w.said for w in sorted(s.words, key=lambda w: w.y) if tag and w.kind in ("rating", "cable-size") and abs(w.x - tag.x) < 0.01 and 0 < w.y - tag.y < 7]
                row.append((kind, tag and tag.said, notes if tag else None))
                for p in q.ends:  # what stands in the line is wired to what is above and below it
                    if not s.ending(p):
                        s.say(f"{tag.said if tag else kind} isn't joined to the line at ({p[0]:.0f}, {p[1]:.0f})")
                if q.kind == "motor" and not s.ending((x, q.box[1])):
                    s.say(f"the motor at ({q.x:.0f}, {q.y:.0f}) isn't joined to the line")
            key = next((t for _, t, _ in row if t in asked), None)
            if key is None or key in seen:
                s.say(f"the line of {', '.join(str(t) for _, t, _ in row if t) or 'nothing'} wasn't asked for")
                continue
            seen.append(key)
            if row != asked[key]:
                wrong = next(((a, b) for a, b in zip(row, asked[key]) if a != b), (row[-1], asked[key][-1]))
                s.say(f"in the line of {key} stands {' '.join(map(str, (wrong[0][1] or '', wrong[0][0], *(wrong[0][2] or ()))))}, not {' '.join(map(str, (wrong[1][1] or '', wrong[1][0], *(wrong[1][2] or ()))))}")
            nets = {s.net(k) for q in these for p in q.ends for k in s.ending(p)}
            if s.net(bus) not in nets:
                s.say(f"{key} isn't joined to the busbar")
            foot = max((q.box[3] for q in these))
            name = min((w for w in s.of_kind("equipment") if below and foot < w.y < foot + 20 and abs(w.x - x) < 8), key=lambda w: w.y, default=None)
            n = int(key[2:]) if below and key != "-Q91" else None
            if n:
                s.found += _load(s, name, job["feeders"][n - 1], key)
        out += s.found
        s.found = []
    words = [w.said for s in sheets for w in s.words]
    voltage = f"{c['voltage_v']:g} V {'DC' if c['source'] == 'power_supply' else 'AC'}" if c else None
    u = job["supply"]
    fed = f"{u['voltage_v']:g} V {u['frequency_hz']} Hz, 3 phases{', N' if u.get('neutral') else ''}, PE"
    out += [f"the single line diagram doesn't say {v!r}" for v in (u["from"], fed, voltage, f"{job['panel']['tag']}  {job['panel']['name']}") if v and v not in words]
    return out + [f"the single line diagram lacks {t}" for t in asked if t not in seen]


# ---- the lists

def _read_csv(folder, name, out):
    file = folder / f"{name}.csv"
    if not file.is_file():
        out.append(f"there is no {name}.csv")
        return [], []
    with open(file, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.reader(f)]
    return rows[0], rows[1:]


def _cells(s):
    """The rows of a sheet's tables, left table first, each by the ruled lines round its words."""
    ups = sorted({(round(q[0][0], 2), q[0][1], q[1][1]) for q in s.rules if not flat(q)})
    levels = sorted({(round(q[0][1], 2), min(q[0][0], q[1][0]), max(q[0][0], q[1][0])) for q in s.rules if flat(q)})
    rows = {}
    for w in s.of_kind("cell"):
        left = max((x for x, a, b in ups if x < w.box[0] and a < w.y < b), default=None)
        right = min((x for x, a, b in ups if x > w.box[0] and a < w.y < b), default=None)
        top = max((y for y, a, b in levels if y < w.y and a < w.box[0] < b), default=None)
        table = next((a for y, a, b in levels if a - 0.01 < w.box[0] < b), None)
        if None in (left, right, top) or w.box[2] > right:
            s.say(f"{w.said!r} doesn't fit its cell")
            continue
        rows.setdefault((table, top), {})[left] = w.said
    heads, out = {}, []
    for (table, top), row in sorted(rows.items()):
        cols = sorted(x for x, a, b in ups if a < top + 1 < b and x >= table - 0.01 and any(abs(y - top) < 0.01 and abs(p - table) < 0.01 and x < q - 0.01 for y, p, q in levels))
        line = [row.get(x, "") for x in cols]
        if table not in heads:
            heads[table] = line
        else:
            out.append(line)
    first = next(iter(heads.values()), [])
    for line in heads.values():
        if line != first or "" in line:
            s.say(f"the headings of a table are {', '.join(w or 'nothing' for w in line)}, and of the first one {', '.join(w or 'nothing' for w in first)}")
    return first, out


def lists(sheets, folder, c, job):
    """The CSV files against the sheets that list the same, and against the circuits as they are drawn, both ways."""
    out, printed = [], {}
    for s in sheets:
        head = [w.said for w in s.of_kind("heading")]
        title, rows = _cells(s)
        name = head[0].lower() if len(head) == 1 else "?"
        if title != printed.setdefault(name, (title, []))[0]:
            s.say(f"the headings of {name} differ from those of the sheet before")
        printed[name][1].extend(rows)
        out += s.found
        s.found = []
    files = {}
    for name in ("terminals", "cables", "parts", "wires"):
        head, rows = files[name] = _read_csv(folder, name, out)
        on = printed.get(name, ([], []))
        if on[0] != head or on[1] != rows:
            diff = next(((a, b) for a, b in zip(on[1], rows) if a != b), None)
            out.append(f"{name}.csv and its sheet differ: {f'{diff[1]} and {diff[0]}' if diff else f'{len(rows)} and {len(on[1])} rows'}")
    place = lambda t: tuple(t.rpartition(":")[::2])  # noqa: E731
    feed, loads = job["supply"]["from"], {}

    # wires: each joins two places on one wire of the drawing, and together they join everything that the drawing joins
    of, joined = {}, {}
    for node, pts in c.nodes.items():
        for p in pts:
            of.setdefault(p, set()).add(c.joined(node))
    groups, bars, inside, used = {}, {"-PE": "PE", "-N": "N"}, {}, {}

    def outer(p):
        """The side of a terminal on which its cable is: below it, but above it where the wire comes back from the field."""
        above, below = c.beyond[p]
        return above if p[0] == "-X2" and any(_field(t, job) for t, _ in c.nodes[above]) and not any(_field(t, job) for t, _ in c.nodes[below]) else below

    def root(p):
        while groups.setdefault(p, p) != p:
            p = groups[p]
        return p
    for row in files["wires"][1]:
        number, a, b, cable = row[0], place(row[1]), place(row[2]), row[3]
        what = f"wires.csv: {number} from {row[1]} to {row[2]}"
        if frozenset((a, b)) in joined:
            out.append(f"{what} is listed twice")
        joined[frozenset((a, b))] = True
        if cable:
            used[cable] = used.get(cable, 0) + 1
            loads.setdefault(a if a[0] != feed else b, []).append((cable, row[2] if a[0] != feed else row[1]))
        else:
            inside.setdefault(a, []).append(row[2])
            inside.setdefault(b, []).append(row[1])
        for p in (a, b):
            if p[0] in bars:
                if bars[p[0]] != number:
                    out.append(f"{what}: the bar {p[0]} isn't {number}")
            elif p[0] == feed and cable == "-W0":
                if ("-X0", p[1]) not in (a, b) or p[1] != number:
                    out.append(f"{what} isn't a core of the supply")
            elif p not in of:
                out.append(f"{what}: {p[0]}:{p[1]} isn't on the drawing")
            elif {c.number[n] for n in of[p]} != {number}:
                out.append(f"{what}: on the drawing {p[0]}:{p[1]} has the number {' and '.join(sorted({c.number[n] for n in of[p]}))}")
        if a in of and b in of:
            if not of[a] & of[b]:
                out.append(f"{what} isn't on the drawing")
            elif cable and (a not in c.beyond or c.joined(outer(a)) not in of[b]):
                out.append(f"{what} doesn't leave by a terminal")
            groups[root((a, "out") if cable else a)] = root(b)
        elif a[0] in bars or b[0] in bars:
            groups[root(a if a in of else a[0])] = root(b if b in of else b[0])
    for p in list(groups):
        if len(p) == 2 and p[0] in bars and isinstance(p[1], str):
            groups[root(p)] = root(p[0])
    drawn = {}
    for node, pts in c.nodes.items():
        drawn.setdefault(c.joined(node), set()).update((p, "out") if p in c.beyond and outer(p) == node else p for p in pts)
    for node, pts in drawn.items():
        if len(pts) > 1 and len({root(p) for p in pts}) > 1:
            first = root(sorted(pts, key=str)[0])
            lost = [p if isinstance(p[0], str) else p[0] for p in sorted(pts, key=str) if root(p) != first]
            out.append(f"wires.csv doesn't join {lost[0][0]}:{lost[0][1]} to {c.number[node]}, as the drawing does")

    # terminals
    listed = {}
    for strip, name, number, within, cable, outside in (r for r in files["terminals"][1] if len(r) == 6):
        at, what = (strip, name), f"terminals.csv: {strip}:{name}"
        if at in listed:
            out.append(f"{what} is listed twice")
        listed[at] = True
        if at not in c.beyond:
            out.append(f"{what} isn't on the drawing")
            continue
        if c.number[c.beyond[at][0]] != number:
            out.append(f"{what} has the number {number}, and {c.number[c.beyond[at][0]]} on the drawing")
        far = [f"{t}:{p}" for t, p in c.nodes[c.beyond[at][1]] if (t, p) != at] if strip != "-X0" else [f"{feed}:{name}"]
        if strip == "-X2":
            far = [f"{t}:{p}" for t, p in c.nodes[outer(at)] if (t, p) != at]
        if [outside] != far:
            out.append(f"{what} goes to {outside}, and to {', '.join(far) or 'nothing'} on the drawing")
        n = _owner(place(outside)[0], job)
        if cable != ("-W0" if strip == "-X0" else f"-W{n}" + (".2" if strip == "-X2" else "")) or strip != "-X2" and c.cable_of.get(at) != cable:
            out.append(f"{what} isn't on the cable {cable}")
        if sorted(within.split(", ") if within else []) != sorted(inside.get(at, [])):
            out.append(f"{what} has {within or 'nothing'} inside, and {', '.join(inside.get(at, [])) or 'nothing'} by wires.csv")
        if (cable, outside) not in loads.get(at, []):
            out.append(f"{what} has no core of {cable} to {outside} in wires.csv")
    out += [f"terminals.csv lacks {a}:{b}" for a, b in c.beyond if (a, b) not in listed]

    # cables
    asked = cables(job)
    has = {r[0]: r[1:] for r in files["cables"][1]}
    out += [f"cables.csv {'lacks' if t in asked else 'has'} {t}" for t in sorted(asked.keys() ^ has.keys())]
    for t in asked.keys() & has.keys():
        a, b, size, kind, long, cores = asked[t]
        if has[t] != [a, b, size, kind, long, str(cores), str(used.get(t, 0))]:
            out.append(f"cables.csv says of {t}: {', '.join(has[t])}, not {', '.join([a, b, size, kind, long, str(cores), str(used.get(t, 0))])}")
        if used.get(t, 0) > cores:
            out.append(f"{t} has {cores} cores, and {used[t]} are used")
    return out + _parts(files["parts"][1], c, job)


def _field(tag, job):
    """Does a device of the control circuits stand outside the panel?"""
    n = _owner(tag, job)
    return bool(n) and (not tag.startswith("-") or tag.startswith("-S") and job["feeders"][n - 1].get("buttons") == "field")


def _parts(rows, c, job):
    out, has = [], {}
    for r in rows:
        if r[0] in has:
            out.append(f"parts.csv has {r[0]} twice")
        has[r[0]] = r[1:]
    poles, aux = {}, {}
    for s, these in c.devices:
        q = these[0]
        if q.kind in CONTACTS:
            aux.setdefault(q.tag, []).append("NO" if q.kind == "no" else "NC")
        poles[q.tag] = max(poles.get(q.tag, 0), len(these))
    asked = expected(job)
    out += [f"parts.csv {'lacks' if t in poles else 'has'} {t}" for t in sorted(poles.keys() ^ has.keys())]
    for t in sorted(poles.keys() & has.keys() & asked.keys()):
        kind, words = asked[t]
        n = _owner(t, job)
        f = job["feeders"][n - 1] if n else {}
        amps = re.search(r"[\d.]+ A$", words or "")
        if kind in ("switch", "breaker", "contactor"):
            more = [f"{aux[t].count(k)} {k}" for k in ("NO", "NC") if k in aux.get(t, ())] if kind == "contactor" else []
            right = f"{poles[t]}P {amps[0]}" + (", " + " + ".join(more) if more else "")
            got = has[t][1]
            if more:  # in whichever order they are counted
                got = got.partition(", ")[0] + ", " + " + ".join(sorted(got.partition(", ")[2].split(" + "), key=lambda v: "NC" in v))
        elif kind == "motor":
            right, got = f"{f['power_kw']:g} kW, {f['current_a']:g} A", has[t][1]
        elif kind == "timer":
            right, got = f"{f.get('changeover_s', 8):g} s", has[t][1]
        elif kind in ("heater", "fuse"):
            right, got = words, has[t][1]
        elif kind in ("transformer", "power_supply"):
            right, got = words, has[t][1].replace(", ", " ")
        else:
            right, got = "", has[t][1]
        if got != right:
            out.append(f"parts.csv says of {t}: {got or 'nothing'}, not {right or 'nothing'}")
        outside = "Field" if kind in ("motor", "load", "contact") or t.startswith("-S") and t != "-S0" and f.get("buttons") == "field" else "Panel"
        if has[t][3] != outside:
            out.append(f"parts.csv puts {t} in the {has[t][3].lower()}, not in the {outside.lower()}")
        if f and f["tag"] not in has[t][2]:
            out.append(f"parts.csv says that {t} is for {has[t][2]}, not {f['tag']}")
    return out


# ---- can it be read

def _hit(p, q, room=0.0):
    return min(p[2], q[2]) - max(p[0], q[0]) > room and min(p[3], q[3]) - max(p[1], q[1]) > room


def readable(sheets):
    out = []
    for s in sheets:
        wide = float(s.root.getAttribute("viewBox").split()[2])
        pieces = [(a, b, w) for w in s.wires for a, b in zip(w, w[1:])] + [(a, b, None) for q in s.symbols for line in (*q.lines, *q.dashed) for a, b in zip(line, line[1:])]
        words = sorted(s.words, key=lambda w: w.box[1])
        for i, w in enumerate(words):
            if w.size < SMALLEST:
                s.say(f"{w.said!r} is too small to read")
            if w.box[0] < FRAME or w.box[2] > wide - FRAME:
                s.say(f"{w.said!r} runs out of the frame")
            for v in words[i + 1:]:
                if v.box[1] >= w.box[3]:
                    break
                if _hit(w.box, v.box):
                    s.say(f"{w.said!r} is written over {v.said!r}")
            if w.kind != "inside" and any(_cuts(a, b, w.box) for a, b, _ in pieces):
                s.say(f"{w.said!r} is written over a line")
        solid = [q for q in s.symbols if q.kind not in ("yoke", "bar", "box", "slash", None)]
        for i, q in enumerate(solid):
            for r in solid[i + 1:]:
                if _hit(q.box, r.box, 0.1):
                    s.say(f"{q.tag or q.kind} is drawn over {r.tag or r.kind} at ({q.x:.0f}, {q.y:.0f})")
            for w in s.wires:
                if q.kind == "motor":
                    if any(off((q.x, q.y), a, b) < q.rings[0][2] - 0.4 for a, b in zip(w, w[1:])):
                        s.say(f"a wire runs through {q.tag}")
                elif any(_cuts(a, b, tuple(v + d for v, d in zip(q.box, (0.4, 0.4, -0.4, -0.4)))) for a, b in zip(w, w[1:])):
                    s.say(f"a wire runs through {q.tag or q.kind} at ({q.x:.0f}, {q.y:.0f})")
        out += s.found
        s.found = []
    return out


def _cuts(a, b, box):
    """Does a straight line enter this box?"""
    if a[0] < box[0] > b[0] or a[0] > box[2] < b[0] or a[1] < box[1] > b[1] or a[1] > box[3] < b[1]:
        return False
    t0, t1 = 0.0, 1.0
    for u in (0, 1):
        d, lo, hi = b[u] - a[u], box[u], box[u + 2]
        if abs(d) < 1e-9:
            if not lo < a[u] < hi:
                return False
            continue
        p, q = sorted(((lo - a[u]) / d, (hi - a[u]) / d))
        t0, t1 = max(t0, p), min(t1, q)
    return t1 - t0 > 1e-6


def check(folder, job):
    """{check: (problems, what was looked at)}."""
    sheets = [Sheet(p.name, minidom.parse(str(p)).documentElement) for p in sorted(folder.glob("drawing-*.svg"))]
    sheets.sort(key=lambda s: s.number)
    for s in sheets:
        for q in (q for q in s.symbols if q.kind == "motor"):
            said = [w.said for w in sorted(s.of_kind("inside"), key=lambda w: w.y) if math.dist((w.x, w.y), (q.x, q.y)) < q.rings[0][2]]
            if said != ["M", "3~"]:
                s.say(f"the motor symbol at ({q.x:.0f}, {q.y:.0f}) says {' '.join(said) or 'nothing'}, not M 3~")
    count = max((s.of for s in sheets), default=0)
    has = [s.number for s in sheets]
    lost = [f"sheet {n} of {count} is missing" for n in range(1, count + 1) if n not in has] + [f"sheet {n} is there twice" for n in sorted({n for n in has if has.count(n) > 1})] + ([] if sheets else ["there are no sheets"])
    c = Circuits(sheets, job)
    signs = [p for p in c.found if re.search("symbol|tag|name|pin|twice|beside nothing|joins nothing", p)]
    out = {"symbols": (lost + signs, {"sheets": len(sheets), "devices": len({q[0].tag for _, q in c.devices})}),
           "wiring": ([p for p in c.found if p not in signs], {"numbers": len(set(c.number.values()))}),
           "behaviour": ([], {}), "ratings": (ratings(c, job), {}), "references": (references(c, count), {}),
           "single_line": (single_line([s for s in sheets if s.kind == "single-line"], job), {})}
    out["lists"] = (lists([s for s in sheets if s.kind == "list"], folder, c, job), {})
    out["wiring"][1]["wires"] = len(_read_csv(folder, "wires", [])[1])
    out["behaviour"][0].extend(eleccheck.behaviour(c.kinds, c.at, job))
    out["readable"] = (readable(sheets), {})
    return {k: (list(dict.fromkeys(p)), more) for k, (p, more) in out.items()}
