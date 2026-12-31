"""The sheets of a hydraulic or pneumatic diagram: the circuit on A3 with its actuators at the top, their valves below them and the supply at the bottom left,
then the parts and what each actuator can do. What stands on them comes from fluidnet.py; fluiddrawing.py reads them back without either file. Symbols as in
ISO 1219-1, numbers as in ISO 1219-2, everything drawn at rest with the pressure on."""
import csv
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent)]
import elecsheet  # noqa: E402
import fluidnet  # noqa: E402
from elecsheet import LEFT, LOW, RIGHT, _arc, _box, _fit  # noqa: E402

NOTE = "Drawn at rest with the pump on. Lines that cross without a dot aren't joined. Dashed lines are pilot lines. Every tank symbol is the same tank."
AIR_NOTE = "Drawn at rest with the air on. Lines that cross without a dot aren't joined. An open triangle at a port is an exhaust into the open air."
ACTUATOR, THROTTLE, HOLD, VALVE, RAIL, RETURN = 36.0, 66.0, 95.0, 137.0, 180.0, 186.0  # the levels on the circuit's sheet, mm from the top
SIDE, HALF = 14.0, 6.0  # from an axis's middle to its two lines; half a valve's box
TOPS = {"A": -3, "B": 3, "4": -3, "2": 3}
FEET = {"P": -3, "T": 3, "5": -4, "1": 0, "3": 4}
SMALL = {"2": -3, "1": -3, "3": 3}  # a pneumatic 3/2 valve


def _zig(x0, x1, high, n=6):
    """A spring that lies level."""
    return [(x0, 0)] + [(x0 + (x1 - x0) * (k + 0.5) / n, high if k % 2 else -high) for k in range(n)] + [(x1, 0)]


def _head(a, b, long=1.9, wide=0.65):
    """A filled arrowhead whose tip is at b."""
    d = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
    u, v = (b[0] - a[0]) / d, (b[1] - a[1]) / d
    x, y = b[0] - u * long, b[1] - v * long
    return [b, (x - v * wide, y + u * wide), (x + v * wide, y - u * wide)]


def _arrow(a, b):
    return {"lines": [[a, b]], "solid": [_head(a, b)]}


def _plus(*parts):
    out = {}
    for p in parts:
        for k, v in p.items():
            out[k] = out.get(k, []) + list(v)
    return out


def _turned(s, f):
    """A symbol with every point put through f."""
    return {k: [(*f(x, y), r) for x, y, r in v] if k == "rings" else [[f(x, y) for x, y in q] for q in v] for k, v in s.items()}


def _quarter(s):
    """Turned so that what went up goes to the right."""
    return _turned(s, lambda x, y: (-y, x))


def _over(s):
    return _turned(s, lambda x, y: (x, -y))


def _mirrored(s):
    return _turned(s, lambda x, y: (-x, y))


DIAMOND = [(0, -5), (5, 0), (0, 5), (-5, 0), (0, -5)]
SPRING_SET = _plus({"lines": [_zig(4, 9.5, 1.4)]}, _arrow((5, 2.6), (8.6, -2.8)))
CHECK = {"lines": [[(-2.2, -0.36), (0, 1.84), (2.2, -0.36)], [(0, 1.84), (0, 5)], [(0, -1.3), (0, -5)]], "rings": [(0, 0, 1.3)]}  # lets through upwards: off its seat
SYMBOLS = {  # round their middle; vertical unless it says otherwise
    "tank": {"lines": [[(0, -4), (0, 1)], [(-3, -1.5), (-3, 2), (3, 2), (3, -1.5)]]},
    "exhaust": {"lines": [[(-1.5, 0), (1.5, 0), (0, 2.2), (-1.5, 0)]]},
    "source": {"lines": [[(-3.4, -1.5), (-3.4, 1.5), (0, 0), (-3.4, -1.5)]]},  # level, to the right
    "pump": {"lines": [[(-10, -0.8), (-4.94, -0.8)], [(-10, 0.8), (-4.94, 0.8)]], "rings": [(0, 0, 5)], "solid": [[(0, -5), (-2, -1.6), (2, -1.6)]]},
    "electric_motor": {"rings": [(0, 0, 4)]},
    "relief": _plus({"lines": [[(0, -7), (0, -4)], [(0, 4), (0, 7)], _box(-4, -4, 4, 4)], "dashed": [[(0, -5.5), (-6, -5.5), (-6, 0), (-4, 0)]]}, _arrow((-2, -4), (-2, 4)), SPRING_SET),
    "regulator": _plus({"lines": [[(-7, 0), (-4, 0)], [(4, 0), (7, 0)], _box(-4, -4, 4, 4)], "dashed": [[(5.5, 0), (5.5, 6), (0, 6), (0, 4)]]}, _arrow((-4, 0), (4, 0)),
                       _turned(SPRING_SET, lambda x, y: (y, -x))),  # level, to the right
    "check": CHECK,
    "pilot_check": {"lines": [*CHECK["lines"][:1], [(0, 1.84), (0, 6)], [(0, -1.3), (0, -6)], _box(-3.5, -3.5, 3.5, 3.5)], "rings": CHECK["rings"]},
    "restrictor": _plus({"lines": [[(0, -5), (0, 5)], _arc(-3.4, 0, 2.5, -50, 50), _arc(3.4, 0, 2.5, 130, 230)]}, _arrow((-2.8, 2.8), (2.8, -2.8))),
    "filter": {"lines": [DIAMOND], "dashed": [[(-5, 0), (5, 0)]]},
    "air_filter": {"lines": [DIAMOND, [(-3, 2), (3, 2)]], "dashed": [[(0, -5), (0, 2)]]},  # level, with its water trap
    "cooler": _plus({"lines": [DIAMOND, [(0, -5), (0, 5)]]}, _arrow((0, 0), (-5, 0)), _arrow((0, 0), (5, 0))),
    "lubricator": {"lines": [DIAMOND, [(0, -5), (0, -2.4)]]},
    "gauge": _plus({"rings": [(0, 0, 3.2)]}, _arrow((1.6, 1.6), (-1.7, -1.7))),
    "accumulator": {"lines": [[*_arc(0, -4, 2.5, 180, 360), *_arc(0, 4, 2.5, 0, 180), (-2.5, -4)], [(-2.5, 0), (2.5, 0)], [(-1.2, -4.4), (1.2, -4.4), (0, -2.2), (-1.2, -4.4)]]},
    "shut": {"solid": [[(-1.8, -3), (1.8, -3), (0, 0)], [(-1.8, 3), (1.8, 3), (0, 0)]]},
    "open": {"lines": [[(-1.8, -3), (1.8, -3), (0, 0), (-1.8, -3)], [(-1.8, 3), (1.8, 3), (0, 0), (-1.8, 3)]]},
    "coil": {"lines": [_box(-7, -3, 0, 3), [(-5, 3), (-2, -3)]]},  # at a valve's left side
    "spring": {"lines": [_zig(0, -7, 1.7)]},
    "lever": {"lines": [[(0, 0), (-4, 0)], [(-3.6, 1.8), (-5.2, -4.6)]], "rings": [(-5.4, -5.47, 0.9)]},
}
CYLINDER = {"lines": [_box(-17, -5, 17, 5), [(-13, -5), (-13, 5)], [(-10, -5), (-10, 5)], [(-10, -1.2), (26, -1.2)], [(-10, 1.2), (26, 1.2)], [(26, -1.2), (26, 1.2)]]}


def _motor(solid):
    """It turns both ways: a triangle at each port, pointing inwards."""
    left, right = [[(s * 4.6, -1.8), (s * 4.6, 1.8), (s * 1.6, 0)] for s in (-1, 1)]
    return {"rings": [(0, 0, 5)], **({"solid": [left, right]} if solid else {"lines": [left + left[:1], right + right[:1]]})}


def _places(v):
    """{port: its place on a box}, from the box's middle."""
    if set(v["ports"]) == set(SMALL):
        return {p: (x, -HALF if p == "2" else HALF) for p, x in SMALL.items()}
    return {p: (TOPS[p], -HALF) if p in TOPS and "5" in v["ports"] or p in "AB" else (FEET[p], HALF) for p in v["ports"]}


def _inside(box, places):
    """What is drawn in one box of a valve: arrows, lines that are joined, and a bar at each port that is closed."""
    out, sets = [], []
    for a, b in box:
        hit = [s for s in sets if a in s or b in s]
        sets = [s for s in sets if s not in hit] + [{a, b}.union(*hit)]
    for s in sets:
        if len(s) == 2 and len({places[p][1] for p in s}) == 2:
            a, b = next(q for q in box if set(q) == s)
            out.append(_arrow(places[a], places[b]))
            continue
        xs, level = [places[p][0] for p in s], 2.0 if len(s) == 2 else 0.0
        out.append({"lines": [[places[p], (places[p][0], level)] for p in sorted(s)] + [[(min(xs), level), (max(xs), level)]]})
        out += [{"solid": [_arc(x, level, 0.6, 0, 315, 7)]} for x in sorted(set(xs)) if xs.count(x) == 2]
    for p in sorted(set(places) - set().union(*sets)):
        x, y = places[p]
        foot = y * 0.62
        out.append({"lines": [[(x, y), (x, foot)], [(x - 1.2, foot), (x + 1.2, foot)]]})
    return _plus(*out)


class _Circuit:
    def __init__(self, job, net, page):
        self.job, self.p, self.oil = job, page, job["medium"] == "hydraulic"
        self.by = {}
        for c in net["components"]:
            self.by.setdefault((c["circuit"], c["kind"]), []).append(c)
        self.rail, self.back = [], []

    def take(self, circuit, kind):
        return self.by[circuit, kind].pop(0)

    def draw(self, kind, x, y, turn=None):
        s = SYMBOLS[kind] if isinstance(kind, str) else kind
        self.p.draw(x, y, **(turn(s) if turn else s))

    def tag(self, c, x, y, anchor="start", rating=True):
        self.p.word(c["tag"], x, y, 2.3, anchor, True, "tag")
        if rating and c["rating"]:
            self.p.word(c["rating"], x, y + 2.9, 1.9, anchor, cls="rating")

    def down(self, x, y, rail):
        """A line from a rail."""
        self.p.wire((x, rail), (x, y))
        (self.rail if rail == RAIL else self.back).append(x)

    def valve(self, c, x, y):
        """A directional valve whose position at rest is round (x, y); returns {port: where its line begins}."""
        places, left = _places(c), x - 2 * HALF * c["rest"]
        parts = []
        for k, box in enumerate(c["boxes"]):
            at = left + 2 * HALF * k - x
            s = _plus({"lines": [_box(-HALF, -HALF, HALF, HALF)]}, _inside(box, places))
            parts.append(_turned(s, lambda a, b, at=at: (a + at, b)))
        self.p.draw(x, y, **_plus(*parts))
        for p, (a, b) in places.items():
            right = a > 0 or p == "1" and len(places) == 5
            self.p.word(p, x + a + (0.6 if right else -0.6), y + b + (2 if b > 0 else -2), 1.9, "start" if right else "end", cls="port")
        self.p.word(c["tag"], left - HALF if c["rest"] else x + HALF, y - HALF - 2.2, 2.3, bold=True, cls="tag")
        ends = {"left": (left - HALF, 1, None), "right": (left + 2 * HALF * len(c["boxes"]) - HALF, -1, _mirrored)}
        for side, (at, way, turn) in ends.items():
            what = c[side]
            if what == "lever":
                if side == "left":
                    self.draw("lever", at, y)
                continue
            if what != "spring":
                coil = self.take(c["circuit"], "coil")
                self.draw("coil", at, y + 3, turn)
                self.p.word(coil["tag"], at - way * 3.5, y + 8, 2.3, "middle", True, "tag")
            if what == "spring" or c.get("centred"):
                self.draw("spring", at, y - (2.8 if c.get("centred") else 0), turn)
        return {p: (x + a, y + b) for p, (a, b) in places.items()}

    def throttle(self, c, x, side):
        """On one of a double-acting actuator's two lines, where it throttles what flows back; its check valve stands outside."""
        y, far = THROTTLE, x + side * 7
        self.draw("restrictor", x, y)
        self.draw("check", far, y)
        for s in (-1, 1):
            self.p.wire((x, y + s * 7), (far, y + s * 7), (far, y + s * 5))
        self.tag(c, x - side * 4.2, y, "end" if side > 0 else "start")

    def axis(self, n, a, x):
        p, single, c = self.p, a["kind"] == "single", self.by
        act = self.take(n, "motor" if a["kind"] == "motor" else "cylinder")
        lines = {"A": x - SIDE} if single else {"A": x - SIDE, "B": x + SIDE}
        if a["kind"] == "motor":
            self.draw(_motor(self.oil), x, ACTUATOR)
            for q, s in (("A", -1), ("B", 1)):
                p.wire((x + s * 5, ACTUATOR), (lines[q], ACTUATOR), (lines[q], ACTUATOR + 5))
                p.word(q, x + s * 6, ACTUATOR - 2, 1.9, "middle", cls="port")
        else:
            self.draw(_plus(CYLINDER, {"lines": [[(q + 3.5, w * 4 / 1.6) for q, w in _zig(-13.5, 13.5, 1.6, 8)]]}) if single else CYLINDER, x, ACTUATOR)
        begin = x - (5 if a["kind"] == "motor" else 17)
        p.word(a["name"], begin, ACTUATOR - 14.5, _fit(a["name"], 2.6, 40), bold=True, cls="name")
        self.tag(act, begin, ACTUATOR - 10.8)
        for q in c.get((n, "switch"), ()):
            at = x + (26 if q["at"] == "retracted" else 31)
            p.draw(at, ACTUATOR, lines=[[(0, -5), (0, -2)]])
            p.word(q["tag"], at + (0.6 if q["at"] == "retracted" else -0.6), ACTUATOR - 7, 1.9, "end" if q["at"] == "retracted" else "start", True, "tag")
        slowed = {("A" if single or t["slows"] == "retract" else "B"): t for t in c.get((n, "throttle"), ()) if not single}
        both = c.get((n, "throttle"), []) if single else []
        for q, at in lines.items():
            stops = [ACTUATOR + 5]
            if q in slowed:
                self.throttle(slowed[q], at, -1 if q == "A" else 1)
                stops += [THROTTLE - 5, THROTTLE + 5]
            for k, t in enumerate(both):  # a single-acting cylinder has them one below the other
                self.single_throttle(t, at, THROTTLE - 6 + 24 * k)
                stops += [THROTTLE - 11 + 24 * k, THROTTLE - 1 + 24 * k]
            if a.get("hold"):
                h = self.take(n, "pilot_check")
                self.draw("pilot_check", at, HOLD)
                self.tag(h, at + (-4.5 if q == "A" else 4.5), HOLD, "end" if q == "A" else "start")
                stops += [HOLD - 6, HOLD + 6]
            stops.append(VALVE - 16)
            for y0, y1 in zip(stops[::2], stops[1::2]):
                p.wire((at, y0), (at, y1))
        if a.get("hold"):
            low = HOLD + 11
            p.wire((x - SIDE + 3.5, HOLD - 2), (x + 3, HOLD - 2), (x + 3, low), (x + SIDE, low), kind="pilot")
            p.wire((x + SIDE - 3.5, HOLD + 2), (x - 3, HOLD + 2), (x - 3, low), (x - SIDE, low), kind="pilot")
        ports = self.valve(self.take(n, "valve"), x, VALVE)
        names = fluidnet.port_names(self.job["medium"], a["valve"])
        for q, at in lines.items():
            px, py = ports[names[q]]
            p.wire((at, VALVE - 16), (at, VALVE - 13), (px, VALVE - 13), (px, py))
        self.down(*ports[names["P"]], RAIL)
        for q in ("T", "T2"):
            if q in names and self.oil:
                self.down(*ports[names[q]], RETURN)
            elif q in names:
                px, py = ports[names[q]]
                p.wire((px, py), (px, py + 7))
                self.draw("exhaust", px, py + 7)
                self.tag(self.take(n, "exhaust"), px + (-2.2 if px < x else 2.2), py + 8, "end" if px < x else "start")

    def single_throttle(self, c, x, y):
        far = x + 7
        self.draw("restrictor", x, y)
        self.draw("check", far, y, None if c["slows"] == "retract" else _over)
        for s in (-1, 1):
            self.p.wire((x, y + s * 7), (far, y + s * 7), (far, y + s * 5))
        self.tag(c, x - 4.2, y, "end")

    def hydraulic_supply(self):
        p, x = self.p, 40.0
        pump, m, check, relief, tank = self.take(0, "pump"), self.take(0, "electric_motor"), self.take(0, "check"), self.take(0, "relief"), self.take(0, "tank")
        self.down(x, 200, RAIL)
        self.draw("check", x, 205)
        self.tag(check, x - 3.5, 205, "end")
        p.wire((x, 210), (x, 221))
        self.draw("pump", x, 226)
        self.tag(pump, x + 6.5, 225)
        self.draw("electric_motor", x - 14, 226)
        p.word("M", x - 14, 226, 3, "middle", cls="inside")
        self.tag(m, x - 19, 225, "end")
        self.tank(x, 231, 247)
        self.tag(tank, x + 5, 249)
        x = 74
        self.down(x, 203, RAIL)
        self.draw("relief", x, 210)
        self.tag(relief, x + 11, 209)
        self.tank(x, 217, 229)
        x = 104
        self.down(x, 199.8, RAIL)
        self.draw("gauge", x, 203)
        self.tag(self.take(0, "gauge"), x + 4.5, 203)
        x = 126
        self.down(x, 200, RETURN)
        low = 200
        for kind in ("cooler", "filter"):
            if (0, kind) in self.by:
                self.draw(kind, x, low + 5)
                self.tag(self.take(0, kind), x + 6, low + 4)
                p.wire((x, low + 10), (x, low + 16))
                low += 16
        self.tank(x, low - 4, low + 6)
        if (0, "accumulator") in self.by:
            x, y = 158.0, 220.0
            first, drain = self.take(0, "shutoff"), self.take(0, "shutoff")
            self.down(x, 203, RAIL)
            self.draw("open", x, 206)
            self.tag(first, x - 3, 206, "end")
            p.wire((x, 209), (x, 229))
            p.wire((x, y), (x + 16, y), (x + 16, y - 3.5))
            self.draw("accumulator", x + 16, y - 10)
            self.tag(self.take(0, "accumulator"), x + 20, y - 10)
            self.draw("shut", x, 232)
            self.tag(drain, x - 3, 232, "end")
            self.tank(x, 235, 247)

    def tank(self, x, y0, y):
        self.p.wire((x, y0), (x, y - 4))
        self.draw("tank", x, y)

    def air_supply(self):
        p, y = self.p, 222.0
        source, valve = self.take(0, "source"), self.take(0, "valve")
        self.draw("source", 30, y + 14)
        self.tag(source, 26.6, y + 7.4)
        p.word(source["what"], 26.6, y + 19, 1.9, cls="name")
        ports = self.valve(valve, 62, y)
        px, py = ports["1"]
        p.wire((30, y + 14), (px, y + 14), (px, py))
        px, py = ports["3"]
        p.wire((px, py), (px, py + 7))
        self.draw("exhaust", px, py + 7)
        self.tag(self.take(0, "exhaust"), px + 2.2, py + 8)
        px, py = ports["2"]
        level = y - 14
        p.wire((px, py), (px, level), (91, level))
        self.draw("air_filter", 96, level)
        self.tag(self.take(0, "filter"), 96, level + 8, "middle")
        p.wire((101, level), (117, level))
        self.draw("regulator", 124, level)
        self.tag(self.take(0, "regulator"), 128.5, level - 8.5)
        end = 170 if (0, "lubricator") in self.by else 176
        p.wire((131, level), (end - 5 if end == 170 else end, level), *(() if end == 170 else ((end, RAIL),)))
        p.wire((148, level), (148, level + 6))
        self.draw("gauge", 148, level + 9.2)
        self.tag(self.take(0, "gauge"), 152.5, level + 9)
        if end == 170:
            self.draw("lubricator", 170, level)
            self.tag(self.take(0, "lubricator"), 170, level + 8, "middle")
            p.wire((175, level), (184, level), (184, RAIL))
        self.rail.append(176 if end == 176 else 184)

    def rails(self):
        for y, at, name in ((RAIL, self.rail, "P" if self.oil else "Air"), (RETURN, self.back, "T")):
            if len(at) > 1:
                self.p.wire((min(at), y), (max(at), y))


def sheets(job, net):
    """[{"name", "file", "kind", "svg"}] in the order they are bound."""
    pages = []

    class Binder:
        def page(self, kind, title):
            pages.append(elecsheet._Page(kind, title, len(pages) + 1))
            return pages[-1]
    binder, oil = Binder(), job["medium"] == "hydraulic"
    p = binder.page("circuit", ("Hydraulic" if oil else "Pneumatic") + " circuit diagram")
    c = _Circuit(job, net, p)
    pitch = min(76.0, (RIGHT - LEFT) / len(job["axes"]))
    for n, a in enumerate(job["axes"], 1):
        c.axis(n, a, LEFT + 32 + pitch * (n - 1))
    (c.hydraulic_supply if oil else c.air_supply)()
    c.rails()
    p.word(NOTE if oil else AIR_NOTE, LEFT - 4, elecsheet.H - elecsheet.EDGE - 3, 1.9, cls="note")
    for name, title, table in tables(job, net):
        elecsheet._Set._list(binder, name, title, table)
    out = []
    for q in pages:
        out.append({"name": q.title, "file": f"drawing-{q.kind}-1.svg", "kind": q.kind, "svg": elecsheet._svg(q, {**job, "panel": job["circuit"]}, len(pages))})
    return out


def _said(v, unit):
    return "" if v is None else f"{v:.3g} {unit}" if v < 100 else f"{v:.0f} {unit}"


def tables(job, net):
    """[(the file's name, its title, [the headings, a row, ...])]"""
    parts = [["Tag", "What it is", "Size or setting"]] + [[c["tag"], c["what"], c["rating"]] for c in net["components"]]
    axes = [["Tag", "Name", "Extends or turns with", "Retracts with", "Speed out", "Speed back"]]
    for a in net["axes"]:
        turn = "torque_nm" in a
        axes.append([a["tag"], a["name"], _said(a.get("torque_nm" if turn else "push_kn"), "Nm" if turn else "kN"), _said(a.get("torque_nm" if turn else "pull_kn"), "Nm" if turn else "kN"),
                     _said(a.get("turns_min" if turn else "out_mm_s"), "1/min" if turn else "mm/s"), _said(a.get("turns_min" if turn else "in_mm_s"), "1/min" if turn else "mm/s")])
    return [("components", "Components", parts), ("axes", "What each axis can do, without losses", axes)]


def write_lists(job, net, folder):
    for name, _, table in tables(job, net):
        with open(folder / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(table)
