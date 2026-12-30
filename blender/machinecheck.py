"""Measures a pump, an exchanger or equipment from simple shapes on its finished solid: is there metal where the job says so and none beside it, and is every
nozzle open, of its size and in its place. Shares no code with machines.py, which decided the shapes. Millimetres, in the job's own axes: z up from its foot."""
import math

import numpy as np

import pipecheck as pc
from vesselcheck import Solid

IN, OUT = 4.0, 5.0  # mm inside and outside a surface that are looked at
# relief valves by orifice letter, read from the maker's table a second time: inlet, outlet, inlet face to outlet's middle line, valve's middle line to outlet face, height
VALVES = {"D": (25, 50, 105, 114, 426), "E": (25, 50, 105, 114, 426), "F": (40, 50, 124, 121, 515), "G": (40, 80, 124, 121, 515), "H": (40, 80, 130, 124, 521), "J": (50, 80, 137, 124, 527),
          "K": (80, 100, 156, 162, 661), "L": (80, 100, 156, 165, 769), "M": (100, 150, 178, 184, 756), "N": (100, 150, 197, 210, 959), "P": (100, 150, 181, 229, 940)}
AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}


def class_problems(f, cls, sort):
    """Is it called in the model what the job says it is? cls: its IFC4 class; sort: its PredefinedType."""
    want = {"pump": ("IfcPump", "ENDSUCTION"), "exchanger": ("IfcHeatExchanger", "SHELLANDTUBE"), "relief": ("IfcValve", "PRESSURERELIEF")}
    other = {"compressor": "IfcCompressor", "filter": "IfcFilter"}
    kind, exact = next((v for k, v in want.items() if k in f), (other.get(f.get("kind"), "IfcBuildingElementProxy"), None))
    if cls != kind:
        return [f"it is an {cls} in the model, not an {kind}"]
    return [f"its type in the model is {sort}, not {exact}"] if exact and sort != exact else []


def asked(value, f):
    """What the job asks for, as numbers: {"pump" | "exchanger" | "shapes", "nozzles": [{"name", "size", "flange", "facing", "at", "between"}]}."""
    flange = f.get("flange", "PN16")
    many = lambda v: [value(x) for x in v]  # noqa: E731
    hole = lambda name, size, facing, at, between=None, own=None: {"name": name, "size": size, "facing": np.array(facing, float), "at": np.array(at, float),  # noqa: E731
                                                                   "between": between, "flange": own or flange}
    if "pump" in f:
        p = f["pump"]
        shaft = value(p["shaft_mm"])
        return {"pump": {"shaft": shaft, "base": many(p["base_mm"]), "motor": many(p["motor_mm"])},
                "nozzles": [hole("Suction", p["suction"], (-1, 0, 0), (-value(p["suction_face_mm"]), 0, shaft)), hole("Discharge", p["discharge"], (0, 0, 1), (0, 0, shaft + value(p["discharge_face_mm"])))]}
    if "exchanger" in f:
        x = f["exchanger"]
        high, face, long, channel = (value(x[k]) for k in ("centre_mm", "face_mm", "length_mm", "channel_mm"))
        # where along the unit a nozzle is isn't asked for, only on which part and which half of it
        return {"exchanger": {"shell": value(x["shell_mm"]), "long": long, "high": high, "channel": channel},
                "nozzles": [hole("Shell in", x["shell_in"], (0, 0, 1), (0, 0, high + face), (long / 2, long)), hole("Shell out", x["shell_out"], (0, 0, -1), (0, 0, high - face), (0, long / 2)),
                            hole("Tube in", x["tube_in"], (0, 0, -1), (0, 0, high - face), (-channel, 0)), hole("Tube out", x["tube_out"], (0, 0, 1), (0, 0, high + face), (-channel, 0))]}
    if "relief" in f:
        v = f["relief"]
        if "orifice" in v:
            a, b, high, out, tall = VALVES[v["orifice"]]
            a, b = f"DN{a}", f"DN{b}"
        else:
            a, b, high, out, tall = v["inlet"], v["outlet"], *(value(v[k]) for k in ("centre_mm", "outlet_mm", "height_mm"))
        return {"relief": {"centre": high, "height": tall}, "nozzles": [hole("Inlet", a, (0, 0, -1), (0, 0, 0), None, v.get("inlet_flange", "CLASS150")),
                                                                        hole("Outlet", b, (1, 0, 0), (out, 0, high), None, v.get("outlet_flange", "CLASS150"))]}
    made = []
    for s in f["shapes"]:
        at = np.array(many(s["at_mm"]))
        if "box_mm" in s:
            half = np.array(many(s["box_mm"])) / 2
            made.append({"middle": at + [0, 0, half[2]], "half": half})
        else:
            *wide, long = many(s.get("cylinder_mm") or s["cone_mm"])
            made.append({"foot": at, "way": np.array(AXES[s.get("along", "z")], float), "long": long, "radii": (wide[0] / 2, wide[-1] / 2)})
    turned = {sign + k: np.array(v) * (1 if sign == "+" else -1) for k, v in AXES.items() for sign in "+-"}
    return {"shapes": made, "nozzles": [hole(n["name"], n["size"], turned[n["facing"]], many(n["at_mm"]), None, n.get("flange")) for n in f.get("nozzles", [])]}


def deep(s, p):
    """How deep points lie in a shape, about: more than 0 inside, less outside."""
    if "half" in s:
        return (s["half"] - np.abs(p - s["middle"])).min(1)
    q = p - s["foot"]
    up = q @ s["way"]
    off = np.linalg.norm(q - np.outer(up, s["way"]), axis=1)
    a, b = s["radii"]
    side = (a + (b - a) * np.clip(up / s["long"], -0.2, 1.2) - off) / math.hypot(1, (b - a) / s["long"])
    return np.minimum(side, np.minimum(up, s["long"] - up))


def about(s):
    """Points spread over a shape's skin, each with its way out."""
    if "half" in s:
        t, out = np.linspace(-0.97, 0.97, 9), []
        for k in range(3):
            for sign in (-1, 1):
                n = np.zeros(3)
                n[k] = sign
                for a in t:
                    for b in t:
                        p = np.insert([a, b], k, sign) * s["half"]
                        out.append((s["middle"] + p, n))
        return out
    one = np.cross(s["way"], [0, 0, 1.0] if abs(s["way"][2]) < 0.9 else [1.0, 0, 0])
    one /= np.linalg.norm(one)
    two, (a, b), out = np.cross(s["way"], one), s["radii"], []
    for t in np.arange(24) * math.pi / 12 + 0.07:
        way = one * math.cos(t) + two * math.sin(t)
        n = way - s["way"] * (b - a) / s["long"]
        out += [(s["foot"] + s["way"] * s["long"] * k + way * (a + (b - a) * k), n / np.linalg.norm(n)) for k in np.linspace(0.04, 0.96, 9)]
        out += [(s["foot"] + s["way"] * s["long"] * k + way * r * q, s["way"] * (2 * k - 1)) for k, r in ((0, a), (1, b)) for q in (0.1, 0.4, 0.7, 0.93)]
    return out


class Metal:
    """Where a mesh of closed solids, some running into others, has metal: how many of them a point is in, counted along one skew line."""

    WAY = np.array([0.5377, 0.2869, 0.7929])

    def __init__(self, verts, faces):
        way = self.WAY / np.linalg.norm(self.WAY)
        one = np.cross(way, [0, 0, 1.0])
        one /= np.linalg.norm(one)
        self.turn = np.array([one, np.cross(way, one), way]).T
        self.tri = (np.asarray(verts, float) @ self.turn)[np.asarray(faces, int)]

    def at(self, points):
        p = np.atleast_2d(np.asarray(points, float)) @ self.turn
        a, b, c = self.tri[:, 0], self.tri[:, 1], self.tri[:, 2]
        area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        ok = np.abs(area) > 1e-9
        a, b, c, area = a[ok], b[ok], c[ok], area[ok]
        out = np.zeros(len(p), int)
        for k, q in enumerate(p):
            u = ((c[:, 0] - b[:, 0]) * (q[1] - b[:, 1]) - (c[:, 1] - b[:, 1]) * (q[0] - b[:, 0])) / area
            v = ((a[:, 0] - c[:, 0]) * (q[1] - c[:, 1]) - (a[:, 1] - c[:, 1]) * (q[0] - c[:, 0])) / area
            w = 1 - u - v
            hit = (u >= 0) & (v >= 0) & (w >= 0)
            above = hit & (u * a[:, 2] + v * b[:, 2] + w * c[:, 2] > q[2])
            out[k] = int(np.sign(area[above]).sum())
        return out > 0


def measure(verts, faces, want):
    v, f = np.asarray(verts, float), np.asarray(faces, int)
    metal, solid, problems = Metal(v, f), Solid(v, f), []
    if abs(v[:, 2].min()) > 1:
        problems.append(f"its foot is {v[:, 2].min():.0f} mm above where it should stand")

    def look(what, full, empty):
        for points, there in ((full, True), (empty, False)):
            wrong = np.flatnonzero(metal.at(points) != there) if len(points) else ()
            if len(wrong):
                p = np.asarray(points)[wrong[0]]
                problems.append(f"{what}: {'no metal' if there else 'metal'} at ({', '.join(f'{c:.0f}' for c in p)}), where there should be {'some' if there else 'none'}")
                return
    seen = _nozzles(v, f, solid, want["nozzles"], problems)
    if "pump" in want:
        _pump(v, want["pump"], look, problems)
    elif "exchanger" in want:
        _exchanger(want["exchanger"], look)
    elif "relief" in want:
        _relief(v, want, look, problems)
    else:
        _shapes(v, want, look, problems)
    return {"problems": problems, "over_all_mm": [round(float(x), 1) for x in np.ptp(v, axis=0)], "nozzles": seen}


def _nozzles(v, f, solid, nozzles, problems):
    open_, used, seen = pc.mouths(v, f), set(), []
    for n in nozzles:
        near = []
        for i, m in enumerate(open_):
            if i in used or m["facing"] @ n["facing"] < 0.999 or n["between"] and not n["between"][0] < m["at"][0] < n["between"][1]:
                continue
            near.append((float(np.linalg.norm((m["at"] - n["at"])[1 if n["between"] else 0:])), i))
        if not near or min(near)[0] > 100:
            problems.append(f"nozzle {n['name']} isn't there, or isn't open")
            continue
        gap, i = min(near)
        used.add(i)
        m, (across, circle, bolts) = open_[i], pc.FACES[n["flange"]][int(n["size"][2:])]
        if gap > 1:
            problems.append(f"nozzle {n['name']} is {gap:.0f} mm from its place")
        if abs(m["od"] - across) > 1 or not m["bolts"] or m["bolts"][1] != bolts or abs(m["bolts"][0] - circle) > 1:
            problems.append(f"nozzle {n['name']} hasn't the flange of a {n['size']} {n['flange']}")
        h = solid.hits(m["at"] + n["facing"] * 5, -n["facing"])
        if not len(h) or h[0] < 40:
            problems.append(f"nozzle {n['name']} is shut at its face" if len(h) else f"nozzle {n['name']} leads nowhere")
        seen.append({"name": n["name"], "size": n["size"], "face_mm": [round(float(c), 1) for c in m["at"]]})
    if any(i not in used and m["bolts"] for i, m in enumerate(open_)):
        problems.append("it has a nozzle that isn't in the job")
    return seen


def _pump(v, p, look, problems):
    long, wide, high = p["base"]
    foot = v[v[:, 2] < 1]
    lo, hi = foot.min(0), foot.max(0)
    if abs(hi[0] - lo[0] - long) > 1 or abs(hi[1] - lo[1] - wide) > 1:
        problems.append(f"its base is {hi[0] - lo[0]:.0f} x {hi[1] - lo[1]:.0f} mm, not {long:g} x {wide:g}")
    corners = [(x, y) for x in (lo[0] + IN, hi[0] - IN) for y in (lo[1] + IN, hi[1] - IN)]
    look("base", [(*c, high - IN) for c in corners], [(*c, high + OUT) for c in corners])
    d, deep_ = p["motor"]
    end = v[v[:, 2] > high + 5][:, 0].max()
    sides = lambda xs, r: [(x, side * r, p["shaft"] + 2) for x in xs for side in (-1, 1)]  # noqa: E731
    along = np.linspace(end - deep_ + IN, end - IN, 7)
    look("motor", sides(along, d / 2 - IN), [*sides(along, d / 2 + OUT), *sides([end - deep_ - OUT], 0.46 * d)])


def _relief(v, want, look, problems):
    r = want["relief"]
    if abs(v[:, 2].max() - r["height"]) > 1:
        problems.append(f"it is {v[:, 2].max():.0f} mm high, not {r['height']:g}")
    look("bonnet", [(3, 2, z) for z in np.linspace(r["centre"] + 60, v[:, 2].max() - IN, 9)], [])
    wide = max(pc.FACES[n["flange"]][int(n["size"][2:])][0] for n in want["nozzles"]) / 2
    if abs(v[:, 1]).max() > wide + 1 or v[:, 0].min() < -wide - 1 or v[:, 0].max() > want["nozzles"][1]["at"][0] + 1:
        problems.append("something sticks out beside its flanges")


def _exchanger(x, look):
    r, high = x["shell"] / 2, x["high"]
    sides = lambda xs, off: [(x_, side * off, high + 2) for x_ in xs for side in (-1, 1)]  # noqa: E731
    shell, channel = np.linspace(50, x["long"] - IN, 15), np.linspace(-x["channel"] + IN, -50, 7)
    look("shell", sides(shell, r - IN), [*sides(shell, r + OUT), *sides([x["long"] + 0.15 * 2 * r], r - IN)])
    look("channel", sides(channel, r - IN), [*sides(channel, r + OUT), *sides([-x["channel"] - 50], r - IN)])


def _shapes(v, want, look, problems):
    shapes = want["shapes"]

    def by_nozzle(p, more):
        near = np.zeros(len(p), bool)
        for n in want["nozzles"]:
            q = p - n["at"]
            back = -(q @ n["facing"])
            off = np.linalg.norm(q + np.outer(back, n["facing"]), axis=1)
            near |= (back > -more) & (off < pc.FACES[n["flange"]][int(n["size"][2:])][0] / 2 + more)
        return near
    for k, s in enumerate(shapes, 1):
        skin = about(s)
        full, empty = (np.array([p + n * by for p, n in skin]) for by in (-IN, OUT))
        full = full[deep(s, full) > 0.5]
        free = np.max([deep(o, empty) for o in shapes], axis=0) < -1
        look(f"shape {k}", full, empty[free & ~by_nozzle(empty, 3)])
    beside = (np.max([deep(o, v) for o in shapes], axis=0) < -1) & ~by_nozzle(v, 1)
    if beside.any():
        problems.append(f"something at ({', '.join(f'{c:.0f}' for c in v[beside][0])}) isn't in the job")
