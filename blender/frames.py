"""Steel frames worked out: forces, bending, deflection and how much of its strength each member uses, by the stiffness method (straight members of one
section, elastic, small movements, Euler-Bernoulli bending). Plain numpy in N and mm, no Blender: strength.py takes the members from the model.

What a member may carry is judged as EN 1993-1-1 does for elastic sections, always on its most careful buckling curve (d), and for beams of I section
against tipping over sideways with the same bending all along. It says where a frame is too weak; that it is strong enough is for an engineer to say."""
import math

import numpy as np

G_PER_E = 1 / 2.6  # steel
CAREFUL = 0.76  # imperfection of buckling curve d
GRAVITY = 9.81
SPOTS = 24  # places between two stations where bending and deflection are read


def properties(s):
    """Of a section (framing.section): area, second moments strong (bending in its depth) and weak, twist, the shear areas, and how far its edges are."""
    b, d, shape = s["width"], s["depth"], s["shape"]
    out = {"half_width": b / 2, "half_depth": d / 2, "warp": 0.0, "round": shape in ("circle", "pipe"), "open": shape == "i"}
    if shape == "rectangle":
        long, short = max(b, d), min(b, d)
        twist = long * short**3 * (1 / 3 - 0.21 * short / long * (1 - short**4 / (12 * long**4)))
        return {**out, "area": b * d, "strong": b * d**3 / 12, "weak": d * b**3 / 12, "twist": twist, "shear_depth": b * d / 1.5, "shear_width": b * d / 1.5,
                "twist_stress": short / twist}
    if shape in ("circle", "pipe"):
        i = d - 2 * s["wall"] if shape == "pipe" else 0.0
        area, second = math.pi / 4 * (d * d - i * i), math.pi / 64 * (d**4 - i**4)
        shear = area * (0.5 if shape == "pipe" else 0.75)
        return {**out, "area": area, "strong": second, "weak": second, "twist": 2 * second, "shear_depth": shear, "shear_width": shear, "twist_stress": d / 2 / (2 * second)}
    if shape == "box":
        t = s["wall"]
        bi, di, middle = b - 2 * t, d - 2 * t, (b - t) * (d - t)
        return {**out, "area": b * d - bi * di, "strong": (b * d**3 - bi * di**3) / 12, "weak": (d * b**3 - di * bi**3) / 12, "twist": 2 * t * middle**2 / (b + d - 2 * t),
                "shear_depth": 2 * di * t, "shear_width": 2 * bi * t, "twist_stress": 1 / (2 * middle * t)}
    w, f, r = s["web"], s["flange"], s["radius"]
    h = d - 2 * f
    fillet, off, own = (1 - math.pi / 4) * r * r, r * (10 - 3 * math.pi) / (12 - 3 * math.pi), 0.00755 * r**4  # the round corner between web and flange
    strong = (b * d**3 - (b - w) * h**3) / 12 + 4 * (own + fillet * (h / 2 - off) ** 2)
    weak = (2 * f * b**3 + h * w**3) / 12 + 4 * (own + fillet * (w / 2 + off) ** 2)
    twist = (2 * b * f**3 + h * w**3) / 3
    return {**out, "area": 2 * b * f + h * w + 4 * fillet, "strong": strong, "weak": weak, "twist": twist, "shear_depth": h * w, "shear_width": 2 * b * f / 1.5,
            "twist_stress": max(f, w) / twist, "warp": weak * (d - f) ** 2 / 4}


def _cross(r):
    return np.array([[0, -r[2], r[1]], [r[2], 0, -r[0]], [-r[1], r[0], 0]])


def _stiff(p, e, long):
    """12 x 12 of a straight piece in its own axes (x across, y in its depth, z along): 3 ways and 3 turns at each end."""
    k = np.zeros((12, 12))
    for (a, b), v in (((2, 8), e * p["area"] / long), ((5, 11), e * G_PER_E * p["twist"] / long)):
        k[np.ix_([a, b], [a, b])] += v * np.array([[1, -1], [-1, 1]])
    for at, turn, second, sign in ((0, 4, p["weak"], 1), (1, 3, p["strong"], -1)):  # a turn about y moves along x with z, one about x against y
        s = np.array([1, sign, 1, sign])
        q = e * second / long**3 * np.array([[12, 6 * long, -12, 6 * long], [6 * long, 4 * long**2, -6 * long, 2 * long**2],
                                             [-12, -6 * long, 12, -6 * long], [6 * long, 2 * long**2, -6 * long, 4 * long**2]])
        i = [at, turn, at + 6, turn + 6]
        k[np.ix_(i, i)] += q * np.outer(s, s)
    return k


def _spread(w, long):
    """What a load per mm (own axes) does at the ends of a piece."""
    f = np.zeros(12)
    for i in range(3):
        f[i] = f[i + 6] = w[i] * long / 2
    f[4], f[10] = w[0] * long**2 / 12, -w[0] * long**2 / 12
    f[3], f[9] = -w[1] * long**2 / 12, w[1] * long**2 / 12
    return f


def _nearest(a, b):
    """How far along a and along b two members come closest."""
    da, db, r = a["axes"][:, 2], b["axes"][:, 2], b["start"] - a["start"]
    c = float(da @ db)
    if 1 - c * c < 1e-6:  # one behind the other
        ends = [(s, min(max(float((a["start"] + da * s - b["start"]) @ db), 0), b["length"])) for s in (0.0, a["length"])]
        return min(ends, key=lambda st: np.linalg.norm(a["start"] + da * st[0] - b["start"] - db * st[1]))
    s = min(max((float(r @ da) - c * float(r @ db)) / (1 - c * c), 0.0), a["length"])
    t = min(max(float((da * s - r) @ db), 0.0), b["length"])  # from there, for one of them may end before the lines come closest
    return min(max(float((r + db * t) @ da), 0.0), a["length"]), t


def solve(members, joints, about):
    """members: [{"name", "start" (the middle of its section there), "length", "axes" (its own x across, y in its depth, z along, as columns), "section",
    "pinned" (both ends hinged), "supports": {"start" or "end": "fixed", "pinned" or "sliding"}, "loads": [{"per_mm"} or {"force", "at"}]}], joints:
    pairs of names; about: {"e_mpa", "yield_mpa", "density" (kg/m3), "factor" (on every load, for strength), "buckling" (length factor)}.
    Returns {"members": what the list says of each, "reactions", "state": all that the verifier needs to prove it}."""
    e, by = about["e_mpa"], {m["name"]: n for n, m in enumerate(members)}
    props = [properties(m["section"]) for m in members]
    stations, meets = [{0.0, m["length"]} for m in members], []
    snap = lambda n, s: next((v for v in stations[n] if abs(v - s) < 1.0), s)  # noqa: E731
    for one, other in joints:
        a, b = by[one], by[other]
        s, t = (snap(n, v) for n, v in zip((a, b), _nearest(members[a], members[b])))
        stations[a].add(s)
        stations[b].add(t)
        meets.append(((a, s), (b, t)))
    for n, m in enumerate(members):
        for load in m["loads"]:
            if "at" in load:
                stations[n].add(snap(n, float(load["at"])))
    stations = [sorted(s) for s in stations]

    # places that move as one: every joint, and every station by itself
    root = {(n, s): (n, s) for n, all_ in enumerate(stations) for s in all_}

    def find(k):
        while root[k] != k:
            k = root[k]
        return k
    for a, b in meets:
        root[find(b)] = find(a)
    spot = lambda n, s: members[n]["start"] + members[n]["axes"][:, 2] * s  # noqa: E731
    joined = {k for pair in meets for k in pair}
    place, size, ties = {}, 0, {}
    for k in root:
        if find(k) == k:
            place[k], size = size, size + 6
    for (n, s) in root:
        m, r = members[n], find((n, s))
        tie = np.zeros((6, 6))  # its movement from its joint's
        tie[:3, :3], tie[3:, 3:] = np.eye(3), np.eye(3)
        tie[:3, 3:] = -_cross(spot(n, s) - spot(*r))
        cols, rows = list(range(place[r], place[r] + 6)), tie
        if m["pinned"] and (n, s) in joined and s in (0.0, m["length"]):  # it turns by itself, but for its twist
            x, y, z = m["axes"].T
            rows = np.zeros((6, 8))
            rows[:3, :6] = tie[:3]
            rows[3:, 3:6] = np.outer(z, z)
            rows[3:, 6], rows[3:, 7] = x, y
            cols, size = [*cols, size, size + 1], size + 2
        ties[n, s] = (cols, rows)

    stiff, load, kept = np.zeros((size, size)), np.zeros(size), []
    for n, m in enumerate(members):
        turn = np.kron(np.eye(4), m["axes"])
        weight = np.array([0, 0, -props[n]["area"] * about["density"] * 1e-9 * GRAVITY])
        every = weight + sum((np.array(q["per_mm"], float) for q in m["loads"] if "per_mm" in q), np.zeros(3))
        for a, b in zip(stations[n], stations[n][1:]):
            own, w = _stiff(props[n], e, b - a), m["axes"].T @ every
            k, f = turn @ own @ turn.T, turn @ _spread(w, b - a)
            (ca, ta), (cb, tb) = ties[n, a], ties[n, b]
            tie, cols = np.zeros((12, len(ca) + len(cb))), [*ca, *cb]
            tie[:6, :len(ca)], tie[6:, len(ca):] = ta, tb
            np.add.at(stiff, np.ix_(cols, cols), tie.T @ k @ tie)
            np.add.at(load, cols, tie.T @ f)
            kept.append((n, a, b, own, w))
        for q in m["loads"]:
            if "at" in q:
                cols, tie = ties[n, min(stations[n], key=lambda v: abs(v - float(q["at"])))]
                np.add.at(load, cols, tie[:3].T @ np.array(q["force"], float))
    held, whose = [], []
    for n, m in enumerate(members):
        for end, kind in m["supports"].items():
            s = 0.0 if end == "start" else m["length"]
            cols, tie = ties[n, s]
            x, y, z = m["axes"].T
            ways = {"fixed": [*((v, 0) for v in np.eye(3)), *((v, 1) for v in np.eye(3))], "pinned": [*((v, 0) for v in np.eye(3)), (z, 1)],
                    "sliding": [(x, 0), (y, 0), (z, 1)]}[kind]
            for v, turning in ways:
                row = np.zeros(size)
                np.add.at(row, cols, v @ tie[3 * turning:3 * turning + 3])
                held.append(row)
                whose.append((n, end, v, turning))
    if not held:
        raise ValueError(f"{members[0]['name']} isn't held anywhere: the frame needs supports")
    scale = max(m["length"] for m in members)
    top = float(np.abs(np.diag(stiff)).max())
    grid = np.zeros((size + len(held),) * 2)
    grid[:size, :size], grid[size:, :size] = stiff / top, np.array(held)
    grid[:size, size:] = np.array(held).T
    nudge = np.random.default_rng(1).standard_normal(size) * max(1.0, np.abs(load).max()) * 1e-3  # finds what is loose but not loaded
    right = np.zeros((size + len(held), 2))
    right[:size, 0], right[:size, 1] = load / top, nudge / top
    try:
        got = np.linalg.solve(grid, right)
    except np.linalg.LinAlgError:
        got = np.full((size + len(held), 2), 1e30)  # it moves without end
    move = lambda n, s, c=0: ties[n, s][1] @ got[ties[n, s][0], c]  # noqa: E731
    if not np.isfinite(got).all() or max(np.abs(move(n, s, c)[:3]).max() for n, s in ties for c in (0, 1)) > 10 * scale or np.abs(grid @ got - right).max() > 1e-6 * max(np.abs(right).max(), 1e-12):
        far = {n: max(np.abs(np.nan_to_num(move(n, s, c)[:3], nan=1e30, posinf=1e30)).max() for s in stations[n] for c in (0, 1)) for n in range(len(members))}
        raise ValueError(f"{members[max(far, key=far.get)]['name']} isn't held firmly: the frame can move or fall. Add supports or braces, or take members out of pinned")
    pulls = got[size:, 0] * top

    pieces = [[] for _ in members]
    for n, a, b, own, w in kept:
        axes = members[n]["axes"]
        u = np.concatenate([axes.T @ v for s in (a, b) for v in np.split(move(n, s), 2)])
        force = own @ u - _spread(w, b - a)  # of what is beside the piece on its ends
        pieces[n].append({"from": a, "to": b, "u": u, "force": force, "w": w})
    out = [_judge(m, p, pieces[n], about, {s for i, s in joined if i == n}) for n, (m, p) in enumerate(zip(members, props))]
    reactions = []
    for i, (n, end, v, turning) in enumerate(whose):
        if not reactions or reactions[-1]["at"] != (n, end):
            reactions.append({"at": (n, end), "member": members[n]["name"], "end": end, "force": np.zeros(3), "moment": np.zeros(3)})
        reactions[-1]["moment" if turning else "force"] -= v * pulls[i] * about["factor"]
    state = [{"name": m["name"], "pieces": [{"from": q["from"], "to": q["to"], "moves": [move(n, s).tolist() for s in (q["from"], q["to"])],
                                             "forces": (np.kron(np.eye(4), m["axes"]) @ q["force"]).tolist()} for q in pieces[n]]} for n, m in enumerate(members)]
    return {"members": out, "reactions": [{k: v for k, v in r.items() if k != "at"} for r in reactions], "state": state,
            "meets": [[members[a]["name"], s, members[b]["name"], t] for (a, s), (b, t) in meets]}


def reduction(slender):
    """How much of its strength is left to something this slender (EN 1993-1-1, 6.3.1.2, curve d)."""
    if slender <= 0.2:
        return 1.0
    phi = 0.5 * (1 + CAREFUL * (slender - 0.2) + slender**2)
    return min(1.0, 1 / (phi + math.sqrt(phi**2 - slender**2)))


def _judge(m, p, pieces, about, joined):
    """What the list says of one member. Forces and stresses with the load factor, deflection without."""
    e, fy, factor = about["e_mpa"], about["yield_mpa"], about["factor"]
    rows, line, places = [], [], []
    for q in pieces:
        long, f, w, u = q["to"] - q["from"], q["force"], q["w"], q["u"]
        z = np.linspace(0, long, SPOTS + 1)
        normal, vx, vy = -(f[2] + w[2] * z), f[0] + w[0] * z, f[1] + w[1] * z
        strong, weak = f[3] + f[1] * z + w[1] * z * z / 2, f[4] - f[0] * z - w[0] * z * z / 2
        rows.append(np.stack([normal, vx, vy, strong, weak, np.full(len(z), f[5])], 1))
        k = z / long
        h = np.stack([1 - 3 * k**2 + 2 * k**3, long * (k - 2 * k**2 + k**3), 3 * k**2 - 2 * k**3, long * (k**3 - k**2)], 1)
        bulge = z**2 * (long - z) ** 2 / (24 * e)
        line.append(np.stack([h @ (u[0], u[4], u[6], u[10]) + w[0] * bulge / p["weak"], h @ (u[1], -u[3], u[7], -u[9]) + w[1] * bulge / p["strong"], (1 - k) * u[2] + k * u[8]], 1))
        places.append(q["from"] + z)
    force, line, at = np.concatenate(rows) * factor, np.concatenate(line), np.concatenate(places)
    n, vx, vy, strong, weak, twist = force.T
    bend = np.abs(strong) / p["strong"] * p["half_depth"], np.abs(weak) / p["weak"] * p["half_width"]
    direct = np.abs(n) / p["area"] + (np.hypot(*bend) if p["round"] else bend[0] + bend[1])
    slide = np.hypot(vx / p["shear_width"], vy / p["shear_depth"]) + np.abs(twist) * p["twist_stress"]
    stress = np.sqrt(direct**2 + 3 * slide**2)

    loose = [s for s in (0.0, m["length"]) if s not in joined and ("start" if s == 0 else "end") not in m["supports"]]
    held = sorted({0.0, m["length"], *joined} - set(loose))
    worst, governs = float(stress.max()) / fy, "stress"
    for a, b in zip([0.0, *held], [*held, m["length"]]):  # between places where it is held, and what hangs over
        here = (at >= a - 1e-6) & (at <= b + 1e-6)
        if b - a < 1 or not here.any():
            continue
        long = (b - a) * (2.0 if loose and (a in loose or b in loose or not held) else about["buckling"])
        press = max(0.0, float(-n[here].min())) / p["area"]
        lean = [long / math.pi * math.sqrt(p["area"] * fy / (e * p[way])) for way in ("strong", "weak")]
        tip = 1.0
        if p["warp"] and not m.get("sideways"):
            may = math.pi / long * math.sqrt(e * p["weak"] * (e * G_PER_E * p["twist"] + (math.pi / long) ** 2 * e * p["warp"]))
            tip = reduction(math.sqrt(p["strong"] / p["half_depth"] * fy / may))
        use = press / (reduction(max(lean)) * fy) + float(bend[0][here].max()) / (tip * fy) + float(bend[1][here].max()) / fy
        if use > worst * 1.0001:
            worst, governs = use, "buckling" if press / reduction(max(lean)) >= float(bend[0][here].max()) / tip else "tipping sideways"
    base = line[0] + (line[-1] - line[0]) * (at / m["length"])[:, None]
    if len(loose) == 1:  # measured from its held end
        base = line[-1] if loose[0] == 0 else line[0]
    sag = np.linalg.norm((line - base)[:, :2], axis=1).max()
    big = lambda v: float(np.abs(v).max())  # noqa: E731
    return {"name": m["name"], "section": m["section"]["name"], "length": m["length"], "pull": float(max(n.max(), 0)), "push": float(max(-n.min(), 0)), "shear": float(np.hypot(vx, vy).max()),
            "moment_strong": big(strong), "moment_weak": big(weak), "twist": big(twist), "stress": float(stress.max()), "use": worst, "governs": governs,
            "deflection": float(sag), "moves": float(np.linalg.norm(line, axis=1).max())}
