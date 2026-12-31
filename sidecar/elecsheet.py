"""The sheets of an electrical diagram: the single line diagram, the power circuits, the control circuits and the lists, on A3. What stands on them comes from
elecnet.py; eleccheck.py reads them back without either file. Symbols as in IEC 60617, everything drawn switched off and at rest."""
import csv
import math
import sys
from datetime import date
from pathlib import Path
from xml.dom import minidom

sys.path[:0] = [str(Path(__file__).resolve().parent)]
import elecnet  # noqa: E402
import flowsheet  # noqa: E402
from flowsheet import papers, pid  # noqa: E402

W, H = papers.SIZES["A3"]
EDGE = papers.BORDER
FRAME_COLUMNS, STRIP = 10, 5.0  # the numbered columns along the top of a sheet, and how high their strip is
LEFT, RIGHT, LOW = 18.0, W - 18.0, H - EDGE - flowsheet.TITLE_H - 5  # where drawing starts and ends, mm
LETTER = 0.6  # a letter's width by its size, on the safe side
PITCH = 8.0  # between two poles
CSS = """
.u3d-wire path { fill: none; stroke: #000; stroke-width: 0.25; }
.u3d-wire path.power { stroke-width: 0.35; }
.u3d-wire path.pilot { stroke-dasharray: 1.6 0.8; }
.u3d-wire circle { fill: #000; stroke: none; }
.u3d-electrical path, .u3d-electrical circle { fill: none; stroke: #000; stroke-width: 0.35; stroke-linejoin: round; }
.u3d-electrical path.link { stroke-width: 0.18; stroke-dasharray: 1.2 0.8; }
.u3d-electrical path.solid { fill: #000; stroke: none; }
.u3d-electrical-words text, .u3d-list text { font-family: Arial, sans-serif; fill: #000; }
.u3d-electrical-words path { fill: none; stroke: #000; stroke-width: 0.18; }
.u3d-list path { fill: none; stroke: #000; stroke-width: 0.18; }
.u3d-list path.head { stroke-width: 0.5; }
""" + flowsheet.CSS[flowsheet.CSS.index(".u3d-title path {"):]
NOTE = "Drawn switched off and at rest. Lines that cross without a dot aren't joined. /3.5: sheet 3, column 5."


def _arc(cx, cy, r, a, b, n=8):
    return [(cx + r * math.cos(math.radians(a + (b - a) * k / n)), cy + r * math.sin(math.radians(a + (b - a) * k / n))) for k in range(n + 1)]


def _box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


OPEN = [[(0, -6), (0, -3)], [(0, 6), (0, 3), (-3, -3.5)]]  # a contact that is open at rest: its blade stands off to the left
SHUT = [[(0, -6), (0, -3), (2.8, -3)], [(0, 6), (0, 3), (2.6, -4)]]  # one that is closed at rest: its blade lies on the foot at the right
PUSH = [(-4.4, -1.2), (-5.2, -1.2), (-5.2, 1.2), (-4.4, 1.2)]
SLOW = [_arc(-2.4, 0, 2, 120, 240, 6)]  # what holds a delayed contact back: slow towards the arc's centre, the way it moves when it is operated
SYMBOLS = {  # what each symbol is drawn with, round its middle; its ends are at (0, -6) and (0, 6). Dashed lines, circles and filled shapes are kept apart
    "no": {"lines": OPEN}, "nc": {"lines": SHUT},
    "contactor": {"lines": [*OPEN, _arc(0, -4, 1, 90, 270)]},
    "breaker": {"lines": [*OPEN, [(-1, -4), (1, -2)], [(1, -4), (-1, -2)]]},
    "switch": {"lines": [*OPEN, [(-1.4, -3), (1.4, -3)]], "rings": [(0, -2.3, 0.7)]},
    "button_no": {"lines": [*OPEN, PUSH], "dashed": [[(-1.5, 0), (-5.2, 0)]]},
    "button_nc": {"lines": [*SHUT, PUSH], "dashed": [[(1.1, 0), (-5.2, 0)]]},
    "estop": {"lines": [*SHUT, [*_arc(-4.6, 0, 1.8, 90, 270), (-4.6, 1.8)]], "dashed": [[(1.1, 0), (-4.6, 0)]]},
    "no_delay": {"lines": [*OPEN, *SLOW, [(-1.6, -0.3), (-4.35, -0.3)], [(-1.4, 0.3), (-4.35, 0.3)]]},
    "nc_delay": {"lines": [*SHUT, *SLOW, [(1.2, -0.3), (-4.35, -0.3)], [(1.0, 0.3), (-4.35, 0.3)]]},
    "heater": {"lines": [[(0, -6), (0, -1.5), (2, -1.5), (2, 1.5), (0, 1.5), (0, 6)]]},
    "coil": {"lines": [[(0, -6), (0, -3)], [(0, 3), (0, 6)], _box(-5, -3, 5, 3)]},
    "timer": {"lines": [[(0, -6), (0, -3)], [(0, 3), (0, 6)], _box(-5, -3, 5, 3), _box(-8, -3, -5, 3), [(-8, -3), (-5, 3)], [(-8, 3), (-5, -3)]]},
    "lamp": {"lines": [[(0, -6), (0, -3)], [(0, 3), (0, 6)], [(-2.12, -2.12), (2.12, 2.12)], [(-2.12, 2.12), (2.12, -2.12)]], "rings": [(0, 0, 3)]},
    "fuse": {"lines": [[(0, -6), (0, 6)], _box(-1.3, -3.5, 1.3, 3.5)]},
    "link": {"lines": [[(0, -6), (0, -3.7)], [(0, -2.3), (0, 2.3)], [(0, 3.7), (0, 6)]], "rings": [(0, -3, 0.7), (0, 3, 0.7)]},
}
REACH = {"button_no": 6.2, "button_nc": 6.2, "estop": 7.4, "no_delay": 5.0, "nc_delay": 5.0, "coil": 6.0, "timer": 9.0, "lamp": 4.0, "heater": 4.0, "fuse": 2.4, "nc": 1.6}  # how far left of the middle its words begin


class _Page:
    def __init__(self, kind, title, number):
        self.kind, self.title, self.number = kind, title, number
        self.wires, self.drawn, self.words, self.rules, self.used = [], [], [], [], LEFT

    def wire(self, *pts, kind="control"):
        self.wires.append((kind, [(float(x), float(y)) for x, y in pts]))

    def draw(self, x, y, lines=(), rings=(), dashed=(), solid=()):
        move = lambda ps: [(x + a, y + b) for a, b in ps]  # noqa: E731
        self.drawn.append(([move(p) for p in lines], [(x + a, y + b, r) for a, b, r in rings], [move(p) for p in dashed], [move(p) for p in solid]))

    def symbol(self, kind, x, y):
        self.draw(x, y, **SYMBOLS[kind])

    def terminal(self, x, y):
        self.draw(x, y, rings=[(0, 0, 0.9)])

    def word(self, said, x, y, size=1.9, anchor="start", bold=False, cls="small"):
        """Its middle is at y."""
        if said:
            self.words.append((said, float(x), float(y), size, anchor, bold, cls))

    def column(self, x):
        return 1 + min(FRAME_COLUMNS - 1, int((x - EDGE) / ((W - 2 * EDGE) / FRAME_COLUMNS)))

    def place(self, x):
        return f"/{self.number}.{self.column(x)}"


def _fit(said, size, wide):
    return round(min(size, wide / (LETTER * max(1, len(said)))), 2)


def _wrap(said, most):
    """In two lines where one would be long."""
    if len(said) <= most or " " not in said:
        return [said] if said else []
    cuts = [k for k, c in enumerate(said) if c == " "]
    k = min(cuts, key=lambda k: max(k, len(said) - k - 1))
    return [said[:k], said[k + 1:]]


class _Set:
    """All sheets of a job. where: from an earlier pass, where each coil, relay and contact stands, for the references."""

    def __init__(self, job, net, where):
        self.job, self.net, self.where, self.found, self.pages = job, net, where, {}, []
        self.at = {}
        for q in net["symbols"]:
            self.at.setdefault((q["kind"], q["tag"]), []).append(q)

    def page(self, kind, title):
        self.pages.append(_Page(kind, title, len(self.pages) + 1))
        return self.pages[-1]

    def seen(self, page, x, tag, what):
        self.found.setdefault((tag, what), page.place(x))

    def ref(self, tag, what):
        return self.where.get((tag, what), "")

    # ---- the single line diagram

    def single_line(self):
        job, feeders, s = self.job, list(enumerate(self.job["feeders"], 1)), self.job["supply"]
        wide, bus = 38.0, 88.0
        slots = ([("control", None)] if "control" in job else []) + feeders
        each = int((RIGHT - LEFT) // wide)
        parts = [slots[k:k + each] for k in range(0, len(slots), each)]
        cables = {c["cable"]: c for c in self.net["cables"]}
        for n, these in enumerate(parts):
            p = self.page("single-line", "Single line diagram" + (f", {n + 1} of {len(parts)}" if len(parts) > 1 else ""))
            x = LEFT + 8
            p.wire((LEFT, bus), (LEFT + wide * len(these), bus), kind="power")
            if n == 0:
                p.word(s["from"], x + 3, 24, 2.5, bold=True, cls="tag")
                p.word(f"{s['voltage_v']:g} V {s['frequency_hz']} Hz, 3 phases{', N' if s.get('neutral') else ''}, PE", x + 3, 28, cls="rating")
                p.wire((x, 22), (x, 64), kind="power")
                self._cable(p, x, 40, cables["-W0"], 3)
                p.symbol("switch", x, 70)
                self._named(p, x, 70, "-Q0", f"{s['main_switch_a']:g} A")
                p.wire((x, 76), (x, bus), kind="power")
                p.word(f"{job['panel']['tag']}  {job['panel']['name']}", x + 40, 70, 3.5, bold=True, cls="panel")
            else:
                p.word(f"Busbars of {job['panel']['tag']}, from sheet {self.pages[-2].number}", LEFT, bus - 4, cls="rating")
            for k, (m, f) in enumerate(these):
                x = LEFT + 8 + wide * k
                p.wire((x, bus), (x, 100), kind="power")
                p.symbol("breaker", x, 106)
                if m == "control":
                    self._named(p, x, 106, "-Q91", f"{job['control']['breaker_a']:g} A")
                    self._control_line(p, x, job["control"])
                    continue
                self._named(p, x, 106, f"-Q{m}", f"{f['breaker_a']:g} A")
                y = 112
                if f["kind"] != "outgoing":
                    p.wire((x, 112), (x, 122), kind="power")
                    p.symbol("contactor", x, 128)
                    tags = [q for q in dict.fromkeys(q["tag"] for q in self.net["symbols"] if q["kind"] == "contactor" and q["feeder"] == m)]
                    self._named(p, x, 128, " ".join([tags[0], *(t[t.index("."):] for t in tags[1:])]), f"{f['contactor_a']:g} A" + {"reversing": ", reversing", "star_delta": ", star-delta"}.get(f["kind"], ""))
                    p.wire((x, 134), (x, 144), kind="power")
                    p.symbol("heater", x, 150)
                    self._named(p, x, 150, f"-F{m}", f"{f['overload_a'][0]:g}-{f['overload_a'][1]:g} A")
                    y = 156
                p.wire((x, y), (x, 182 if f["kind"] != "outgoing" else 186), kind="power")
                self._cable(p, x, 168, cables[f"-W{m}"], 1 if "phase" in f else 3)
                if f["kind"] == "outgoing":
                    p.draw(x, 188, solid=[[(-1.2, -2), (1.2, -2), (0, 2)]])
                else:
                    p.draw(x, 190, rings=[(0, 0, 8)])
                    p.word("M", x, 188.5, 4, "middle", cls="inside")
                    p.word("3~", x, 193, 2.5, "middle", cls="inside")
                self._load(p, x - 6, 204, f, wide - 2)

    def _control_line(self, p, x, c):
        kind = {"transformer": "-T1", "power_supply": "-G1"}.get(c["source"])
        p.wire((x, 112), (x, 124), kind="power")
        if kind:
            if kind == "-T1":
                p.draw(x, 129, rings=[(0, -1.5, 3.5), (0, 2.5, 3.5)])
                p.wire((x, 135), (x, 146), kind="power")
            else:
                p.draw(x, 129, lines=[_box(-4, -5, 4, 5), [(-4, 5), (4, -5)]])
                p.wire((x, 134), (x, 146), kind="power")
            self._named(p, x + 3, 129, kind, c.get("size", ""))
            p.symbol("fuse", x, 152)
            self._named(p, x, 152, "-F91", f"{c['fuse_a']:g} A")
            p.wire((x, 158), (x, 186), kind="power")
        else:
            p.wire((x, 124), (x, 186), kind="power")
        p.draw(x, 188, solid=[[(-1.2, -2), (1.2, -2), (0, 2)]])
        p.word("Control circuits", x - 6, 204, 2.5, bold=True, cls="tag")
        p.word(f"{c['voltage_v']:g} V {'DC' if c['source'] == 'power_supply' else 'AC'}", x - 6, 208, cls="rating")

    def _named(self, p, x, y, tag, rating):
        p.word(tag, x + 4, y - 1.3, 2.5, bold=True, cls="tag")
        p.word(rating, x + 4, y + 1.7, _fit(rating, 1.9, 24), cls="rating")

    def _cable(self, p, x, y, c, cores):
        for k in range(cores):
            d = (k - (cores - 1) / 2) * 1.3
            p.draw(x, y + d, lines=[[(-1.3, 1), (1.3, -1)]])
        p.word(c["cable"], x + 4, y - 3, 2.2, bold=True, cls="cable")
        p.word(c["size"], x + 4, y, cls="cable-size")
        said = ", ".join(v for v in (c["type"], c["length"]) if v)
        p.word(said, x + 4, y + 2.7, _fit(said, 1.9, 24), cls="cable-size")

    def _load(self, p, x, y, f, wide):
        p.word(f["tag"], x, y, 2.5, bold=True, cls="equipment")
        lines = [f.get("name", "")] + ([f"{f['power_kw']:g} kW, {f['current_a']:g} A"] if f["kind"] != "outgoing" else [f"Single phase, {f['phase']}" if "phase" in f else "3 phases"])
        for k, v in enumerate(v for v in lines if v):
            p.word(v, x, y + 3.6 + 3 * k, _fit(v, 1.9, wide), cls="load")

    # ---- the power circuits

    def power(self):
        job = self.job
        neutral = bool(job["supply"].get("neutral"))
        blocks = [(55, self._incomer, ())] + ([(50, self._control_supply, ())] if "control" in job else [])
        for n, f in enumerate(job["feeders"], 1):
            ends = 2 if "phase" in f else 4 if f.get("neutral") else 3
            blocks.append(({"direct": 47, "reversing": 79, "star_delta": 115}.get(f["kind"], 23 + PITCH * ends), self._feeder, (n, f)))
        sheets, x = [[]], LEFT
        for b in blocks:
            if x + b[0] > RIGHT:
                sheets.append([])
                x = LEFT
            sheets[-1].append((x, *b))
            x += b[0]
        self.rails = {"1L1": 30.0, "1L2": 35.0, "1L3": 40.0, **({"N": 45.0} if neutral else {}), "PE": 50.0}
        first = len(self.pages) + 1
        for n, these in enumerate(sheets):
            p = self.page("power", "Power circuits" + (f", {n + 1} of {len(sheets)}" if len(sheets) > 1 else ""))
            end = these[-1][0] + these[-1][1]
            for name, y in self.rails.items():
                p.wire((LEFT, y), (end, y), kind="power")
                p.word(name, LEFT + 0.5, y - 1.4, cls="number")
                if len(sheets) > 1:
                    p.word((f"/{first + n - 1}" if n else "") + (" " if 0 < n < len(sheets) - 1 else "") + (f"/{first + n + 1}" if n < len(sheets) - 1 else ""), end + 1, y, cls="ref")
            for x, _, draw, more in these:
                draw(p, x + 17, *more)

    def _poles(self, p, kind, tag, xs, y, tops, bottoms, words=(), fed_below=False):
        """Poles of one device side by side: tops and bottoms are the y at which their wires begin and end."""
        these = self.at[kind, tag]
        for q, x, a, b in zip(these, xs, tops, bottoms):
            p.wire((x, a), (x, y - 6), kind="power")
            p.symbol(kind, x, y)
            p.wire((x, y + 6), (x, b), kind="power")
            p.word(q["pins"][fed_below], x + 0.8, y - 5, 1.9, cls="pin")
            p.word(q["pins"][not fed_below], x + 0.8, y + 5, 1.9, cls="pin")
        if kind == "heater":
            p.draw(xs[0], y, lines=[_box(-2, -3, xs[-1] - xs[0] + 4, 3)])
        elif len(xs) > 1:
            p.draw(xs[0], y, dashed=[[(-1.5, 0), (xs[-1] - xs[0] - 1.5, 0)]])
        reach = REACH.get(kind, 4.2)
        self._beside(p, xs[0] - reach, y, tag, words)
        self.seen(p, xs[0], tag, kind)

    def _beside(self, p, x, y, tag, words):
        """A tag and what is said about it, left of a symbol."""
        words = [w for w in words if w]
        y -= 1.2 * len(words)
        p.word(tag, x, y, _fit(tag, 2.5, 13), "end", True, "tag")
        for k, w in enumerate(words):
            p.word(w, x, y + 2.7 + 2.3 * k, _fit(w, 1.9, 13), "end", cls="ref" if w.startswith("/") else "function")

    def _strip(self, p, tag, ends, y):
        """Terminals on the way out. ends: [(x, pin, where its wire comes from, where it goes on to)]."""
        q = next(q for v in self.at.values() for q in v if q["tag"] == tag and q["kind"] in ("motor", "load"))
        for x, pin, a, b in ends:
            strip, name = q["terminals"][q["pins"].index(pin)]
            p.wire((x, a), (x, y - 0.9), kind="power")
            p.terminal(x, y)
            p.wire((x, y + 0.9), *b, kind="power")
            p.word(name, x + 1.4, y, 1.9, cls="terminal")
        p.word("-X1", ends[0][0] - 2, y, 2.2, "end", True, "strip")

    def _wire_size(self, p, x0, x1, tag):
        c = next(c for c in self.net["cables"] if c["cable"] == tag)
        p.draw(x0, 146, lines=[[(-1.5, 0), (x1 - x0 + 1.5, 0)]])
        p.word(tag, x0 - 3, 145, 2.2, "end", True, "cable")
        p.word(c["size"], x0 - 3, 147.6, _fit(c["size"], 1.9, 13), "end", cls="cable-size")
        p.word(c["length"], x0 - 3, 150, 1.9, "end", cls="cable-size")

    def _numbers(self, p, xs, y, names):
        for x, n in zip(xs, names):
            p.word(n, x + 0.8, y, 1.9, cls="number")

    def _incomer(self, p, x):
        names = ["L1", "L2", "L3"] + [n for n in self.rails if n in ("N", "PE")]
        xs = [x + PITCH * k for k in range(len(names))]
        self._poles(p, "switch", "-Q0", xs[:3], 94, [self.rails["1" + n] for n in names[:3]], [137.1] * 3, ["Main switch", f"{self.job['supply']['main_switch_a']:g} A"], fed_below=True)
        for xx, n in zip(xs[3:], names[3:]):
            p.wire((xx, self.rails[n]), (xx, 137.1), kind="power")
        for xx, n in zip(xs, names):
            p.terminal(xx, 138)
            p.word(n, xx + 1.4, 138, 1.9, cls="terminal")
            p.wire((xx, 138.9), (xx, 160), kind="power")
        self._numbers(p, xs, 131, names)
        p.word("-X0", x - 2, 138, 2.2, "end", True, "strip")
        self._wire_size(p, xs[0], xs[-1], "-W0")
        s = self.job["supply"]
        p.word(s["from"], x - 6, 165, 2.5, bold=True, cls="equipment")
        p.word(f"{s['voltage_v']:g} V {s['frequency_hz']} Hz", x - 6, 168.6, cls="load")

    def _control_supply(self, p, x):
        c, stop = self.job["control"], ("estop", "-S0") in self.at
        rated = ["Control supply", f"{c['breaker_a']:g} A"]
        end = 164.0
        live = "2" if stop else "3"
        if c["source"] == "phase":
            self._poles(p, "breaker", "-Q91", [x], 66, [self.rails["1L1"]], [140 if stop else end], rated)
            self._numbers(p, [x], 78, [live])
            p.wire((x + PITCH, self.rails["N"]), (x + PITCH, end), kind="power")
            self._numbers(p, [x + PITCH], 78, ["N"])
        else:
            self._poles(p, "breaker", "-Q91", [x, x + PITCH], 66, [self.rails["1L1"], self.rails["1L2"]], [88, 88], rated)
            self._numbers(p, [x, x + PITCH], 78, ["8", "9"])
            kind, tag = ("transformer", "-T1") if c["source"] == "transformer" else ("power_supply", "-G1")
            q = self.at[kind, tag][0]
            if kind == "transformer":
                hump = lambda y, up: [v for k in range(3) for v in _arc(PITCH * (k + 0.5) / 3, y, PITCH / 6, 180, 360 if up else 0, 6)]  # noqa: E731
                p.draw(x, 96, lines=[[(0, -8), (0, -3), *hump(-3, False), (PITCH, -3), (PITCH, -8)], [(-1, 0), (PITCH + 1, 0)], [(0, 8), (0, 3), *hump(3, True), (PITCH, 3), (PITCH, 8)]])
            else:
                p.draw(x, 96, lines=[[(0, -8), (0, -5)], [(PITCH, -8), (PITCH, -5)], [(0, 5), (0, 8)], [(PITCH, 5), (PITCH, 8)], _box(-3, -5, PITCH + 3, 5), [(-3, 5), (PITCH + 3, -5)]])
            for pin, xx, y in zip(q["pins"], (x, x + PITCH) * 2, (89.5, 89.5, 102.8, 102.8)):
                p.word(pin, xx + 0.8, y, 1.9, cls="pin")
            self._beside(p, x - 4, 96, tag, [q["rating"], q["size"]])
            self.seen(p, x, tag, kind)
            self._poles(p, "fuse", "-F91", [x], 122, [104], [140 if stop else end], [f"{c['fuse_a']:g} A"])
            self._numbers(p, [x, x + PITCH], 108, ["1", "0"])
            self._numbers(p, [x], 132, [live])
            p.wire((x + PITCH, 104), (x + PITCH, end), kind="power")
            self._poles(p, "link", "-XE", [x + 24], 122, [self.rails["PE"]], [128], [], fed_below=True)
            p.wire((x + 24, 128), (x + 24, 136), (x + PITCH, 136), kind="power")
        if stop:
            self._poles(p, "estop", "-S0", [x], 146, [140], [end], ["Emergency", "stop"])
            self._numbers(p, [x], 156, ["3"])
        first = next((k for (t, w), k in self.where.items() if w == "rail"), "")
        for xx, n in ((x, "3"), (x + PITCH, self.net["back"])):
            p.draw(xx, end + 1.5, solid=[[(-1, -1.5), (1, -1.5), (0, 1.5)]])
            p.word(n, xx, end + 5, 1.9, "middle", cls="goes")
        p.word(f"{first}" if first else "", x + PITCH + 3, end + 5, cls="ref")

    def _feeder(self, p, x, n, f):
        kind, r = f["kind"], self.rails
        xs = [x, x + PITCH, x + 2 * PITCH]
        rated = [f"{f['breaker_a']:g} A"]
        phases = ["1" + f["phase"]] if "phase" in f else ["1L1", "1L2", "1L3"]
        if kind == "outgoing":
            ends = [*(q[1:] for q in phases), *(["N"] if "phase" in f or f.get("neutral") else []), "PE"]
            at = [x + PITCH * k for k in range(len(ends))]
            self._poles(p, "breaker", f"-Q{n}", at[:len(phases)], 66, [r[q] for q in phases], [80] * len(phases), rated)
            self._numbers(p, at, 78, [f"{n}1{k + 1}" for k in range(len(phases))] + ends[len(phases):])
            for xx, e in zip(at[len(phases):], ends[len(phases):]):
                p.wire((xx, r[e]), (xx, 80), kind="power")
            self._strip(p, f"-E{n}", [(xx, e, 80, [(xx, 162)]) for xx, e in zip(at, ends)], 138)
            p.draw(x, 166, lines=[_box(-4, -4, at[-1] - x + 5, 4)])
            for xx, e in zip(at, ends):
                p.word(e, xx + 0.8, 160, 1.9, cls="pin")
            p.word(f"-E{n}", x - 5, 166, 2.5, "end", True, "tag")
            self._wire_size(p, at[0], at[-1], f"-W{n}")
            self._load(p, x - 14, 178, f, 34)
            return
        q = [f"{n}1{k}" for k in (1, 2, 3)]
        lower = kind == "star_delta"
        self._poles(p, "breaker", f"-Q{n}", xs, 66, [r[v] for v in phases], [88] * 3, rated)
        self._numbers(p, xs, 75, q)
        rated = lambda what: [what, f"{f['contactor_a']:g} A"]  # noqa: E731
        tag = f"-K{n}" if kind == "direct" else f"-K{n}.1"
        coil = lambda t: self.ref(t, "coil")  # noqa: E731
        self._poles(p, "contactor", tag, xs, 94, [88] * 3, [116] * 3, [*rated({"direct": "Run", "reversing": "Forward", "star_delta": "Main"}[kind]), coil(tag)])
        self._numbers(p, xs, 113, [f"{n}2{k}" for k in (1, 2, 3)])
        self._poles(p, "heater", f"-F{n}", xs, 122, [116] * 3, [128] * 3, [f"{f['overload_a'][0]:g}-{f['overload_a'][1]:g} A"])
        self._numbers(p, xs, 131.5, [f"{n}3{k}" for k in (1, 2, 3)])
        pe = x + 3 * PITCH
        p.wire((pe, r["PE"]), (pe, 128), kind="power")
        self._numbers(p, [pe], 131.5, ["PE"])
        over, under = (78.5, 81.5, 84.5), (103, 106, 109)
        other = [x + 40 + PITCH * k for k in range(3)]
        if kind != "direct":  # the second contactor beside the first, fed from the same breaker
            for a, b, y in zip(xs, other, over):
                p.wire((a, y), (b, y), (b, 88), kind="power")
        if kind == "reversing":
            self._poles(p, "contactor", f"-K{n}.2", other, 94, [88] * 3, [100] * 3, [*rated("Reverse"), coil(f"-K{n}.2")])
            for b, a, y in zip(other, xs[::-1], under[::-1]):
                p.wire((b, 100), (b, y), (a, y), kind="power")
        names = ("U1", "V1", "W1") if lower else ("U", "V", "W")
        rim = lambda xx: 172 - math.sqrt(100 - (xx - x - PITCH) ** 2)  # noqa: E731
        self._strip(p, f"-M{n}", [*((xx, e, 128, [(xx, rim(xx))]) for xx, e in zip(xs, names)), (pe, "PE", 128, [(pe, 172), (x + PITCH + 10, 172)])], 138)
        for xx, e in zip(xs, names):
            p.word(e, xx + 0.8, 158, 1.9, cls="pin")
        p.word("PE", pe + 0.8, 158, 1.9, cls="pin")
        self._wire_size(p, xs[0], pe, f"-W{n}")
        if lower:
            star = [x + 76 + PITCH * k for k in range(3)]
            self._poles(p, "contactor", f"-K{n}.2", other, 94, [88] * 3, [128] * 3, [*rated("Delta"), coil(f"-K{n}.2")])
            self._poles(p, "contactor", f"-K{n}.3", star, 122, [116] * 3, [128] * 3, [*rated("Star"), coil(f"-K{n}.3")])
            for a, b, y in zip(other, star, under):
                p.wire((a, y), (b, y), (b, 116), kind="power")
            p.wire(*((v, 128) for v in star[:1]), (star[0], 131), (star[2], 131), (star[2], 128), kind="power")
            p.wire((star[1], 128), (star[1], 131), kind="power")
            p.word(f"{n}40", star[2] + 0.8, 132.5, 1.9, cls="number")
            self._numbers(p, other, 131.5, [f"{n}43", f"{n}41", f"{n}42"])
            back = [(o, e, 128, [(o, y), (t, y), (t, 344 - rim(t))]) for o, e, y, t in zip(other, ("W2", "U2", "V2"), (188, 191, 194), xs[::-1])]
            self._strip(p, f"-M{n}", back, 138)
            for (_, e, _, _), t in zip(back, xs[::-1]):
                p.word(e, t + 0.8, 185, 1.9, cls="pin")
            p.draw(other[0], 146, lines=[[(-1.5, 0), (2 * PITCH + 1.5, 0)]])
            p.word(f"-W{n}", other[0] - 3, 146, 2.2, "end", True, "cable")
        p.draw(x + PITCH, 172, rings=[(0, 0, 10)])
        p.word("M", x + PITCH, 170.5, 4.5, "middle", cls="inside")
        p.word("3~", x + PITCH, 175.5, 2.5, "middle", cls="inside")
        p.word(f"-M{n}", x - 3, 172, 2.5, "end", True, "tag")
        self._load(p, x - 14, 204, f, 40)

    # ---- the control circuits

    TOP, STEP, BACK, WIDE = 40.0, 20.0, 224.0, 28.0

    def control(self):
        if not self.net["trees"]:
            return
        holds = int((RIGHT - LEFT) // self.WIDE)
        sheets, at = [[]], 0
        for n, trees in self.net["trees"]:
            wide = [self._width(t) for t in trees]
            if at + sum(wide) > holds:
                sheets.append([])
                at = 0
            sheets[-1].append((at, n, trees, wide))
            at += sum(wide)
        first = len(self.pages) + 1
        for k, these in enumerate(sheets):
            p = self.page("control", "Control circuits" + (f", {k + 1} of {len(sheets)}" if len(sheets) > 1 else ""))
            last = these[-1]
            end = LEFT + self.WIDE * (last[0] + sum(last[3]))
            for name, y in (("3", 34.0), (self.net["back"], self.BACK)):
                p.wire((LEFT, y), (end, y))
                p.word(name, LEFT + 0.5, y - 1.6, 2.2, cls="number")
                p.word((self.ref("-S0", "estop") or self.ref("-F91", "fuse") or self.ref("-Q91", "breaker")) if k == 0 else f"/{first + k - 1}", LEFT + 0.5, y + 1.8, 1.9, cls="ref")
                if k < len(sheets) - 1:
                    p.word(f"/{first + k + 1}", end + 1, y, cls="ref")
            self.seen(p, LEFT, "3", "rail")
            for at, n, trees, wide in these:
                f = self.job["feeders"][n - 1]
                x = LEFT + 20 + self.WIDE * at
                said = " ".join(v for v in (f["tag"], f.get("name")) if v)
                size = _fit(said, 3, self.WIDE * sum(wide) - 1)
                if size < 2:  # in two lines where one would be too small
                    p.word(f["name"], x - 14, 27.5, _fit(f["name"], 1.9, self.WIDE * sum(wide) - 1), cls="load")
                p.word(*((said, x - 14, 27, size) if size >= 2 else (f["tag"], x - 14, 24, 2.5)), bold=True, cls="equipment")
                for t, w in zip(trees, wide):
                    self._tree(p, t, x, 0, 34.0)
                    x += self.WIDE * w

    def _width(self, tree):
        own = max(len(i) if isinstance(i, list) else 1 for i in tree["items"])
        return max(own, sum(map(self._width, tree["then"])))

    def _tree(self, p, tree, x, slot, y):
        """One branch from (x, y) down, its first contact in this slot."""
        loads = ("coil", "timer", "lamp")
        for item in tree["items"]:
            side = item if isinstance(item, list) else [item]
            if side[0]["kind"] in loads:
                slot = elecnet.IN_SERIES - 1
            top = self.TOP + self.STEP * slot
            for k, q in enumerate(side):
                xx = x + self.WIDE * k
                way = [(x, y)] if k == 0 else [(x, top), (xx, top)]
                self._contact(p, q, xx, top + self.STEP / 2, way, [(xx, top + self.STEP)] if k == 0 else [(xx, top + self.STEP), (x, top + self.STEP)])
            y = top + self.STEP
            slot += 1
            if side[0]["kind"] in loads:
                p.wire((x, y), (x, self.BACK))
            else:
                p.word(side[0]["nets"][1], x + 1.4, y - 1.3, 1.9, cls="number")
        for t, w in zip(tree["then"], [0, *map(self._width, tree["then"])]):
            x += self.WIDE * w
            if w:
                p.wire((x - self.WIDE * w, y), (x, y))
            self._tree(p, t, x, slot, y)

    def _contact(self, p, q, x, y, way, on):
        """One symbol with the wire to it (way: the points before its top end) and from it (on: those after its lower end)."""
        above, below = [(x, y - 6)], [(x, y + 6)]
        if q.get("field"):
            for terminal, d, sign in zip(q["terminals"], (-8, 8), (-1, 1)):
                p.terminal(x, y + d)
                p.word(f"{terminal[0]}:{terminal[1]}", x - 1.6, y + d, 1.9, "end", cls="terminal")
            p.wire(*way, (x, y - 8.9))
            p.wire((x, y - 7.1), *above)
            p.wire(*below, (x, y + 7.1))
            p.wire((x, y + 8.9), *on)
        else:
            p.wire(*way, *above)
            p.wire(*below, *on)
        p.symbol(q["kind"], x, y)
        p.word(q["pins"][0], x + 0.8, y - 5, 1.9, cls="pin")
        p.word(q["pins"][1], x + 0.8, y + 5, 1.9, cls="pin")
        coil = {"no_delay": "timer", "nc_delay": "timer"}.get(q["kind"]) or ("coil" if q["tag"].startswith("-K") else "heater" if q["tag"].startswith("-F") else None)
        words = _wrap(q["fn"], 12)
        if q["kind"] in ("coil", "timer"):
            self.seen(p, x, q["tag"], q["kind"])
            for k, line in enumerate(self._mirror(q["tag"])):
                p.word(line, x - 9, self.BACK + 4 + 2.5 * k, 1.9, cls="mirror")
        else:
            self.seen(p, x, q["tag"], "-".join(q["pins"]))
            if coil and q["kind"] != "lamp":
                words.append(self.ref(q["tag"], coil))
        self._beside(p, x - REACH.get(q["kind"], 4.2), y, q["tag"], words)

    def _mirror(self, tag):
        """Where the contacts of a contactor or timer stand."""
        out = [f"1-6 {self.ref(tag, 'contactor')}"] if ("contactor", tag) in self.at else []
        return out + [f"{'-'.join(q['pins'])} {self.ref(tag, '-'.join(q['pins']))}" for q in self.net["symbols"] if q["tag"] == tag and q["kind"] in ("no", "nc", "no_delay", "nc_delay")]

    # ---- the lists

    def lists(self):
        for name, title, table in tables(self.net):
            self._list(name, title, table)

    def _list(self, name, title, table):
        size, row = 2.3, 4.8
        cols = [max(LETTER * size * len(r[k]) for r in table) + 3 for k in range(len(table[0]))]
        wide, lines = sum(cols), int((LOW - 34) // row) - 1
        beside = max(1, int((RIGHT - LEFT + 6) // (wide + 6)))
        blocks = [table[1 + k:1 + k + lines] for k in range(0, len(table) - 1, lines)]
        sheets = [blocks[k:k + beside] for k in range(0, len(blocks), beside)]
        for n, these in enumerate(sheets):
            p = self.page(name, title + (f", {n + 1} of {len(sheets)}" if len(sheets) > 1 else ""))
            p.word(title, LEFT, 26, 4, bold=True, cls="heading")
            for m, block in enumerate(these):
                x0, y0 = LEFT + m * (wide + 6), 31.0
                xs = [x0]
                for c in cols:
                    xs.append(xs[-1] + c)
                foot = y0 + row * (len(block) + 1)
                p.rules += [("head" if k in (0, 1, len(block) + 1) else "row", [(x0, y0 + row * k), (xs[-1], y0 + row * k)]) for k in range(len(block) + 2)]
                p.rules += [("column", [(x, y0), (x, foot)]) for x in xs]
                for k, r in enumerate([table[0], *block]):
                    for x, said in zip(xs, r):
                        p.word(said, x + 1.5, y0 + row * (k + 0.5), size, bold=k == 0, cls="cell")


def _place(e):
    return f"{e[0]}:{e[1]}"


def tables(net):
    """[(name, title, [head, rows ...])]: the same rows go on the sheets and into the CSV files."""
    inside = {}
    for w in net["wires"]:
        if not w["cable"]:
            for a, b in ((w["from"], w["to"]), (w["to"], w["from"])):
                inside.setdefault(tuple(a), []).append(_place(b))
    strips = [("-X0", w["to"][1], w["number"], "-W0", _place(w["from"])) for w in net["wires"] if w["cable"] == "-W0"]
    strips += sorted(((t["strip"], t["terminal"], t["number"], t["cable"], _place(t["to"])) for t in net["terminals"]), key=lambda t: (t[0], not t[1].isdigit(), int(t[1].strip("PE") or 0)))
    return [
        ("terminals", "Terminals", [["Strip", "Terminal", "Number", "Inside", "Cable", "Outside"]] + [[s, t, n, ", ".join(inside.get((s, t), [])), c, o] for s, t, n, c, o in strips]),
        ("cables", "Cables", [["Cable", "From", "To", "Size", "Type", "Length", "Cores", "Used"]] + [[c["cable"], c["from"], c["to"], c["size"], c["type"], c["length"], str(c["cores"]), str(c["used"])] for c in net["cables"]]),
        ("parts", "Parts", [["Tag", "What", "Rating", "For", "Where"]] + [[p["tag"], p["what"], p["rating"], p["for"], p["where"]] for p in net["parts"]]),
        ("wires", "Wires", [["Number", "From", "To", "Cable"]] + [[w["number"], _place(w["from"]), _place(w["to"]), w["cable"] or ""] for w in net["wires"]])]


def _dots(wires):
    """Where wires join: a point that three or more pieces leave from, or one where a wire ends on another."""
    ends = {(round(x, 3), round(y, 3)) for _, pts in wires for x, y in (pts[0], pts[-1])}
    pieces = [(a, b) for _, pts in wires for a, b in zip(pts, pts[1:]) if a != b]
    out = []
    for x, y in sorted(ends):
        ways = set()
        for a, b in pieces:
            if abs((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) > 1e-3 or not (min(a[0], b[0]) - 1e-3 <= x <= max(a[0], b[0]) + 1e-3 and min(a[1], b[1]) - 1e-3 <= y <= max(a[1], b[1]) + 1e-3):
                continue
            for q in (a, b):
                d = (q[0] - x, q[1] - y)
                if math.hypot(*d) > 1e-3:
                    ways.add((round(d[0] / math.hypot(*d), 2) + 0.0, round(d[1] / math.hypot(*d), 2) + 0.0))
        if len(ways) > 2:
            out.append((x, y))
    return out


def _svg(p, job, count):
    asked = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    doc = minidom.getDOMImplementation().createDocument("http://www.w3.org/2000/svg", "svg", None)
    root, el, d = doc.documentElement, pid._el, pid._d
    for k, v in (("xmlns", "http://www.w3.org/2000/svg"), ("width", f"{W:.3f}mm"), ("height", f"{H:.3f}mm"), ("viewBox", f"0 0 {W} {H}")):
        root.setAttribute(k, v)
    style = doc.createElement("style")
    style.appendChild(doc.createCDATASection(CSS))
    root.appendChild(style)
    root.appendChild(el(doc, "rect", "paper", x=0.0, y=0.0, width=float(W), height=float(H), fill="#fff"))
    g = el(doc, "g", "u3d-wire")
    for kind, pts in p.wires:
        pts = [q for k, q in enumerate(pts) if k == 0 or math.dist(q, pts[k - 1]) > 1e-6]
        if len(pts) > 1:
            g.appendChild(el(doc, "path", kind, d=d(pts)))
    for x, y in _dots(p.wires):
        g.appendChild(el(doc, "circle", "dot", cx=float(x), cy=float(y), r=0.7))
    if g.childNodes:
        root.appendChild(g)
    for lines, rings, dashed, solid in p.drawn:
        g = el(doc, "g", "u3d-electrical")
        for q in lines:
            g.appendChild(el(doc, "path", "line", d=d(q)))
        for x, y, r in rings:
            g.appendChild(el(doc, "circle", "ring", cx=float(x), cy=float(y), r=float(r)))
        for q in dashed:
            g.appendChild(el(doc, "path", "link", d=d(q)))
        for q in solid:
            g.appendChild(el(doc, "path", "solid", d=d(q, True)))
        root.appendChild(g)
    if p.rules:
        g = el(doc, "g", "u3d-list")
        for cls, q in p.rules:
            g.appendChild(el(doc, "path", cls, d=d(q)))
        root.appendChild(g)
    g = el(doc, "g", "u3d-electrical-words")
    step, foot = (W - 2 * EDGE) / FRAME_COLUMNS, EDGE + STRIP
    g.appendChild(el(doc, "path", "grid", d=d([(EDGE, foot), (W - EDGE, foot)])))
    for k in range(FRAME_COLUMNS):
        if k:
            g.appendChild(el(doc, "path", "grid", d=d([(EDGE + step * k, EDGE), (EDGE + step * k, foot)])))
        p.word(str(k + 1), EDGE + step * (k + 0.5), EDGE + STRIP / 2, 2.2, "middle", cls="grid")
    if p.kind in ("single-line", "power", "control"):
        p.word(NOTE, LEFT - 4, H - EDGE - 3, 1.9, cls="note")
    for said, x, y, size, anchor, bold, cls in p.words:
        t = el(doc, "text", cls, x=x, y=y + 0.36 * size)
        t.setAttribute("style", f"font-size: {size:g}px; text-anchor: {anchor}" + ("; font-weight: bold" if bold else ""))
        t.appendChild(doc.createTextNode(said))
        g.appendChild(t)
    root.appendChild(g)
    fields = {"title": p.title, "date": date.today().isoformat(), "project": job["panel"]["name"], **asked.get("title_block", {}), "sheet": f"{p.number} of {count}"}
    root.appendChild(flowsheet._title(doc, EDGE, EDGE, W - EDGE, H - EDGE, fields))
    return root.toxml()


def sheets(job, net):
    """[{"name", "file", "kind", "svg"}] in the order they are bound."""
    where = {}
    for _ in range(2):  # the references need to know where everything stands
        made = _Set(job, net, where)
        made.single_line()
        made.power()
        made.control()
        made.lists()
        where = made.found
    seen, out = {}, []
    for p in made.pages:
        seen[p.kind] = seen.get(p.kind, 0) + 1
        out.append({"name": p.title, "file": f"drawing-{p.kind}-{seen[p.kind]}.svg", "kind": p.kind, "svg": _svg(p, job, len(made.pages))})
    return out


def write_lists(net, folder):
    for name, _, table in tables(net):
        with open(folder / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(table)
