"""The circuits an electrical diagram job stands for: every device with its terminals, every potential with its number, and from those the wires, terminals,
cables and parts. elecsheet.py draws them; eleccheck.py reads the drawing back and operates it without this file. Pure Python.

Numbers of potentials: L1 L2 L3 N PE before the main switch, 1L1 1L2 1L3 on the busbars, 1 to 9 in the control supply (0: its earthed side); in feeder n,
n11 to n13 behind the breaker, n21 behind the contactor, n31 behind the overload relay, n41 the second end of a star-delta motor's windings, n51 on control."""

PHASES = ("L1", "L2", "L3")
MOST = 8  # contacts a contactor can take besides its main ones: one block of four on it and two beside it
IN_SERIES = 9  # what fits one above the other on a control sheet, coil and all


def lamps(f):
    return [q for q in ("running", "tripped") if q in f.get("lamps", ())]


class _Net:
    def __init__(self, job):
        self.job, self.symbols, self.points, self.terminals, self.trees, self.contacts, self.numbers = job, [], {}, [], [], {}, {}
        self.places = {"-X1": 0, "-X2": 0}
        self.main = {}  # {feeder's tag: its contactors that say it runs}

    def add(self, kind, tag, pins, nets, **more):
        """One symbol. field: its wires leave the panel through terminals of a strip and a cable."""
        q = {"kind": kind, "tag": tag, "pins": tuple(pins), "nets": tuple(nets), **more}
        q["terminals"] = [None] * len(pins)
        for k, (pin, net) in enumerate(zip(pins, nets)):
            at = (tag, pin)
            if q.get("strip"):
                strip = q["strip"]
                if net == "PE":
                    name = f"PE{q['feeder']}"
                else:
                    self.places[strip] += 1
                    name = str(self.places[strip])
                q["terminals"][k] = (strip, name)
                self.terminals.append({"strip": strip, "terminal": name, "number": net, "to": at, "cable": q["cable"]})
                at = (strip, name)
            if at not in self.points.setdefault(net, []):
                self.points[net].append(at)
        self.symbols.append(q)
        return q

    def contact(self, tag, no):
        """The next free contact of a contactor: (kind, its pins). The first digit is its place, the second says what it does."""
        n = self.contacts.setdefault(tag, 0) + 1
        if n > MOST:
            raise ValueError(f"{tag} would need more than {MOST} contacts besides its main ones: ask for fewer lamps or motors that wait for it")
        self.contacts[tag] = n
        return ("no", (f"{n}3", f"{n}4")) if no else ("nc", (f"{n}1", f"{n}2"))

    def number(self, n):
        self.numbers[n] = self.numbers.get(n, 50) + 1
        if self.numbers[n] > 99:
            raise ValueError(f"feeder {n} would need more than 49 numbers on its control circuit")
        return f"{n}{self.numbers[n]}"


def _supply(net):
    s, c = net.job["supply"], net.job.get("control")
    ends = (*PHASES, *(("N",) if s.get("neutral") else ()), "PE")
    net.add("supply", "-X0", ends, ends, fn=s["from"], rating=f"{s['voltage_v']:g} V {s['frequency_hz']} Hz")
    for k, p in enumerate(PHASES):
        net.add("switch", "-Q0", (str(2 * k + 1), str(2 * k + 2)), (p, "1" + p), fn="Main switch", rating=f"{s['main_switch_a']:g} A")
    net.back = None
    if c is None:
        return
    rated, stop = f"{c['breaker_a']:g} A", c.get("emergency_stop", True)
    if c["source"] == "phase":
        live, net.back = "2" if stop else "3", "N"
        net.add("breaker", "-Q91", ("1", "2"), ("1L1", live), fn="Control supply", rating=rated)
    else:
        net.back = "0"
        for k, p in enumerate(PHASES[:2]):
            net.add("breaker", "-Q91", (str(2 * k + 1), str(2 * k + 2)), ("1" + p, str(8 + k)), fn="Control supply", rating=rated)
        kind, tag, pins = ("transformer", "-T1", ("1", "2", "3", "4")) if c["source"] == "transformer" else ("power_supply", "-G1", ("L", "N", "+", "-"))
        net.add(kind, tag, pins, ("8", "9", "1", "0"), fn="Control supply", rating=f"{s['voltage_v']:g} / {c['voltage_v']:g} V" + (" DC" if kind == "power_supply" else ""), size=c.get("size", ""))
        live = "2" if stop else "3"
        net.add("fuse", "-F91", ("1", "2"), ("1", live), fn="Control supply", rating=f"{c['fuse_a']:g} A")
        net.add("link", "-XE", ("1", "2"), ("0", "PE"), fn="Earthing link")
    if stop:
        net.add("estop", "-S0", ("21", "22"), ("2", "3"), fn="Emergency stop")


def _power(net, n, f):
    kind, out = f["kind"], {}
    if kind == "outgoing" and "phase" in f:
        net.add("breaker", f"-Q{n}", ("1", "2"), ("1" + f["phase"], f"{n}11"), feeder=n, fn=f["tag"], rating=f"{f['breaker_a']:g} A")
        ends, nets = (f["phase"], "N", "PE"), (f"{n}11", "N", "PE")
    else:
        for k, p in enumerate(PHASES):
            net.add("breaker", f"-Q{n}", (str(2 * k + 1), str(2 * k + 2)), ("1" + p, f"{n}1{k + 1}"), feeder=n, fn=f["tag"], rating=f"{f['breaker_a']:g} A")
        ends, nets = (*PHASES, *(("N",) if f.get("neutral") else ()), "PE"), (f"{n}11", f"{n}12", f"{n}13", *(("N",) if f.get("neutral") else ()), "PE")
    outside = {"feeder": n, "strip": "-X1", "cable": f"-W{n}", "field": True, "fn": f["tag"]}
    if kind == "outgoing":
        net.add("load", f"-E{n}", ends, nets, **outside)
        return out

    def poles(tag, tops, bottoms, fn, rating):
        for k in range(3):
            net.add("contactor", tag, (str(2 * k + 1), str(2 * k + 2)), (tops[k], bottoms[k]), feeder=n, fn=fn, rating=f"{rating:g} A")
    q, k, m, w = ([f"{n}{row}{p}" for p in (1, 2, 3)] for row in (1, 2, 3, 4))
    if kind == "direct":
        poles(f"-K{n}", q, k, "Run", f["contactor_a"])
        out["main"] = [f"-K{n}"]
    elif kind == "reversing":
        poles(f"-K{n}.1", q, k, "Forward", f["contactor_a"])
        poles(f"-K{n}.2", q, k[::-1], "Reverse", f["contactor_a"])
        out["main"] = [f"-K{n}.1", f"-K{n}.2"]
    else:
        poles(f"-K{n}.1", q, k, "Main", f["contactor_a"])
    for p in range(3):
        net.add("heater", f"-F{n}", (str(2 * p + 1), str(2 * p + 2)), (k[p], m[p]), feeder=n, fn="Overload", rating=f"{f['overload_a'][0]:g}-{f['overload_a'][1]:g} A")
    if kind == "star_delta":  # winding U from L1 to L2, V from L2 to L3, W from L3 to L1
        ends = [w[2], w[0], w[1]]  # W2, U2, V2: behind L1, L2, L3 in delta
        poles(f"-K{n}.2", q, ends, "Delta", f["contactor_a"])
        poles(f"-K{n}.3", ends, [f"{n}40"] * 3, "Star", f["contactor_a"])
        out["main"] = [f"-K{n}.1"]
        net.add("motor", f"-M{n}", ("U1", "V1", "W1", "PE", "W2", "U2", "V2"), (*m, "PE", *ends), **outside)
    else:
        net.add("motor", f"-M{n}", ("U", "V", "W", "PE"), (*m, "PE"), **outside)
    return out


def _control(net, n, f, seals):
    """The feeder's control circuit as branches: {"items": [a symbol, or a list of them side by side], "then": [branches]}, from the live rail down."""
    back, outside = net.back, {"feeder": n, "strip": "-X2", "cable": f"-W{n}.2", "field": True}
    buttons = {"feeder": n} if f.get("buttons", "panel") == "panel" else outside
    kind, at = f["kind"], "3"

    def item(q, top, bottom, **more):
        return net.add(q[0], q[1], q[2], (top, bottom), **{"feeder": n, **more})

    def branch(top, wanted, then=()):
        """wanted: what comes one below the other, each (kind, tag, pins, more) or a list of such side by side; the last one of a branch without `then` ends at the common rail."""
        items = []
        for k, w in enumerate(wanted):
            side = w if isinstance(w, list) else [w]
            bottom = back if k == len(wanted) - 1 and not then else net.number(n)
            made = [item(q, top, bottom, **q[3]) for q in side]
            items.append(made if isinstance(w, list) else made[0])
            top = bottom
        return {"items": items, "then": [branch(top, *(b if isinstance(b, tuple) else (b,))) for b in then]}

    def aux(tag, no, fn=""):
        q, pins = net.contact(tag, no)
        return q, tag, pins, {"fn": fn}
    trunk = [("nc", f"-F{n}", ("95", "96"), {"fn": "Overload"})]
    for w in f.get("interlocks", ()):
        if "feeder" in w:
            on = w["when"] == "running"
            each = [aux(t, on, w["feeder"]) for t in net.main[w["feeder"]]]
            trunk += [each] if on and len(each) > 1 else each
        else:
            no = w.get("contact") == "no"
            trunk.append(("no" if no else "nc", w["tag"], ("13", "14") if no else ("21", "22"), {"fn": w["name"], **outside}))
    by_contact = isinstance(f.get("start"), dict)
    if by_contact:
        trunk.append(("no", f["start"]["tag"], ("13", "14"), {"fn": f["start"]["name"], **outside}))
    else:
        trunk.append(("button_nc", f"-S{n}.1", ("21", "22"), {"fn": "Stop", **buttons}))

    def start(k, tag, fn):
        return [("button_no", f"-S{n}.{k}", ("13", "14"), {"fn": fn, **buttons}), ("no", tag, seals[tag], {"fn": ""})]
    coil = lambda tag, fn: ("coil", tag, ("A1", "A2"), {"fn": fn})  # noqa: E731
    if kind == "direct":
        trees = [branch(at, trunk + ([] if by_contact else [start(2, f"-K{n}", "Start")]) + [coil(f"-K{n}", "Run")])]
    elif kind == "reversing":
        one, two = f"-K{n}.1", f"-K{n}.2"
        trees = [branch(at, trunk, [[start(2, one, "Forward"), aux(two, False), coil(one, "Forward")], [start(3, two, "Reverse"), aux(one, False), coil(two, "Reverse")]])]
    else:
        main, delta, star, timer = (f"-K{n}.{k}" for k in (1, 2, 3, 4))
        late = f"{f.get('changeover_s', 8):g} s"
        trees = [branch(at, trunk + ([] if by_contact else [start(2, main, "Start")]), [
            [coil(main, "Main")], [("timer", timer, ("A1", "A2"), {"fn": late})],
            [("nc_delay", timer, ("15", "16"), {"fn": late}), aux(delta, False), coil(star, "Star")], [("no_delay", timer, ("15", "18"), {"fn": late}), aux(star, False), coil(delta, "Delta")]])]
    for q in lamps(f):
        k = 1 + ("running", "tripped").index(q)
        lamp = ("lamp", f"-P{n}.{k}", ("X1", "X2"), {"fn": q.capitalize()})
        on = [aux(t, True) for t in net.main[f["tag"]]] if q == "running" else [("no", f"-F{n}", ("97", "98"), {"fn": "Overload"})]
        trees.append(branch(at, [on if len(on) > 1 else on[0], lamp]))
    return trees


def _deep(tree):
    return len(tree["items"]) + max(map(_deep, tree["then"]), default=0)


def _wires(net):
    """[{"number", "from", "to", "cable"}]: the points of a potential joined one after the other, two wires at a terminal at most; PE, N by their bars; and the cables' cores."""
    out, bars = [], {"PE": "-PE", "N": "-N"}
    for number, points in net.points.items():
        if number in bars:
            out += [{"number": number, "from": (bars[number], str(k)), "to": p, "cable": None} for k, p in enumerate(points, 1)]
        else:
            out += [{"number": number, "from": a, "to": b, "cable": None} for a, b in zip(points, points[1:])]
    s = net.job["supply"]
    supply = next(q for q in net.symbols if q["kind"] == "supply")
    out += [{"number": p, "from": (s["from"], p), "to": ("-X0", p), "cable": "-W0"} for p in supply["pins"]]
    out += [{"number": t["number"], "from": (t["strip"], t["terminal"]), "to": t["to"], "cable": t["cable"]} for t in net.terminals]
    return out


def _cables(net):
    s, used = net.job["supply"], {}
    for w in net.wires:
        if w["cable"]:
            used[w["cable"]] = used.get(w["cable"], 0) + 1
    row = lambda tag, a, b, c: {"cable": tag, "from": a, "to": b, "cores": c["cores"] * c.get("runs", 1), "size": ("" if c.get("runs", 1) == 1 else f"{c['runs']} x ") + f"{c['cores']} x {c['mm2']:g} mm²",  # noqa: E731
                                "type": c.get("type", ""), "length": f"{c['length_m']:g} m" if "length_m" in c else "", "used": used[tag]}
    panel, out = net.job["panel"]["tag"], []
    out.append(row("-W0", s["from"], panel, s["cable"]))
    for n, f in enumerate(net.job["feeders"], 1):
        out.append(row(f"-W{n}", panel, f["tag"], f["cable"]))
        if f"-W{n}.2" in used:
            c = f.get("control_cable", {"cores": 0, "mm2": 0})
            out.append(row(f"-W{n}.2", panel, f["tag"], c))
    return out


WHAT = {"switch": "Switch-disconnector", "breaker": "Circuit breaker", "contactor": "Contactor", "heater": "Overload relay", "transformer": "Control transformer", "power_supply": "Power supply", "fuse": "Fuse", "estop": "Emergency stop button",
        "button_no": "Pushbutton", "button_nc": "Pushbutton", "lamp": "Lamp", "timer": "Timer, on delay", "motor": "Motor", "load": "Outgoing circuit", "link": "Earthing link"}


def _parts(net):
    """One row for each device: [{"tag", "what", "rating", "for", "where"}]."""
    out, blocks = {}, {}
    feeders = net.job["feeders"]
    for q in net.symbols:
        if q["tag"] in net.contacts and q["kind"] in ("no", "nc"):
            blocks.setdefault(q["tag"], {"no": 0, "nc": 0})[q["kind"]] += 1
    for q in net.symbols:
        f = feeders[q["feeder"] - 1] if "feeder" in q else {}
        what = WHAT.get(q["kind"]) or ("Contact" if q["kind"] in ("no", "nc") and q.get("field") else None)
        if not what or q["tag"] in out:
            continue
        rating = q.get("rating", "")
        if q["kind"] == "motor":
            rating = f"{f['power_kw']:g} kW, {f['current_a']:g} A"
        elif q["kind"] in ("switch", "breaker", "contactor"):
            poles = sum(p["tag"] == q["tag"] and p["kind"] == q["kind"] for p in net.symbols)
            rating = f"{poles}P {rating}"
        elif q["kind"] == "timer":
            rating = q["fn"]
        if q["tag"] in blocks and q["kind"] == "contactor":
            has = blocks[q["tag"]]
            rating += ", " + " + ".join(f"{v} {k.upper()}" for k, v in has.items() if v)
        if q["kind"] in ("transformer", "power_supply") and q["size"]:
            rating += f", {q['size']}"
        does = q.get("fn", "") if q["kind"] not in ("motor", "load", "breaker", "heater", "timer") or not f else f.get("name", "")
        out[q["tag"]] = {"tag": q["tag"], "what": what, "rating": rating, "for": " ".join(v for v in (f.get("tag", ""), does) if v), "where": "Field" if q.get("field") else "Panel"}
    return list(out.values())


def build(job):
    """A net with .symbols, .wires, .terminals, .cables, .parts and .trees ([(feeder's number, its control circuit's branches)]), also by ["name"]. ValueError: what doesn't go."""
    net = _Net(job)
    _supply(net)
    for n, f in enumerate(job["feeders"], 1):
        net.main[f["tag"]] = _power(net, n, f).get("main", [])
    seals = {t: net.contact(t, True)[1] for f in job["feeders"] if f["kind"] != "outgoing" and not isinstance(f.get("start"), dict) for t in net.main[f["tag"]]}
    for n, f in enumerate(job["feeders"], 1):
        if f["kind"] != "outgoing":
            trees = _control(net, n, f, seals)
            if max(map(_deep, trees)) > IN_SERIES:
                raise ValueError(f"{f['tag']}: {max(map(_deep, trees))} contacts and coils one after the other, and a sheet holds {IN_SERIES}: ask for fewer interlocks")
            net.trees.append((n, trees))
    net.wires = _wires(net)
    net.cables = _cables(net)
    net.parts = _parts(net)
    return {k: getattr(net, k) for k in ("symbols", "wires", "terminals", "cables", "parts", "trees", "back")}
