"""The verifier's proof of strength.csv and support_loads.csv. It doesn't solve the frame again: it shows that the answer is the right one. Forces that
balance the job's loads on every piece and at every joint, and movements that follow from those forces and fit together at every joint and support, are
the only solution an elastic frame has. Bars are measured from their solids. Shares nothing with strength.py and frames.py."""
import csv
import fnmatch
import math
from pathlib import Path

import ifcopenshell.util.element as ue
import ifcopenshell.util.unit as uu
import numpy as np

NEAR = 25.0  # mm between an end and what it is fastened to
TOL = 0.04  # round bars are measured from flat faces


def _slice(v, f, z):
    """Area, second moments about its middle, and middle of the section of a solid at height z, from the edges its faces leave there."""
    t = v[f] - (0, 0, z)
    t = t[(t[:, :, 2].min(1) < 0) & (t[:, :, 2].max(1) >= 0)]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    below = t[:, :, 2] < 0
    alone = np.where(below.sum(1) == 1, below.argmax(1), (~below).argmax(1))  # the corner on its own side: both edges from it are cut
    i = np.arange(len(t))
    one, two, three = (t[i, (alone + k) % 3] for k in range(3))
    p, q = (one[:, :2] + (o - one)[:, :2] * (one[:, 2] / (one - o)[:, 2])[:, None] for o in (two, three))
    turn = ((q - p) * np.stack([-n[:, 1], n[:, 0]], 1)).sum(1) < 0
    p, q = np.where(turn[:, None], q, p), np.where(turn[:, None], p, q)
    c = p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]
    out = [(c / 2).sum(), ((p[:, 0] + q[:, 0]) * c / 6).sum(), ((p[:, 1] + q[:, 1]) * c / 6).sum(), *(((p**2 + p * q + q**2) * c[:, None] / 12).sum(0))]
    a = out[0]
    x, y = out[1] / a, out[2] / a
    return a, out[4] - a * y * y, out[3] - a * x * x, (x, y)


def bar(ifc, el, mesh):
    """A bar measured: where its middle line starts and ends, its axes, and what its section can do."""
    v, f = mesh(el)
    v, f = np.asarray(v, float).reshape(-1, 3), np.asarray(f).reshape(-1, 3)
    way = np.eye(3)
    place, chain = el.ObjectPlacement, []
    while place is not None:
        chain.append(place)
        place = place.PlacementRelTo
    for p in reversed(chain):
        r = p.RelativePlacement
        z = np.array(r.Axis.DirectionRatios, float) if r.Axis else np.array([0, 0, 1.0])
        x = np.array(r.RefDirection.DirectionRatios, float) if r.RefDirection else np.array([1.0, 0, 0])
        z = z / np.linalg.norm(z)
        x = x - z * (x @ z)
        x = x / np.linalg.norm(x)
        way = way @ np.stack([x, np.cross(z, x), z], 1)
    own = v @ way
    tri = own[f]
    if np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() < 0:
        f = f[:, ::-1]
    lo, hi = own.min(0), own.max(0)
    area, strong, weak, (x, y) = _slice(own, f, (lo[2] + hi[2]) / 2 + 0.123)
    top, low = own[own[:, 1] > hi[1] - 1], own[own[:, 1] < lo[1] + 1]
    a, b = (top[:, 2].min() + low[:, 2].min()) / 2, (top[:, 2].max() + low[:, 2].max()) / 2
    w, d = hi[0] - lo[0], hi[1] - lo[1]
    prof = _profile(el)
    mm = uu.calculate_unit_scale(ifc) * 1000
    kind = prof.is_a()
    out = {"id": el.GlobalId, "name": el.Name, "a": way @ (x, y, a), "way": way, "long": b - a, "w": w, "d": d, "A": area, "Is": strong, "Iw": weak, "round": "Circle" in kind, "warp": 0.0}
    if kind == "IfcIShapeProfileDef":
        s, t = prof.WebThickness * mm, prof.FlangeThickness * mm
        out |= {"J": 2 * w * t**3 / 3 + (d - 2 * t) * s**3 / 3, "Ad": (d - 2 * t) * s, "Aw": 4 * w * t / 3, "warp": weak * ((d - t) / 2) ** 2}
        out["Wt"] = out["J"] / max(s, t)
    elif kind == "IfcRectangleHollowProfileDef":
        t = prof.WallThickness * mm
        inside = (w - t) * (d - t)
        out |= {"J": 4 * inside**2 * t / (2 * (w - t) + 2 * (d - t)), "Ad": 2 * (d - 2 * t) * t, "Aw": 2 * (w - 2 * t) * t, "Wt": 2 * inside * t}
    elif out["round"]:
        out |= {"J": strong + weak, "Ad": area * (0.5 if "Hollow" in kind else 0.75), "Wt": (strong + weak) / (d / 2)}
        out["Aw"] = out["Ad"]
    else:
        n = np.arange(1, 40, 2)
        big, small = max(w, d), min(w, d)
        j = big * small**3 / 3 * (1 - 192 * small / (np.pi**5 * big) * (np.tanh(n * np.pi * big / (2 * small)) / n**5.0).sum())
        out |= {"J": j, "Ad": area * 2 / 3, "Aw": area * 2 / 3, "Wt": j / small}
    return out


def _profile(el):
    for r in el.Representation.Representations:
        if r.RepresentationIdentifier == "Body":
            i = r.Items[0]
            while not i.is_a("IfcExtrudedAreaSolid"):
                i = i.MappingSource.MappedRepresentation.Items[0] if i.is_a("IfcMappedItem") else i.FirstOperand
            return i.SweptArea


def _picked(every, names):
    out = set()
    for e in every:
        whole, called = e, []
        while whole is not None:
            called.append(whole.Name or "")
            whole = next((r.RelatingObject for r in getattr(whole, "Decomposes", ()) if r.is_a("IfcRelAggregates")), None)
        if any(fnmatch.fnmatchcase(n, w) for n in called for w in names):
            out.add(e.GlobalId)
    return out


def _ends_at(a, b):
    """Which ends of bar a stop at bar b."""
    out = []
    for name, z in (("start", 0.0), ("end", a["long"])):
        u, v = np.meshgrid(np.linspace(-0.5, 0.5, 9) * a["w"], np.linspace(-0.5, 0.5, 9) * a["d"])
        p = a["a"] + z * a["way"][:, 2] + np.outer(u, a["way"][:, 0]) + np.outer(v, a["way"][:, 1])
        q = (p - b["a"] - b["way"][:, 2] * b["long"] / 2) @ b["way"]
        if np.linalg.norm(np.cross(a["way"][:, 2], b["way"][:, 2])) < 0.045 and not ((np.abs(q[:, 0]) < b["w"] / 2 - 1) & (np.abs(q[:, 1]) < b["d"] / 2 - 1)).any():
            continue  # parallel and beside it: not fastened
        if np.linalg.norm(np.clip(np.abs(q) - (b["w"] / 2, b["d"] / 2, b["long"] / 2), 0, None), axis=1).min() <= NEAR:
            out.append(name)
    return out


def _table(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def check(ifc, folder, cases, state, mesh):
    """(problems, {case: its most used member}) of the lists, for the cases as the job has them."""
    problems, said = [], {}
    if not (Path(folder) / "strength.csv").is_file() or not (Path(folder) / "support_loads.csv").is_file():
        return ["strength.csv or support_loads.csv is missing"], said
    rows, held = _table(Path(folder) / "strength.csv"), _table(Path(folder) / "support_loads.csv")
    if [s["case"] for s in state] != [c["name"] for c in cases] or {r["Case"] for r in rows} != {c["name"] for c in cases}:
        return ["the lists aren't for the cases of the job"], said
    bars = {}
    for case, answer in zip(cases, state):
        mine, theirs = [r for r in rows if r["Case"] == case["name"]], [r for r in held if r["Case"] == case["name"]]
        wrong, worst = _case(ifc, case, answer, mine, theirs, mesh, bars)
        problems += [f"{case['name']}: {w}" for w in wrong[:12]]
        said[case["name"]] = worst
    return problems, said


def _case(ifc, case, answer, rows, held, mesh, bars):
    every = [e for e in ifc if e.is_a() in ("IfcColumn", "IfcColumnStandardCase", "IfcBeam", "IfcBeamStandardCase", "IfcMember", "IfcMemberStandardCase")]
    wanted = {e.GlobalId for e in every} if case.get("members") is None else _picked(every, case["members"])
    haunches = {e.GlobalId: e.Name for e in every if e.ObjectType == "HAUNCH" and e.GlobalId in wanted}  # not worked out, and said so
    wanted -= set(haunches)
    every = {e.GlobalId: e for e in every if e.GlobalId in wanted}
    if {m["name"] for m in answer["members"]} != wanted or len(rows) != len(wanted):
        return [f"{len(rows)} members are listed, {len(wanted)} asked for"], None
    for i, e in every.items():
        if i not in bars:
            bars[i] = bar(ifc, e, mesh)
    got, out = {i: bars[i] for i in every}, []
    E, fy, factor = case.get("e_gpa", 210) * 1e3, case["yield_mpa"], case.get("load_factor", 1.5)
    hinged = {i for i, e in every.items() if not e.is_a("IfcColumn") and (case["joints"] == "pinned" or ue.get_predefined_type(e) == "BRACE")} | _picked(every.values(), case.get("pinned", []))
    steady = _picked(every.values(), case.get("held_sideways", []))
    spread = {i: np.array([0, 0, -b["A"] * case.get("density_kg_m3", 7850) * 9.81e-9]) for i, b in got.items()}
    spots = []
    for load in case["loads"]:
        for i in _picked(every.values(), load["on"]):
            if "kn_m" in load:
                spread[i] = spread[i] + np.array(load["kn_m"], float)
            else:
                spots.append((i, float(load.get("at_mm", got[i]["long"] / 2)), np.array(load["kn"], float) * 1e3))

    # what meets what
    touch, foot = set(), {}
    order = list(got)
    middle = {i: b["a"] + b["way"][:, 2] * b["long"] / 2 for i, b in got.items()}
    size = {i: math.sqrt(b["long"]**2 + b["w"]**2 + b["d"]**2) / 2 + NEAR for i, b in got.items()}
    for n, i in enumerate(order):
        for j in order[:n]:
            if np.linalg.norm(middle[i] - middle[j]) > size[i] + size[j]:
                continue
            for a, b in ((i, j), (j, i)):
                at = _ends_at(got[a], got[b])
                if at:
                    touch.add(frozenset((i, j)))
                if "start" in at and every[a].is_a("IfcColumn"):
                    foot[a] = True
    if touch != {frozenset((a, b)) for a, _, b, _ in answer["meets"]}:
        return ["what meets what isn't as in the model"], None
    for a, s, b, t in answer["meets"]:
        A, B = got[a], got[b]
        line = A["a"] + np.linspace(0, A["long"], 2001)[:, None] * A["way"][:, 2]
        off = line - B["a"]
        off = off - np.clip(off @ B["way"][:, 2], 0, B["long"])[:, None] * B["way"][:, 2]
        if np.linalg.norm(A["a"] + s * A["way"][:, 2] - B["a"] - t * B["way"][:, 2]) > np.linalg.norm(off, axis=1).min() + 2.5:
            out.append(f"{A['name']} and {B['name']} are joined in the wrong place")
    stands = {}
    for s in case.get("supports", []):
        for i in _picked(every.values(), s["on"]):
            for end in ("start", "end") if s["end"] == "both" else (s["end"],):
                stands[i, end] = s["kind"]
    if case.get("feet", "pinned") != "none":
        for i, e in every.items():
            if e.is_a("IfcColumn") and i not in foot:
                stands.setdefault((i, "start"), case.get("feet", "pinned"))

    # each piece by itself: balanced, and bent as its forces bend it
    pieces = {m["name"]: m["pieces"] for m in answer["members"]}
    moved = max((abs(v) for ps in pieces.values() for q in ps for e in q["moves"] for v in e[:3]), default=0.0) or 1.0
    turned = max((abs(v) for ps in pieces.values() for q in ps for e in q["moves"] for v in e[3:]), default=0.0) or 1e-9
    push = max((abs(v) for ps in pieces.values() for q in ps for v in (*q["forces"][:3], *q["forces"][6:9])), default=0.0) or 1.0
    bend = max((abs(v) for ps in pieces.values() for q in ps for v in (*q["forces"][3:6], *q["forces"][9:])), default=0.0) or 1.0
    wrench, moves, lines = {}, {}, {}
    for i, b in got.items():
        ps, z = pieces[i], b["way"][:, 2]
        if abs(ps[0]["from"]) > 1 or abs(ps[-1]["to"] - b["long"]) > 3 or any(abs(p["to"] - q["from"]) > 1e-6 for p, q in zip(ps, ps[1:])):
            out.append(f"{b['name']} isn't worked out over its whole length")
        read = []
        for q in ps:
            L, w = q["to"] - q["from"], spread[i]
            f = np.array(q["forces"], float).reshape(4, 3)
            if np.abs(f[0] + f[2] + w * L).max() > TOL / 4 * push or np.abs(f[1] + f[3] + np.cross(z * L, f[2]) + np.cross(z * L / 2, w * L)).max() > TOL / 4 * max(bend, push * 10):
                out.append(f"the forces on {b['name']} don't balance its loads")
            n = 200
            at = (np.arange(n + 1) / n * L)[:, None]
            pull = -(f[0] + w * at)
            turn = -(f[1] - np.cross(at * z, np.broadcast_to(f[0], (n + 1, 3))) - np.cross(at * z / 2, w * at))
            local, twist = turn @ b["way"], pull @ b["way"]
            curve = (local / (E * b["Is"], E * b["Iw"], E / 2.6 * b["J"])) @ b["way"].T
            start, stop = np.array(q["moves"][0], float), np.array(q["moves"][1], float)
            h = L / n
            theta = start[3:] + np.concatenate([[np.zeros(3)], np.cumsum((curve[1:] + curve[:-1]) / 2 * h, 0)])
            slip = np.cross(theta, z) + np.outer(twist[:, 2] / (E * b["A"]), z)
            u = start[:3] + np.concatenate([[np.zeros(3)], np.cumsum((slip[1:] + slip[:-1]) / 2 * h, 0)])
            own = np.abs(u - u[0] - np.outer(np.arange(n + 1) / n, u[-1] - u[0])).max(), np.abs(theta - theta[0]).max()  # how much it bends by itself
            if np.abs(u[-1] - stop[:3]).max() > TOL * max(moved, own[0]) or np.abs(theta[-1] - stop[3:]).max() > TOL * max(turned, own[1]):
                out.append(f"{b['name']} doesn't bend the way its forces bend it")
            read.append((q["from"] + at[:, 0], twist, local, u))
            for s, k in ((q["from"], 0), (q["to"], 2)):
                key = i, round(s, 3)
                have = wrench.setdefault(key, [np.zeros(3), np.zeros(3)])
                have[0] += f[k]
                have[1] += f[k + 1]
                mv = np.array(q["moves"][k // 2], float)
                if key in moves and np.abs(moves[key] - mv).max() > 1e-6 * moved:
                    out.append(f"{b['name']} comes apart at {s:.0f} mm")
                moves[key] = mv
        lines[i] = read
    where = lambda k: got[k[0]]["a"] + got[k[0]]["way"][:, 2] * k[1]  # noqa: E731
    near = lambda i, s: min((k for k in wrench if k[0] == i), key=lambda k: abs(k[1] - s))  # noqa: E731
    for i, s, force in spots:
        k = near(i, s)
        if abs(k[1] - s) > 1.5:
            out.append(f"the load at {s:.0f} mm of {got[i]['name']} is left out")
        wrench[k][0] -= force

    # joints: what goes in comes out, and all of it moves as one
    group = {k: k for k in wrench}

    def top(k):
        while group[k] != k:
            k = group[k]
        return k
    met = set()
    for a, s, b, t in answer["meets"]:
        one, two = near(a, s), near(b, t)
        met |= {one, two}
        group[top(one)] = top(two)
    together = {}
    for k in wrench:
        together.setdefault(top(k), []).append(k)

    if len(held) != len(stands):
        out.append(f"{len(held)} supports are listed, the frame has {len(stands)}")
    carried = {}
    for r in held:
        carried.setdefault((r["Member"], r["End"]), []).append(np.array([float(r[k]) for k in ("Force_x_kN", "Force_y_kN", "Force_z_kN", "Moment_x_kNm", "Moment_y_kNm", "Moment_z_kNm")]))
    for keys in together.values():
        base = where(keys[0])
        F = sum(wrench[k][0] for k in keys)
        M = sum(wrench[k][1] + np.cross(where(k) - base, wrench[k][0]) for k in keys)
        ways, owners = [], []
        for k in keys:
            b = got[k[0]]
            for end, s in (("start", 0.0), ("end", b["long"])):
                if (k[0], end) not in stands or abs(k[1] - s) > 3 or (end == "end") != (k[1] > b["long"] / 2):
                    continue
                kind, r, z = stands[k[0], end], where(k) - base, b["way"][:, 2]
                pushes = [b["way"][:, 0], b["way"][:, 1]] if kind == "sliding" else list(np.eye(3))
                turns = list(np.eye(3)) if kind == "fixed" else [z]
                for v in pushes:
                    ways.append(np.concatenate([v, np.cross(r, v) / 1e3]))
                    owners.append((k[0], end, v, 0))
                    if abs(moves[k][:3] @ v) > TOL / 10 * moved:
                        out.append(f"{b['name']} moves where it is held")
                for v in turns:
                    ways.append(np.concatenate([np.zeros(3), v / 1e3]))
                    owners.append((k[0], end, v, 1))
                    if abs(moves[k][3:] @ v) > TOL / 10 * turned:
                        out.append(f"{b['name']} turns where it is held")
        total = np.concatenate([F, M / 1e3])
        if ways:
            g = np.array(ways).T
            x = np.linalg.lstsq(g, total, rcond=None)[0]
            total = total - g @ x
            if len({o[:2] for o in owners}) == 1:
                i, end = owners[0][:2]
                real = np.zeros(6)
                for v, (_, _, way, turning) in zip(x, owners):
                    real[3 * turning:3 * turning + 3] += way * v
                real = np.concatenate([real[:3] / 1e3, real[3:] / 1e6]) * factor
                room = 0.005 * np.abs(real) + 0.0015 + 1e-4 * factor * np.repeat([push / 1e3, bend / 1e6], 3)  # nothing measured is in these
                if not any((np.abs(real - c) <= room).all() for c in carried.get((got[i]["name"], end), [])):
                    out.append(f"support_loads.csv is wrong for {got[i]['name']}")
        if np.abs(total[:3]).max() > TOL / 4 * push or np.abs(total[3:]).max() * 1e3 > TOL / 4 * max(bend, push * 10):
            out.append(f"the forces where {got[keys[0][0]]['name']} is joined don't balance")
        if len(keys) > 1:
            lhs, rhs = [], []
            for k in keys:
                b, r = got[k[0]], where(k) - base
                turn = np.array([[0, -r[2], r[1]], [r[2], 0, -r[0]], [-r[1], r[0], 0]])
                lhs.append(np.hstack([np.eye(3), -turn]) / moved)
                rhs.append(moves[k][:3] / moved)
                loose = k[0] in hinged and k in met and (k[1] < 1 or k[1] > b["long"] - 3)
                axes = b["way"][:, 2:].T if loose else np.eye(3)
                lhs.append(np.hstack([np.zeros((len(axes), 3)), axes]) / turned)
                rhs.append(axes @ moves[k][3:] / turned)
                if loose and np.abs(wrench[k][1] @ b["way"][:, :2]).max() > TOL / 4 * bend:
                    out.append(f"{b['name']} is hinged, but its end is bent")
            g, y = np.vstack(lhs), np.concatenate(rhs)
            scale = np.array([1, 1, 1, 1e-3, 1e-3, 1e-3])
            x = np.linalg.lstsq(g * scale, y, rcond=None)[0] * scale
            if np.abs(g @ x - y).max() > TOL / 2:
                out.append(f"what is joined to {got[keys[0][0]]['name']} doesn't move with it")

    # the numbers of the list
    names = {}
    for r in rows:
        names.setdefault(r["Member"], []).append(r)
    worst = (0.0, None)
    peak = {}
    for i, b in got.items():
        at = np.concatenate([r[0] for r in lines[i]])
        pull, turn = (np.concatenate([r[k] for r in lines[i]]) * factor for k in (1, 2))
        u = np.concatenate([r[3] for r in lines[i]])
        free = [end for end, s in (("start", 0.0), ("end", b["long"])) if (i, end) not in stands and not any(k[0] == i and abs(k[1] - s) < 3 for k in met)]
        ss, sw = np.abs(turn[:, 0]) * b["d"] / 2 / b["Is"], np.abs(turn[:, 1]) * b["w"] / 2 / b["Iw"]
        sigma = np.abs(pull[:, 2]) / b["A"] + (np.sqrt(ss**2 + sw**2) if b["round"] else ss + sw)
        tau = np.sqrt((pull[:, 0] / b["Aw"]) ** 2 + (pull[:, 1] / b["Ad"]) ** 2) + np.abs(turn[:, 2]) / b["Wt"]
        stress = np.sqrt(sigma**2 + 3 * tau**2).max()
        use = stress / fy
        stops = sorted({0.0, b["long"]} | {k[1] for k in met if k[0] == i})
        for s, t in zip(stops, stops[1:]):
            part = (at > s - 0.01) & (at < t + 0.01)
            if t - s < 1:
                continue
            hangs = (s == 0 and "start" in free) or (t == b["long"] and "end" in free)
            K = 2.0 if hangs else case.get("buckling_factor", 1.0)
            chi = _left(K * (t - s) * math.sqrt(b["A"] * fy / (math.pi**2 * E * min(b["Is"], b["Iw"]))))
            tilt = 1.0
            if b["warp"] and i not in steady:
                k = math.pi / (K * (t - s))
                critical = math.sqrt((k * k * E * b["Iw"]) * (E / 2.6 * b["J"] + k * k * E * b["warp"]))
                tilt = _left(math.sqrt(b["Is"] / (b["d"] / 2) * fy / critical))
            use = max(use, max(0.0, -pull[part, 2].min()) / b["A"] / chi / fy + ss[part].max() / tilt / fy + sw[part].max() / fy)
        line = u @ b["way"]
        chord = line[0] + np.outer(at / b["long"], line[-1] - line[0])
        if len(free) == 1:
            chord = line[-1] if free[0] == "start" else line[0]
        sag, goes = np.linalg.norm((line - chord)[:, :2], axis=1).max(), np.linalg.norm(u, axis=1).max()
        peak[i] = {"Length_mm": b["long"], "Pull_kN": max(pull[:, 2].max(), 0) / 1e3, "Push_kN": max(-pull[:, 2].min(), 0) / 1e3, "Shear_kN": np.hypot(pull[:, 0], pull[:, 1]).max() / 1e3,
                   "Moment_strong_kNm": np.abs(turn[:, 0]).max() / 1e6, "Moment_weak_kNm": np.abs(turn[:, 1]).max() / 1e6, "Twist_kNm": np.abs(turn[:, 2]).max() / 1e6,
                   "Stress_MPa": stress, "Use": use, "Deflection_mm": sag, "Moves_mm": goes}
        if use > worst[0]:
            worst = (float(use), b["name"])
        if use > case.get("max_use", 1.0) * 1.0005:
            out.append(f"{b['name']} is too weak: it uses {use:.0%} of its strength, {case.get('max_use', 1.0):.0%} is allowed")
        if case.get("max_deflection_ratio") and sag * case["max_deflection_ratio"] > b["long"] * 1.0005:
            out.append(f"{b['name']} bends {sag:.1f} mm, more than its length / {case['max_deflection_ratio']:g}")
        if case.get("max_move_mm") and goes > case["max_move_mm"] * 1.0005:
            out.append(f"{b['name']} moves {goes:.1f} mm, more than {case['max_move_mm']:g}")
    top_ = {k: max(p[k] for p in peak.values()) for k in next(iter(peak.values()))}
    for i, p in peak.items():
        fits = []
        for r in names.get(got[i]["name"], []):
            off = [k for k, v in p.items() if abs(float(r[k]) - v) > max(TOL * v, TOL / 4 * top_[k], 2e-3)]
            ratio = r["Length_over_deflection"]
            if ratio and abs(float(ratio) * p["Deflection_mm"] / p["Length_mm"] - 1) > 2 * TOL:
                off.append("Length_over_deflection")
            fits.append(off)
        if not fits:
            out.append(f"{got[i]['name']} isn't in strength.csv")
        elif all(fits):
            out.append(f"strength.csv is wrong for {got[i]['name']}: {', '.join(min(fits, key=len))}")
    return list(dict.fromkeys(out)), {"use": round(worst[0], 3), "member": worst[1], "left_out": sorted(haunches.values())}


def _left(slender):
    """What buckling curve d of EN 1993-1-1 leaves."""
    if slender < 0.2:
        return 1.0
    f = (1 + 0.76 * (slender - 0.2) + slender * slender) / 2
    return 1 / (f + math.sqrt(f * f - slender * slender))
