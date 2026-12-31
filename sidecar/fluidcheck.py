"""Operates a hydraulic or pneumatic circuit and says what it does wrong. It knows the symbols (what a check valve, a throttle or a valve's box lets through)
and the job, and nothing of how the circuit was made. A component: {"tag", "kind", "ports": {port: line}}, valves with "boxes" (what each position joins, from
left to right), "rest" (the position drawn on its lines), "left" and "right" (what moves it: a coil's tag, "spring" or "lever")."""

FORWARD = {"check", "regulator"}  # flow only from in to out
BOTH = {"filter", "cooler", "lubricator"}


class Circuit:
    def __init__(self, components):
        self.all = list(components)
        self.by = {c["tag"]: c for c in self.all}
        self.source = next((c for c in self.all if c["kind"] in ("pump", "source")), None)
        self.sinks = {c["ports"]["in"] for c in self.all if c["kind"] in ("tank", "exhaust")}

    def of(self, *kinds):
        return [c for c in self.all if c["kind"] in kinds]

    def position(self, v, coils):
        if v["left"] in coils and v["right"] not in coils:
            return 0
        if v["right"] in coils and v["left"] not in coils:
            return len(v["boxes"]) - 1
        return v["rest"]

    def ways(self, coils, live):
        """[(from, to, component, whether it is throttled)] that are open now. live: the lines under pressure, which open pilot-operated check valves."""
        out = []
        for c in self.all:
            p, kind = c["ports"], c["kind"]
            if kind == "valve":
                for a, b in c["boxes"][self.position(c, coils)]:
                    out += [(p.get(a), p.get(b), c, False), (p.get(b), p.get(a), c, False)]
            elif kind in FORWARD or kind == "pilot_check":
                out.append((p["in"], p["out"], c, False))
                if kind == "pilot_check" and p.get("pilot") in live:
                    out.append((p["out"], p["in"], c, False))
            elif kind in BOTH or kind == "shutoff" and c.get("open"):
                out += [(p["in"], p["out"], c, False), (p["out"], p["in"], c, False)]
            elif kind == "throttle":
                out += [(p["in"], p["out"], c, False), (p["out"], p["in"], c, True)]
        return out

    @staticmethod
    def reach(start, ways):
        """{line: the way it was reached by, or None at the start}."""
        got, todo = {start: None}, [start]
        while todo:
            at = todo.pop(0)
            for w in ways:
                if w[0] == at and w[1] is not None and w[1] not in got:
                    got[w[1]] = w
                    todo.append(w[1])
        return got

    def run(self, coils):
        """(the ways that are open, the lines under pressure and how it gets there, whether the pump's flow runs straight back)."""
        start, live = self.source["ports"]["out"], {}
        while True:
            ways = self.ways(coils, live)
            now = self.reach(start, ways)
            idle = any(q in self.sinks for q in now)
            if idle:
                now = {}
            if now.keys() == live.keys():
                return ways, now, idle
            if len(now) < len(live):  # it can't settle: a check valve that closes itself
                return ways, now, idle
            live = now


def _back(got, end):
    """The ways taken from the start to a line."""
    out = []
    while got.get(end):
        out.append(got[end])
        end = got[end][0]
    return out[::-1]


def _move(circuit, coils, inlet, outlet):
    """(whether the inlet is under pressure, the outlet drained, the throttled ways of the flow in and of the flow out, whether the pump idles)."""
    ways, live, idle = circuit.run(coils)
    drain = circuit.reach(outlet, ways) if outlet else {}
    sink = next((q for q in drain if q in circuit.sinks), None)
    slowed = lambda path: [w[2]["tag"] for w in path if w[3]]  # noqa: E731
    return inlet in live if inlet else False, sink is not None, slowed(_back(live, inlet)) if inlet in live else [], slowed(_back(drain, sink)) if sink else [], idle


def _supply(c, job):
    out = []
    if c.source is None:
        return ["there is no pump or source"]
    if not c.sinks:
        out.append("nothing leads back to a tank or into the open")
    straight = [w for w in c.ways((), ()) if w[2]["circuit"] == 0]
    line = c.reach(c.source["ports"]["out"], straight)
    if not any(v["ports"].get("P", v["ports"].get("1")) in line for v in c.of("valve") if v["circuit"]):
        out.append("the pump's flow gets to no valve" if job["medium"] == "hydraulic" else "the air gets to no valve")
    if job["medium"] == "hydraulic":
        relief = c.of("relief")
        if not relief:
            out.append("the pump has no relief valve")
        for r in relief:
            if r["ports"]["in"] not in line:
                out.append(f"{r['tag']} isn't on the pump's pressure line, so it protects nothing")
            if r["ports"]["out"] not in c.sinks:
                out.append(f"{r['tag']} doesn't open to the tank")
        if c.source["ports"].get("in") not in c.sinks:
            out.append("the pump doesn't draw from the tank")
    return out + (_oil if job["medium"] == "hydraulic" else _air)(c, job)


def _inlets(c):
    """The lines that feed the axes' valves."""
    return {v["ports"].get("P", v["ports"].get("1")) for v in c.of("valve") if v["circuit"]}


def _gauge(c, line, where):
    gauges = c.of("gauge")
    return [] if any(g["ports"]["in"] in line for g in gauges) else [f"the pressure gauge isn't on the {where}" if gauges else "there is no pressure gauge"]


def _oil(c, job):
    """The rest of a hydraulic power unit: what cleans and cools the oil, and an accumulator that can be shut off, emptied and never overfilled."""
    s, ways, inlets = job["supply"], c.ways((), ()), _inlets(c)
    fed = c.reach(c.source["ports"]["out"], [w for w in ways if w[2]["circuit"] == 0])
    out = _gauge(c, fed, "pressure line")
    kinds = ["filter"] + (["cooler"] if s.get("cooler") else [])
    for v in c.of("valve"):
        got = c.reach(v["ports"].get("T"), [w for w in ways if w[2]["circuit"] == 0])
        sink = next((q for q in got if q in c.sinks), None)
        passed = {w[2]["kind"] for w in _back(got, sink)}
        out += [f"the oil from {v['tag']} doesn't pass the {k}" for k in kinds if k not in passed]
    stores = c.of("accumulator")
    if ("accumulator_l" in s) != bool(stores):
        out.append("there is no accumulator" if not stores else "there is an accumulator that nobody asked for")
    for q in stores:
        at = q["ports"]["in"]
        cocks = [(v, (set(v["ports"].values()) - {at}).pop()) for v in c.of("shutoff") if at in v["ports"].values() and len(set(v["ports"].values())) == 2]
        joined = [far for v, far in cocks if v.get("open") and far in inlets]
        if not joined:
            out.append(f"accumulator {q['tag']} isn't joined to the pressure line by a shut-off valve that is open")
        if not any(not v.get("open") and far in c.sinks for v, far in cocks):
            out.append(f"accumulator {q['tag']} can't be emptied into the tank by a valve that is closed")
        near = {at, *(line for far in joined for line in c.reach(far, [w for w in ways if w[2]["circuit"] == 0]))}
        out += [f"{r['tag']} doesn't protect accumulator {q['tag']}" for r in c.of("relief") if r["ports"]["in"] not in near]
    return out


def _vents(v, c):
    """Whether a shut-off valve lets the air in as drawn, and in another position shuts it off and empties what stands behind it."""
    supply, p = c.source["ports"]["out"], v["ports"]
    boxes = [[{p.get(a), p.get(b)} for a, b in box] for box in v["boxes"]]
    behind = {line for pair in boxes[v["rest"]] if supply in pair for line in pair - {supply}}
    return any(not any(supply in pair for pair in box) and any(pair & behind and pair & c.sinks for pair in box) for k, box in enumerate(boxes) if k != v["rest"])


def _air(c, job):
    """The rest of an air supply: shut-off valve, filter, regulator and lubricator in this order, and a shut-off valve that vents the circuit."""
    out, asked = [], ["valve", "filter", "regulator"] + (["lubricator"] if job["supply"].get("lubricator") else [])
    inlets, own = _inlets(c), [w for w in c.ways((), ()) if w[2]["circuit"] == 0]
    got = c.reach(c.source["ports"]["out"], own)
    for line in sorted(filter(None, inlets)):
        passed = [w[2]["kind"] for w in _back(got, line)] if line in got else asked
        if passed != asked:
            out.append(f"the air passes {', '.join(passed) or 'nothing'} on its way to the valves, not {', '.join(asked)}")
    after = {line for q in c.of("regulator") for line in c.reach(q["ports"]["out"], [w for w in own if w[2]["kind"] != "regulator"])}
    out += _gauge(c, after, "regulated side")
    out += [f"{v['tag']} doesn't vent the circuit when it shuts off the air" for v in c.of("valve") if v["circuit"] == 0 and not _vents(v, c)]
    return out


def _loose(c):
    """Ports whose line leads to nothing else."""
    ends = {}
    for q in c.all:
        for port, line in q["ports"].items():
            ends.setdefault(line, []).append((q["tag"], port))
    return [f"port {v[0][1]} of {v[0][0]} leads nowhere" for v in ends.values() if len(v) == 1]


def _axis(c, n, a):
    out, who = [], f"axis {n}, {a['name']}"
    act, valve = next((q for q in c.of("cylinder", "motor") if q["circuit"] == n), None), next((q for q in c.of("valve") if q["circuit"] == n), None)
    if act is None or valve is None:
        return [f"{who}: it has no " + ("cylinder or motor" if act is None else "directional valve")]
    A, B = act["ports"].get("A"), act["ports"].get("B")
    if A is None:
        return [f"{who}: nothing is joined to its port A"]
    centred, slow = a["valve"].endswith("/3"), set(a.get("throttle", ()))
    coils = {"extend": (f"{n}M1",), "retract": (f"{n}M2",) if centred or a.get("coils") == 2 else ()}
    if coils["extend"][0] not in (valve["left"], valve["right"]) or coils["retract"] and coils["retract"][0] not in (valve["left"], valve["right"]):
        out.append(f"{who}: its valve lacks coil " + " or ".join((*coils["extend"], *coils["retract"])))
    if not coils["retract"] and "spring" not in (valve["left"], valve["right"]):
        out.append(f"{who}: nothing brings its valve back")
    for move, on in coils.items():
        inlet, outlet = (A, B) if move == "extend" else (B, A)
        fed, drained, slow_in, slow_out, idle = _move(c, on, inlet, outlet)
        name = f"with {on[0]} on" if on else f"with {coils['extend'][0]} off"
        if inlet and not fed:
            out.append(f"{who}: {name} no pressure gets to the side that makes it {move}" + (", for the flow runs back to the tank" if idle else ""))
        if outlet and not drained:
            out.append(f"{who}: {name} the other side can't empty, so it can't {move}")
        if outlet and _move(c, on, outlet, None)[0]:
            out.append(f"{who}: {name} both sides are under pressure" if inlet else f"{who}: {name} it stays under pressure")
        got = slow_in if a["kind"] == "single" and move == "extend" else slow_out
        if (move in slow) != bool(got):
            out.append(f"{who}: " + (f"no throttle slows it when it {move}s" if move in slow else f"a throttle ({', '.join(got)}) slows it when it {move}s, which nobody asked for"))
        elif slow_in and a["kind"] != "single":
            out.append(f"{who}: a throttle ({', '.join(slow_in)}) stands in the flow to it when it {move}s, not in the flow from it")
    if centred:
        out += _middle(c, who, a, A, B)
    return out


def _middle(c, who, a, A, B):
    """What the valve does in its middle position."""
    out, centre = [], a["centre"]
    idle = c.run(())[2]
    if idle != (centre in ("tandem", "open")):
        out.append(f"{who}: at rest the pump's flow " + ("runs back to the tank, which no centre asked for" if idle else "doesn't run back to the tank"))
    for side, line in (("A", A), ("B", B)):
        fed, drained = _move(c, (), line, line)[:2]
        if fed:
            out.append(f"{who}: at rest its side {side} is under pressure")
        if drained != (centre in ("float", "open") and not a.get("hold")):
            out.append(f"{who}: at rest its side {side} " + ("empties, so it doesn't hold" if drained else "is shut in"))
    return out


def behaviour(components, job):
    c = Circuit(components)
    out = _supply(c, job)
    if c.source is None:
        return out
    out += _loose(c)
    for n, a in enumerate(job["axes"], 1):
        out += _axis(c, n, a)
    return out
