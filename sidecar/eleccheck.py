"""The check's own reading of an electrical diagram: it operates the circuits as they are drawn (buttons, trips, timers, breakers) and sees which phases reach
which motor, whether anything is ever short-circuited, and whether each lamp tells the truth. Shares no code with elecnet.py or elecsheet.py."""

PHASES = ("L1", "L2", "L3")
CLOSED_AT_REST = ("nc", "button_nc", "estop", "nc_delay")
CONTACTS = ("no", "nc", "button_no", "button_nc", "estop", "no_delay", "nc_delay")


class Operator:
    """The panel under power. kinds: [(what a symbol is, its tag, its pins)]; at: {(tag, pin): its potential}."""

    def __init__(self, kinds, at):
        names = {n: k for k, n in enumerate(dict.fromkeys(at.values()))}
        self.size = len(names)
        self.on = {t for k, t, _ in kinds if k in ("switch", "breaker")}
        self.worked, self.picked, self.done, self.cut, self.shorts = set(), set(), set(), set(), []
        self.parts = [(k, t, tuple(names[at[t, p]] for p in pins)) for k, t, pins in kinds]
        self.pins = {q: names[n] for q, n in at.items()}
        self.settle()

    def _closed(self, kind, tag):
        if kind in ("switch", "breaker"):
            return tag in self.on
        if kind == "contactor":
            return tag in self.picked
        if kind in ("heater", "fuse", "link"):
            return tag not in self.cut
        if kind in CONTACTS:
            moved = tag in self.done if kind.endswith("delay") else tag in self.picked or tag in self.worked
            return moved != (kind in CLOSED_AT_REST)
        return False

    def _flow(self):
        """Which potentials are joined now, and what feeds each: {root: {"L1", ...}}."""
        up = list(range(self.size))

        def root(k):
            while up[k] != k:
                up[k] = up[up[k]]
                k = up[k]
            return k
        for kind, tag, nets in self.parts:
            if self._closed(kind, tag):
                up[root(nets[0])] = root(nets[1])
        self.root = [root(k) for k in range(self.size)]
        self.fed = {}
        for (tag, pin), k in self.pins.items():
            if tag == "-X0":
                self.fed.setdefault(self.root[k], set()).add(pin)
        for kind, tag, nets in self.parts:
            if kind in ("transformer", "power_supply"):
                a, b = (self.fed.get(self.root[k], set()) for k in nets[:2])
                if len(a & set(PHASES)) == 1 and len(b & set(PHASES)) == 1 and a != b:
                    self.fed.setdefault(self.root[nets[2]], set()).add("live")
                    self.fed.setdefault(self.root[nets[3]], set()).add("back")
        for v in self.fed.values():
            if len(v - {"PE"} if "back" in v else v) > 1:
                self.shorts.append(" and ".join(sorted(v)))

    def _under_power(self, nets):
        a, b = (self.fed.get(self.root[k], set()) for k in nets)
        return ("live" in a and "back" in b) or (bool(a & set(PHASES)) and "N" in b)

    def settle(self):
        for _ in range(60):
            self._flow()
            new = {t for k, t, nets in self.parts if k == "coil" and self._under_power(nets)}
            self.timing = {t for k, t, nets in self.parts if k == "timer" and self._under_power(nets)}
            done = self.done & self.timing
            if new == self.picked and done == self.done:
                return self
            self.picked, self.done = new, done
        self.shorts.append("a contactor chatters")
        return self

    def wait(self):
        """Every timer that runs has run out."""
        self.done = set(self.timing)
        return self.settle()

    def work(self, *tags):
        self.worked |= set(tags)
        return self.settle()

    def rest(self, *tags):
        self.worked -= set(tags)
        return self.settle()

    def feeds(self, tag, *pins):
        """What reaches each of these pins."""
        return [self.fed.get(self.root[self.pins[tag, p]], set()) if (tag, p) in self.pins else {"no such terminal"} for p in pins]

    def joined(self, tag, *pins):
        return len({self.root[self.pins[tag, p]] for p in pins}) == 1

    def lit(self, tag):
        return any(k == "lamp" and t == tag and self._under_power(nets) for k, t, nets in self.parts)


def behaviour(kinds, at, job):
    """What the circuits do otherwise than the job says."""
    out, feeders = [], {f["tag"]: (n, f) for n, f in enumerate(job["feeders"], 1)}
    try:
        for f in job["feeders"]:
            out += _feeder(kinds, at, job, feeders, f["tag"])
    except KeyError as exc:
        out.append(f"the circuits lack {exc}")
    return list(dict.fromkeys(out))


def _ends(f, n):
    if f["kind"] == "outgoing":
        return f"-E{n}", ((f["phase"], "N") if "phase" in f else (*PHASES, "N") if f.get("neutral") else PHASES)
    return f"-M{n}", (("U1", "V1", "W1") if f["kind"] == "star_delta" else ("U", "V", "W"))


def _one(sets):
    """The one thing that feeds each pin, or None where that isn't so."""
    return tuple(next(iter(s)) if len(s) == 1 else None for s in sets)


def _feeder(kinds, at, job, feeders, tag):
    out, (n, f) = [], feeders[tag]
    motor, pins = _ends(f, n)

    def fresh():
        """Everything switched on, nothing pressed, every condition from outside fulfilled."""
        op = Operator(kinds, at)
        ready = [w["tag"] for q in job["feeders"] for w in q.get("interlocks", ()) if w.get("contact") == "no"]
        return op.work(*ready)

    def running(op, t):
        k, g = feeders[t]
        return all(s & set(PHASES) for s in op.feeds(*_named(g, k)))

    def dead(op, t):
        k, g = feeders[t]
        return not any(s - {"PE"} for s in op.feeds(*_named(g, k)))

    def _named(g, k):
        m, p = _ends(g, k)
        return (m, *p)

    def start(op, t, button=2):
        """As someone would: first the motors that this one waits for."""
        k, g = feeders[t]
        for w in g.get("interlocks", ()):
            if w.get("when") == "running" and not running(op, w["feeder"]):
                start(op, w["feeder"])
        if isinstance(g.get("start"), dict):
            return op.work(g["start"]["tag"])
        return op.work(f"-S{k}.{button}").rest(f"-S{k}.{button}")

    def shorted(op, when):
        if op.shorts:
            out.append(f"{tag}: {when}: {op.shorts[0]}" + ("" if "chatters" in op.shorts[0] else " are joined, a short circuit"))
            op.shorts.clear()
    op = fresh()
    if not {"PE"} <= op.feeds(motor, "PE")[0] <= {"PE", "back"}:
        out.append(f"{tag}: {motor}'s protective conductor doesn't come from PE")
    if f["kind"] == "outgoing":
        if _one(op.feeds(motor, *pins)) != pins:
            out.append(f"{tag} gets {_one(op.feeds(motor, *pins))}, not {pins}")
        op.on.discard(f"-Q{n}")
        if not all(s <= {"N"} for s in op.settle().feeds(motor, *pins)):
            out.append(f"{tag} isn't behind its breaker -Q{n}")
        shorted(op, "switched on")
        return out
    if not all(dead(op, t) for t, (_, g) in feeders.items() if g["kind"] != "outgoing") or op.picked:
        out.append(f"{tag}: a motor runs before anything is started")
    shorted(op, "at rest")
    lamp = {q: f"-P{n}.{k}" for k, q in ((1, "running"), (2, "tripped")) if q in f.get("lamps", ())}
    if any(op.lit(v) for v in lamp.values()):
        out.append(f"{tag}: a lamp is lit at rest")

    needs, todo = set(), [tag]
    while todo:
        t = todo.pop()
        if t not in needs:
            needs.add(t)
            todo += [w["feeder"] for w in feeders[t][1].get("interlocks", ()) if w.get("when") == "running"]

    def turns(op):
        return _one(op.feeds(motor, *pins))
    for button, way in ((2, PHASES), (3, None)) if f["kind"] == "reversing" else ((2, PHASES),):
        which = {2: "started", 3: "started in reverse"}[button]
        op = start(fresh(), tag, button)
        got = turns(op)
        if None in got or set(got) != set(PHASES) or (got != PHASES if way else sum(a != b for a, b in zip(got, PHASES)) != 2):
            out.append(f"{tag}: {which}, {motor} gets {', '.join(v or 'nothing or too much' for v in got)}")
            continue
        if any(running(op, t) != (t in needs) for t, (_, g) in feeders.items() if g["kind"] != "outgoing"):
            out.append(f"{tag}: {which}, another motor runs or stops with it")
        if f["kind"] == "star_delta":
            second = ("U2", "V2", "W2")
            if not op.joined(motor, *second) or any(op.feeds(motor, *second)):
                out.append(f"{tag} doesn't start in star")
            op.wait()
            if _one(op.feeds(motor, *second)) != ("L2", "L3", "L1") or turns(op) != PHASES:
                out.append(f"{tag} doesn't change over to delta: its windings end at {', '.join(v or 'nothing or too much' for v in _one(op.feeds(motor, *second)))}")
        if op.wait() and not running(op, tag):
            out.append(f"{tag} doesn't keep running")
        if "running" in lamp and not op.lit(lamp["running"]):
            out.append(f"{tag}: the lamp {lamp['running']} isn't lit while it runs")
        if "tripped" in lamp and op.lit(lamp["tripped"]):
            out.append(f"{tag}: the lamp {lamp['tripped']} is lit while it runs")
        shorted(op, which)
        if f["kind"] == "reversing":
            before = turns(op)
            op.work(f"-S{n}.{5 - button}").rest(f"-S{n}.{5 - button}")
            if turns(op) != before:
                out.append(f"{tag} changes direction, or stops, when the other button is pressed while it runs")
            shorted(op, "the other direction pressed while it runs")

        # everything that has to stop it, and nothing may start it again but its own button
        by_contact = f["start"]["tag"] if isinstance(f.get("start"), dict) else None
        stops = [(f"-F{n}", "its overload relay trips", True), *([(f"-S{n}.1", "stop is pressed", True)] if not by_contact else [(by_contact, "its start contact opens", False)]),
                 *([("-S0", "the emergency stop is pressed", True)] if job["control"].get("emergency_stop", True) else []),
                 *((w["tag"], f"{w['tag']} {'closes no more' if w.get('contact') == 'no' else 'opens'}", w.get("contact") != "no") for w in f.get("interlocks", ()) if "tag" in w)]
        for what, when, works in stops:
            op = start(fresh(), tag, button).wait()
            (op.work if works else op.rest)(what)
            if not dead(op, tag):
                out.append(f"{tag} runs on when {when}")
            if "running" in lamp and op.lit(lamp["running"]):
                out.append(f"{tag}: the lamp {lamp['running']} is lit when it has stopped")
            if "tripped" in lamp and op.lit(lamp["tripped"]) != (what == f"-F{n}"):
                out.append(f"{tag}: the lamp {lamp['tripped']} {'is' if op.lit(lamp['tripped']) else 'is not'} lit when {when}" if what != "-S0" else f"{tag}: the lamp {lamp['tripped']} is lit though nothing tripped")
            (op.rest if works else op.work)(what)
            if not by_contact and not dead(op, tag):
                out.append(f"{tag} starts again by itself after {when}")
            shorted(op, when)
        for w in f.get("interlocks", ()):
            if w.get("when") == "running":
                op = start(fresh(), tag, button).wait()
                k, g = feeders[w["feeder"]]
                op.rest(g["start"]["tag"]) if isinstance(g.get("start"), dict) else op.work(f"-S{k}.1").rest(f"-S{k}.1")
                if not dead(op, tag):
                    out.append(f"{tag} runs on when {w['feeder']} stops")
            elif w.get("when") == "stopped":
                op = start(fresh(), w["feeder"])
                was = running(op, w["feeder"])
                if was and running(start(op, tag, button), tag) and running(op, w["feeder"]):
                    out.append(f"{tag} starts although {w['feeder']} runs")
        for what, name in ((f"-Q{n}", "breaker"), (f"-F{n}", "overload relay")):
            op = start(fresh(), tag, button).wait()
            op.on.discard(what)
            op.cut.add(what)
            if not dead(op.settle(), tag):
                out.append(f"{motor}'s current doesn't go through its {name} {what}")
        for w in (w for w in f.get("interlocks", ()) if "tag" in w):
            op = fresh()
            (op.rest if w.get("contact") == "no" else op.work)(w["tag"])
            if not dead(start(op, tag, button), tag):
                out.append(f"{tag} can be started although {w['tag']} forbids it")
    return out
