"""The circuit a fluid power diagram job stands for: every component with its ports and the line on each of them, what each cylinder or motor can do, and the
parts. fluidsheet.py draws it; fluidcheck.py operates the drawn circuit without this file. Pure Python.

Component numbers as in ISO 1219-2: the circuit (0 for the supply, then one for each cylinder or motor), a letter (P pump or source, M electric motor or coil,
A actuator, V valve, S switch, Z anything else) and a number.

Lines: P the pressure line, R the return line, T the tank, 0.1 and so on in the supply; for axis n nA and nB at the valve, then nA1, nA2 on the way to it."""
import math

COILS = ("1", "2")
OUT, BACK = "extend", "retract"
PORTS = {"hydraulic": {"P": "P", "T": "T", "A": "A", "B": "B"}, "pneumatic": {"P": "1", "A": "4", "B": "2", "T": "5", "T2": "3"}}  # for a 3/2 valve: 1, 2, 3


def _boxes(kind, centre):
    """What a valve joins in each of its positions, from left to right, in hydraulic letters; T2 is the second exhaust of a pneumatic valve."""
    if kind == "3/2":
        return [[("P", "A")], [("A", "T")]], 1
    back = "T2" if kind.startswith("5") else "T"
    out, home = [("P", "A"), ("B", back)], [("P", "B"), ("A", "T")]
    if kind.endswith("/2"):
        return [out, home], 1
    middle = {"closed": [], "float": [("A", "T"), ("B", back)], "tandem": [("P", "T")], "open": [("P", "T"), ("A", "T"), ("B", "T")]}[centre]
    return [out, middle, home], 1


def port_names(medium, kind):
    if medium == "hydraulic":
        return {p: p for p in (("P", "T", "A") if kind == "3/2" else ("P", "T", "A", "B"))}
    return {"P": "1", "A": "2", "T": "3"} if kind == "3/2" else PORTS["pneumatic"]


class _Net:
    def __init__(self, job):
        self.job, self.components, self.counts = job, [], {}

    def tag(self, circuit, letter):
        n = self.counts[circuit, letter] = self.counts.get((circuit, letter), 0) + 1
        return f"{circuit}{letter}{n}"

    def add(self, kind, circuit, letter, ports, what, rating="", **more):
        q = {"kind": kind, "tag": self.tag(circuit, letter), "circuit": circuit, "ports": dict(ports), "what": what, "rating": rating, **more}
        self.components.append(q)
        return q


def _hydraulic_supply(net):
    s = net.job["supply"]
    net.add("pump", 0, "P", {"in": "T", "out": "0.1"}, "Pump", f"{s['pump_lpm']:g} l/min")
    net.add("electric_motor", 0, "M", {}, "Pump motor", f"{s['motor_kw']:g} kW")
    net.add("relief", 0, "V", {"in": "P", "out": "T"}, "Pressure relief valve", f"{s['relief_bar']:g} bar")
    net.add("check", 0, "V", {"in": "0.1", "out": "P"}, "Check valve")
    net.add("tank", 0, "Z", {"in": "T"}, "Tank", f"{s['tank_l']:g} l")
    net.add("gauge", 0, "Z", {"in": "P"}, "Pressure gauge")
    line = "R"
    if s.get("cooler"):
        net.add("cooler", 0, "Z", {"in": "R", "out": "0.2"}, "Oil cooler")
        line = "0.2"
    net.add("filter", 0, "Z", {"in": line, "out": "T"}, "Return filter", f"{s['filter_um']:g} µm")
    if "accumulator_l" in s:
        net.add("shutoff", 0, "V", {"in": "P", "out": "0.3"}, "Accumulator shut-off", open=True)
        net.add("shutoff", 0, "V", {"in": "0.3", "out": "T"}, "Accumulator drain, closed", open=False)
        net.add("accumulator", 0, "Z", {"in": "0.3"}, "Accumulator", f"{s['accumulator_l']:g} l")


def _air_supply(net):
    s = net.job["supply"]
    net.add("source", 0, "P", {"out": "0.1"}, s["from"], f"{s['pressure_bar']:g} bar")
    net.add("valve", 0, "V", {"1": "0.1", "2": "0.2", "3": "0E"}, "Shut-off valve, vents the circuit", valve="3/2", boxes=[[("1", "2")], [("2", "3")]], rest=0, left="lever", right="lever")
    net.add("exhaust", 0, "Z", {"in": "0E"}, "Exhaust with silencer")
    net.add("filter", 0, "Z", {"in": "0.2", "out": "0.3"}, "Filter with water trap", f"{s['filter_um']:g} µm")
    after = "0.4" if s.get("lubricator") else "P"
    net.add("regulator", 0, "V", {"in": "0.3", "out": after}, "Pressure regulator", f"{s['set_bar']:g} bar")
    net.add("gauge", 0, "Z", {"in": after}, "Pressure gauge")
    if s.get("lubricator"):
        net.add("lubricator", 0, "Z", {"in": "0.4", "out": "P"}, "Lubricator")


def _axis(net, n, a):
    medium, slow = net.job["medium"], a.get("throttle", ())
    names = port_names(medium, a["valve"])
    boxes, rest = _boxes(a["valve"], a.get("centre"))
    lines = {"P": "P", "T": "R", "A": f"{n}A", "B": f"{n}B", "T2": f"{n}F"}
    if medium == "pneumatic":
        lines["T"] = f"{n}E"
    both = a["valve"].endswith("/3") or a.get("coils") == 2
    net.add("valve", n, "V", {names[p]: lines[p] for p in names}, f"{a['valve']} directional valve" + (f", {a['centre']} centre" if "centre" in a else ""), valve=a["valve"],
            boxes=[[(names[p], names[q]) for p, q in box] for box in boxes], rest=rest, left=f"{n}M1", right=f"{n}M2" if both else "spring", centred=a["valve"].endswith("/3"))
    net.add("coil", n, "M", {}, f"Coil: {OUT}s {a['name']}" if a["kind"] != "motor" else f"Coil: turns {a['name']} forward")
    if both:
        net.add("coil", n, "M", {}, f"Coil: {BACK}s {a['name']}" if a["kind"] != "motor" else f"Coil: turns {a['name']} back")
    if medium == "pneumatic":
        for p in ("T", "T2"):
            if p in names:
                net.add("exhaust", n, "Z", {"in": lines[p]}, "Exhaust with silencer")
    ends, steps = {"A": lines["A"], "B": lines["B"]}, {"A": 0, "B": 0}

    def on(side):  # the next piece of the line to the actuator
        steps[side] += 1
        return f"{n}{side}{steps[side]}"
    if a.get("hold"):
        for side, other in (("A", "B"), ("B", "A")):
            new = on(side)
            net.add("pilot_check", n, "V", {"in": lines[side], "out": new, "pilot": lines[other]}, "Pilot-operated check valve")
            ends[side] = new
    single = a["kind"] == "single"
    for move in (OUT, BACK):
        if move in slow:
            side = "A" if single or move == BACK else "B"
            new = on(side)
            ports = {"in": new, "out": ends[side]} if single and move == OUT else {"in": ends[side], "out": new}  # free from in to out, throttled the other way
            net.add("throttle", n, "V", ports, f"One-way throttle: slows it when it {move}s" if a["kind"] != "motor" else f"One-way throttle: {'forward' if move == OUT else 'back'}", slows=move)
            ends[side] = new
    if a["kind"] == "motor":
        net.add("motor", n, "A", {"A": ends["A"], "B": ends["B"]}, a["name"], f"{a['displacement_cc']:g} cm³", name=a["name"])
    else:
        ports = {"A": ends["A"]} if single else {"A": ends["A"], "B": ends["B"]}
        net.add("cylinder", n, "A", ports, a["name"], f"{a['bore_mm']:g}/{a['rod_mm']:g} x {a['stroke_mm']:g} mm", acting=a["kind"], name=a["name"])
    for where in ("retracted", "extended"):
        if where in a.get("switches", ()):
            net.add("switch", n, "S", {}, f"Limit switch: {a['name']} {where}", at=where)


def performance(a, job):
    """What the pressure and the flow give at an actuator, without losses."""
    s = job["supply"]
    bar, flow = s.get("relief_bar", s.get("set_bar")), s.get("pump_lpm")
    if a["kind"] == "motor":
        out = {"torque_nm": bar * 1e5 * a["displacement_cc"] * 1e-6 / (2 * math.pi)}
        return out | ({"turns_min": flow * 1000 / a["displacement_cc"]} if flow else {})
    cap = math.pi * a["bore_mm"] ** 2 / 4
    ring = cap - math.pi * a["rod_mm"] ** 2 / 4
    out = {"push_kn": bar * cap / 1e4}
    if a["kind"] == "double":
        out |= {"pull_kn": bar * ring / 1e4, "rod_side_bar": bar * cap / ring}
    if flow:
        out["out_mm_s"] = flow * 1e6 / 60 / cap
        if a["kind"] == "double":
            out["in_mm_s"] = flow * 1e6 / 60 / ring
    return out


def build(job):
    net = _Net(job)
    (_hydraulic_supply if job["medium"] == "hydraulic" else _air_supply)(net)
    for n, a in enumerate(job["axes"], 1):
        _axis(net, n, a)
    return {"components": net.components, "axes": [{"tag": f"{n}A1", "name": a["name"], **performance(a, job)} for n, a in enumerate(job["axes"], 1)]}
