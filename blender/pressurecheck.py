"""The checks' own working out of pressure_drop.csv: lengths, bores, corners, heights and which way a branch flows are measured on the finished
model's solids and ports, and the equations solved another way. No code is shared with pressure.py or pipework.py."""
import csv
import math
import re

import numpy as np

HEADS = {"gate": 0.17, "globe": 6.0, "ball": 0.05, "check": 2.0}  # velocity heads: see pressure.py for where they were published


def friction(re_, rough):
    """Colebrook's equation by halving."""
    if re_ < 2300:
        return 64 / re_
    low, high = 1e-4, 1.0
    for _ in range(200):
        f = (low + high) / 2
        if 1 / math.sqrt(f) + 2 * math.log10(rough / 3.7 + 2.51 / (re_ * math.sqrt(f))) > 0:
            low = f
        else:
            high = f
    return (low + high) / 2


def _line(ifc, system, mesh):
    """The line's pieces in the order it flows: [{"kind", "el", "long", "bore" [in, out], "angle", "side" (the element on a tee's branch, whether it leaves)}], its rise."""
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.system as us
    import ifcopenshell.util.unit as uu
    k = uu.calculate_unit_scale(ifc) * 1000
    els = [e for r in system.IsGroupedBy for e in r.RelatedObjects if e.is_a("IfcElement") and e.Representation]
    info = {}
    for e in els:
        of = ue.get_type(e)
        kind = "valve" if e.is_a("IfcValve") or of is not None and of.is_a("IfcValveType") else {"BEND": "bend", "JUNCTION": "tee", "CONNECTOR": "flange", "TRANSITION": "reducer"}.get(ue.get_predefined_type(e), "pipe")
        ports = []
        for p in us.get_ports(e):
            m = up.get_local_placement(p.ObjectPlacement)
            other = us.get_connected_port(p)
            ports.append({"at": m[:3, 3] * k, "way": m[:3, 2], "flow": p.FlowDirection, "to": us.get_port_element(other) if other else None})
        if len(ports) >= 2:
            info[e] = {"kind": kind, "el": e, "ports": ports, "words": ((of.Name if of else "") or "").lower()}
    out, now = [], next((e for e, i in info.items() if any(p["flow"] == "SINK" and p["to"] not in info for p in i["ports"][:]) and _enters(i, info)), None)
    before = None
    while now is not None and all(o["el"] != now for o in out):
        i = info[now]
        ports = list(i["ports"])
        side = None
        if i["kind"] == "tee":
            a, b = max(((p, q) for n, p in enumerate(ports) for q in ports[:n]), key=lambda pq: np.linalg.norm(pq[0]["at"] - pq[1]["at"]))
            branch = next(p for p in ports if p is not a and p is not b)
            side, ports = (branch["to"], branch["flow"] == "SOURCE"), [a, b]
        first = next((p for p in ports if before is not None and p["to"] == before), None) or next(p for p in ports if p["flow"] == "SINK")
        last = next(p for p in ports if p is not first)
        verts = np.asarray(mesh(now)[0], float)
        bore = [2 * np.linalg.norm(on - p["at"], axis=1).min() if len(on := verts[np.abs((verts - p["at"]) @ p["way"]) < 0.2]) else None for p in (first, last)]
        far, angle = float(np.linalg.norm(first["at"] - last["at"])), None
        if i["kind"] == "bend":  # its arc, from its chord and the turn between its ends
            angle = math.acos(max(-1.0, min(1.0, float(-first["way"] @ last["way"]))))
            far = far / (2 * math.sin(angle / 2)) * angle
        out.append({"kind": i["kind"], "el": now, "words": i["words"], "long": far, "bore": bore, "angle": angle and math.degrees(angle), "side": side, "ends": (first["at"], last["at"])})
        before, now = now, last["to"] if last["to"] in info else None
    return out, len(info)


def _enters(i, info):
    """Is this where the line begins: one of its run's ports takes in, from nothing of the line?"""
    ports = i["ports"]
    if i["kind"] == "tee":
        a, b = max(((p, q) for n, p in enumerate(ports) for q in ports[:n]), key=lambda pq: np.linalg.norm(pq[0]["at"] - pq[1]["at"]))
        ports = [a, b]
    return any(p["flow"] == "SINK" and p["to"] not in info for p in ports)


def check(ifc, path, asked, mesh):
    """asked: [{"name", "flow", "valves" {name: its kv or None}}] for each pipe of the job with a flow. mesh(element) -> (corners in mm, triangles).
    Returns (problems, {line: bar})."""
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    problems, said = [], {}
    systems = {s.Name: s for s in ifc.by_type("IfcSystem")}
    whose = {e: s.Name for s in ifc.by_type("IfcSystem") for r in s.IsGroupedBy for e in r.RelatedObjects}
    flows = {a["name"]: a["flow"]["m3_h"] for a in asked}
    for extra in {r["Line"] for r in rows} - set(flows):
        problems.append(f"{extra}: it is in the list, and the job gives it no flow")
    for a in asked:
        name, flow = a["name"], a["flow"]
        mine = [r for r in rows if r["Line"] == name]
        if len(mine) != 1 or name not in systems:
            problems.append(f"{name}: it is in the list {len(mine)} times")
            continue
        way, count = _line(ifc, systems[name], mesh)
        if len(way) != count:
            problems.append(f"{name}: only {len(way)} of its {count} pieces follow one another")
            continue
        q, rho, mu = flow["m3_h"], flow["density_kg_m3"], flow["viscosity_mpa_s"] / 1000
        pipes = [p["bore"][0] for p in way if p["kind"] == "pipe" and p["bore"][0]]
        got = dict.fromkeys(("Pipe_m", "Velocity_m_s", "Reynolds", "Friction_bar", "Fittings_bar", "Valves_bar"), 0.0)
        shut = []
        half = lambda d, flow: flow / 3600 / (math.pi * (d / 2000) ** 2)  # noqa: E731  the speed in a bore of d mm
        for n, p in enumerate(way):
            near = next((o["bore"][0] for o in way[n::-1] if o["kind"] in ("pipe", "bend") and o["bore"][0]), pipes[0] if pipes else None)
            d = p["bore"][0] if p["kind"] != "valve" and p["bore"][0] else near
            after = q
            if p["side"]:
                other, leaves = whose.get(p["side"][0]), p["side"][1]
                if other in flows:
                    after = q - flows[other] if leaves else q + flows[other]
                elif other:
                    shut.append(other)
            for flowing, share in ((q, 0.5), (after, 0.5)):
                v = half(d, flowing)
                if p["kind"] in ("pipe", "bend", "tee", "flange") and v > 0:
                    got["Friction_bar"] += share * friction(rho * v * d / 1000 / mu, flow.get("roughness_mm", 0.045) / d) * p["long"] / d * rho * v * v / 2 / 1e5
                if v > got["Velocity_m_s"]:
                    got["Velocity_m_s"], got["Reynolds"] = v, rho * v * d / 1000 / mu
            head = rho * half(d, max(q, after)) ** 2 / 2 / 1e5
            if p["kind"] in ("pipe", "bend", "tee", "flange"):
                got["Pipe_m"] += p["long"] / 1000
            if p["kind"] == "bend":
                got["Fittings_bar"] += head * np.interp(p["angle"], [0, 45, 90], [0, 0.2, 0.45])
            elif p["kind"] == "tee":
                got["Fittings_bar"] += head * 0.4
            elif p["kind"] == "reducer":
                a_, b_ = p["bore"]
                thin = min(a_, b_)
                got["Fittings_bar"] += rho * half(thin, q) ** 2 / 2 / 1e5 * ((1 - (a_ / b_) ** 2) ** 2 if b_ > a_ else 0.5 * (1 - (b_ / a_) ** 2))
            elif p["kind"] == "valve":
                kv = a["valves"].get(p["el"].Name)
                kind = next((w for w in HEADS if re.search(rf"\b{w}\b", p["words"])), None)
                if kv:
                    got["Valves_bar"] += rho / 1000 * (q / kv) ** 2
                elif kind:
                    got["Valves_bar"] += head * HEADS[kind]
                else:
                    problems.append(f"{name}: nothing says what {p['el'].Name} loses: give its kv")
            q = after
        for end in (0, -1):  # it leaves, or joins, another line round the corner of a tee
            meets = next((o for o in _tee_mates(ifc, way[end]["el"], way[end]["ends"][end], whose, name)), None)
            if meets:
                got["Fittings_bar"] += rho * half(way[end]["bore"][0], q if end else flow["m3_h"]) ** 2 / 2 / 1e5
        got["Height_bar"] = rho * 9.80665 * (way[-1]["ends"][1][2] - way[0]["ends"][0][2]) / 1000 / 1e5
        got["Total_bar"] = sum(got[c] for c in ("Friction_bar", "Fittings_bar", "Valves_bar", "Height_bar"))
        got["Flow_out_m3_h"], got["Flow_m3_h"] = q, flow["m3_h"]
        got["Density_kg_m3"], got["Viscosity_mPa_s"], got["Roughness_mm"] = rho, mu * 1000, flow.get("roughness_mm", 0.045)
        for key, real in got.items():
            told = float(mine[0][key])
            if abs(told - real) > max(0.004 * abs(real), 2e-5 if key.endswith("_bar") else 2e-3 if key != "Reynolds" else 1):
                problems.append(f"{name}: {key} is {told:g}, and measured on the model it is {real:.5g}")
        for other in shut:
            if other not in mine[0]["Note"]:
                problems.append(f"{name}: the list doesn't say that {other} counts as closed")
        for key, limit, unit in (("Total_bar", flow.get("max_drop_bar"), "bar"), ("Velocity_m_s", flow.get("max_velocity_m_s"), "m/s")):
            if limit is not None and got[key] > limit:
                problems.append(f"{name}: {got[key]:.3g} {unit}, more than the {limit:g} {unit} it may have")
        said[name] = round(got["Total_bar"], 4)
    return problems, said


def _tee_mates(ifc, el, at, whose, name):
    """The tees of other lines that a piece is joined to at that end."""
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.system as us
    import ifcopenshell.util.unit as uu
    k = uu.calculate_unit_scale(ifc) * 1000
    for p in us.get_ports(el):
        if np.linalg.norm(up.get_local_placement(p.ObjectPlacement)[:3, 3] * k - at) > 0.5:
            continue
        other = us.get_connected_port(p)
        there = us.get_port_element(other) if other else None
        if there is not None and whose.get(there) not in (None, name) and ue.get_predefined_type(there) == "JUNCTION":
            yield there
