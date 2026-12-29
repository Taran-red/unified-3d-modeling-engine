"""Pumps, and equipment put together from boxes, cylinders and cones, as plain numbers in mm: which solids, and where the nozzles are. No Blender and no IFC:
machinework.py turns this into solids, and check_job uses it to refuse what can't be made. The verifier measures the result with machinecheck.py, which shares
nothing with this.

In the machine's own axes z goes up from its foot. A pump's shaft runs along x: 0, 0 is under the middle of its discharge, the suction faces -x and the motor
stands at +x, as horizontal end suction pumps are built (the layout ISO 2858 gives sizes for). Only what a data sheet gives is asked for: the nozzles, the shaft's
height, the base and the motor. The rest is a plain shape of a likely size.
"""
import math

import numpy as np

import piping

WAYS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
NEAR = 0.5  # mm: this close counts as touching


def box(part, lo, hi):
    return {"kind": "box", "part": part, "lo": np.array(lo, float), "hi": np.array(hi, float)}


def rod(part, start, end, d0, d1=None):
    """A cylinder, or a cone when its ends differ."""
    return {"kind": "round", "part": part, "start": np.array(start, float), "end": np.array(end, float), "ends": (d0, d0 if d1 is None else d1)}


def inside(s, p, more=0.0):
    """Is a point in a solid, or less than `more` mm from it (measured across)?"""
    if s["kind"] == "box":
        return bool((p >= s["lo"] - more).all() and (p <= s["hi"] + more).all())
    way, long = _along(s)
    at = (p - s["start"]) @ way
    if not -more <= at <= long + more:
        return False
    r = np.interp(at, (0, long), s["ends"]) / 2
    return float(np.linalg.norm(p - s["start"] - way * at)) <= r + more


def _along(s):
    long = float(np.linalg.norm(s["end"] - s["start"]))
    return (s["end"] - s["start"]) / long, long


def _points(s):
    """Points all over a solid's skin."""
    if s["kind"] == "box":
        t = np.linspace(0, 1, 13)
        flat = [(a, b, c) for a in t for b in t for c in t if a in (0, 1) or b in (0, 1) or c in (0, 1)]
        return s["lo"] + np.array(flat) * (s["hi"] - s["lo"])
    way, long = _along(s)
    one = np.cross(way, [0, 0, 1.0] if abs(way[2]) < 0.9 else [1.0, 0, 0])
    one /= np.linalg.norm(one)
    two, turns = np.cross(way, one), np.arange(48) * math.pi / 24
    ring = lambda at, r: s["start"] + way * at + np.outer(np.cos(turns), one) * r + np.outer(np.sin(turns), two) * r  # noqa: E731
    sides = [ring(k * long, np.interp(k, (0, 1), s["ends"]) / 2) for k in np.linspace(0, 1, 13)]
    return np.concatenate([*sides, *(ring(k * long, s["ends"][k] / 2 * q) for k in (0, 1) for q in (0, 0.3, 0.6, 0.85))])


def _touch(a, b):
    return any(inside(b, p, NEAR) for p in _points(a)) or any(inside(a, p, NEAR) for p in _points(b))


def loose(solids):
    """The numbers of solids that don't hang together with the first one."""
    held, todo = {0}, [0]
    while todo:
        k = todo.pop()
        for i in range(len(solids)):
            if i not in held and _touch(solids[k], solids[i]):
                held.add(i)
                todo.append(i)
    return [i for i in range(len(solids)) if i not in held]


def _meets(s, p, way):
    """How far along a line from p a solid begins, or None."""
    if s["kind"] == "box":
        near, far = 0.0, math.inf
        for i in range(3):
            if abs(way[i]) < 1e-9:
                if not s["lo"][i] <= p[i] <= s["hi"][i]:
                    return None
                continue
            a, b = sorted(((s["lo"][i] - p[i]) / way[i], (s["hi"][i] - p[i]) / way[i]))
            near, far = max(near, a), min(far, b)
        return near if near <= far else None
    axis, long = _along(s)
    r0, k = s["ends"][0] / 2, (s["ends"][1] - s["ends"][0]) / 2 / long
    q, found = p - s["start"], []
    if inside(s, p):
        return 0.0
    u, v = q @ axis, way @ axis
    a = way @ way - v * v - k * k * v * v
    b = 2 * (q @ way - u * v - (r0 + k * u) * k * v)
    c = q @ q - u * u - (r0 + k * u) ** 2
    if abs(a) > 1e-12:
        d = b * b - 4 * a * c
        if d >= 0:
            found += [t for t in ((-b - math.sqrt(d)) / 2 / a, (-b + math.sqrt(d)) / 2 / a) if t >= 0 and -1e-9 <= u + v * t <= long + 1e-9]
    elif abs(b) > 1e-12 and -c / b >= 0 and -1e-9 <= u - v * c / b <= long + 1e-9:
        found.append(-c / b)
    if abs(v) > 1e-9:
        for at, wide in ((0.0, s["ends"][0]), (long, s["ends"][1])):
            t = (at - u) / v
            if t >= 0 and np.linalg.norm(q + way * t - axis * at) <= wide / 2 + 1e-9:
                found.append(t)
    return min(found, default=None)


def nozzle(solids, name, size, face, facing, flange, wall=None, room=10):
    """A flanged pipe from its face straight back into the body, as far as its whole width needs. room: how much of it shows behind the flange's neck."""
    size, face, facing = piping.pipe_size(size, wall), np.array(face, float), np.array(WAYS[facing], float)
    neck = piping.FLANGES[flange][size["dn"]][5]
    if any(inside(s, face + facing * 0.01) for s in solids):
        raise ValueError(f"nozzle {name}: its face is inside the body")
    one = np.array([0, 0, 1.0]) if abs(facing[2]) < 0.5 else np.array([1.0, 0, 0])
    two = np.cross(facing, one)
    rim = [face + (one * math.cos(t) + two * math.sin(t)) * size["od"] / 2 for t in np.arange(24) * math.pi / 12]
    far = []
    for p in [face, *rim]:
        hits = [t for t in (_meets(s, p, -facing) for s in solids) if t is not None]
        if not hits:
            raise ValueError(f"nozzle {name}: its pipe, {size['od']:g} mm wide, goes back beside the body instead of into it")
        far.append(min(hits))
    if min(far) < neck + room:
        raise ValueError(f"nozzle {name}: its face is {min(far):.0f} mm from the body, and flange and neck need {neck + room:g} mm")
    return {"name": name, "size": size, "standard": flange, "facing": facing, "face": face, "start": face - facing * (max(far) + 1.0), "neck": neck}


def _apart(nozzles):
    names = [n["name"] for n in nozzles]
    for i, a in enumerate(nozzles):
        if names.count(a["name"]) > 1:
            raise ValueError(f"two nozzles are called {a['name']}")
        for b in nozzles[i + 1:]:
            wide = sum(piping.FLANGES[n["standard"]][n["size"]["dn"]][0] / 2 for n in (a, b))
            if np.linalg.norm(a["face"] - b["face"]) < wide and a["facing"] @ b["facing"] > -0.5:
                raise ValueError(f"nozzles {a['name']} and {b['name']} are too near each other")
    return nozzles


def shapes(asked, nozzles=(), flange="PN16"):
    """asked: [{"box": (x, y, z), "at": the middle of its underside} | {"cylinder": (diameter, length) or "cone": (diameter, diameter, length), "along": "x" | "y" |
    "z", "at": where its middle line starts}]; nozzles: [{"name", "size", "face", "facing", "flange", "wall"}]."""
    solids = []
    for k, s in enumerate(asked, 1):
        at = np.array(s["at"], float)
        size = s.get("box") or s.get("cylinder") or s["cone"]
        if min(size) <= 0:
            raise ValueError(f"shape {k}: every size has to be more than 0")
        if "box" in s:
            solids.append(box(f"shape {k}", at - [size[0] / 2, size[1] / 2, 0], at + [size[0] / 2, size[1] / 2, size[2]]))
        else:
            way = np.array(WAYS["+" + s.get("along", "z")], float)
            solids.append(rod(f"shape {k}", at, at + way * size[-1], *size[:-1]))
    low = min(_points(s)[:, 2].min() for s in solids)
    if abs(low) > NEAR:
        raise ValueError(f"its lowest point is {low:g} mm from the floor it stands on: put a shape at height 0")
    for i in loose(solids):
        raise ValueError(f"shape {i + 1} doesn't touch the others")
    return {"solids": solids, "nozzles": _apart([nozzle(solids, n["name"], n["size"], n["face"], n["facing"], n.get("flange", flange), n.get("wall")) for n in nozzles])}


def pump(suction, discharge, shaft, suction_face, discharge_face, base, motor, casing=None, flange="PN16"):
    """shaft: its height above the foot; suction_face: from the discharge's middle line to the suction's face; discharge_face: from the shaft to the discharge's face;
    base: (long, wide, high); motor: (diameter, length); casing: its diameter, when known."""
    s, d = piping.pipe_size(suction), piping.pipe_size(discharge)
    long, wide, high = (float(v) for v in base)
    across, deep = (float(v) for v in motor)
    neck = {k: piping.FLANGES[flange][v["dn"]][5] for k, v in (("suction", s), ("discharge", d))}
    if shaft - across / 2 < high:
        raise ValueError(f"the motor, {across:g} mm across, doesn't fit between the shaft at {shaft:g} mm and the base, {high:g} mm high")
    room = min(shaft - high - 20, discharge_face - neck["discharge"] - 30, 600)  # what the casing's radius can be
    least = max(d["od"], s["od"]) / 2 + 20
    if casing is None and room < least:
        low = discharge_face - neck["discharge"] - 30 < shaft - high - 20
        raise ValueError(f"the discharge's face is only {discharge_face:g} mm above the shaft: no casing fits under it" if low else f"the shaft at {shaft:g} mm is too low for a casing above the base")
    body = float(casing) if casing else 2 * min(room, 1.6 * max(d["od"], s["od"]))
    if body / 2 > room or body / 2 < least - 10:
        raise ValueError(f"a casing of {body:g} mm doesn't fit: between {2 * least - 20:.0f} and {2 * room:.0f} mm do")
    half = 0.5 * d["od"] + 25  # half the casing's length along the shaft
    if suction_face - half < neck["suction"] + 10:
        raise ValueError(f"the suction's face is {suction_face:g} mm from the discharge's middle line: it needs more than {half + neck['suction'] + 10:.0f}")
    bearing, guard = 0.8 * body, max(120.0, 0.35 * across)  # between casing and motor: the bearing bracket, and the coupling in its guard
    slim = min(0.45 * body, 0.7 * across)
    begin = half + bearing + guard
    end = begin + deep
    if end + half > long:
        raise ValueError(f"the base, {long:g} mm long, is too short for casing, coupling and motor: {end + half:.0f} mm")
    if wide < 0.8 * across:
        raise ValueError(f"the base, {wide:g} mm wide, is too narrow for a motor of {across:g} mm")
    start = -half - (long - end - half) / 2
    on = lambda x: (x, 0.0, shaft)  # noqa: E731
    solids = [box("base", (start, -wide / 2, 0), (start + long, wide / 2, high)),
              rod("casing", on(-half), on(half), body), box("casing foot", (-half * 0.8, -0.3 * body, high), (half * 0.8, 0.3 * body, shaft)),
              rod("bearing bracket", on(half), on(half + bearing), 0.55 * body, 0.9 * slim), rod("coupling guard", on(half + bearing), on(begin), slim),
              rod("motor", on(begin), on(end), across), box("motor foot", (begin + 0.15 * deep, -0.4 * across, high), (begin + 0.85 * deep, 0.4 * across, shaft)),
              box("terminal box", (begin + 0.3 * deep, -0.2 * across, shaft), (begin + 0.6 * deep, 0.2 * across, shaft + 0.62 * across))]
    return {"solids": solids, "nozzles": [nozzle(solids, "Suction", suction, (-suction_face, 0, shaft), "-x", flange), nozzle(solids, "Discharge", discharge, (0, 0, shaft + discharge_face), "+z", flange)]}


def exchanger(shell, length, centre, channel, shell_in, shell_out, tube_in, tube_out, face, flange="PN16"):
    """A shell and tube heat exchanger lying along x: 0 is its tubesheet, the shell goes to +x and the channel to -x. shell: its diameter; length: of the shell;
    centre: the height of its middle line; channel: its length; face: from the middle line to every nozzle's face. The shell is fed from above at its far end and
    emptied below near the tubesheet; the tubes are fed from below and emptied above."""
    plate, over = 40.0, 60.0  # half a pair of girth flanges, and how far they stand out
    wide = {k: piping.FLANGES[flange][piping.pipe_size(v)["dn"]][0] for k, v in (("shell in", shell_in), ("shell out", shell_out), ("tube in", tube_in), ("tube out", tube_out))}
    if centre - face < 50 or centre - shell / 2 - over < 50:
        raise ValueError(f"its middle line at {centre:g} mm is too near the floor: {max(face, shell / 2 + over) + 50:.0f} mm or more is needed")
    need = max(wide["tube in"], wide["tube out"]) + 2 * (plate + 20)
    if channel < need:
        raise ValueError(f"a channel of {channel:g} mm is too short for its nozzles: {need:.0f} mm or more is needed")
    first, last = wide["shell out"] / 2 + plate + 40, wide["shell in"] / 2 + 40
    foot = min(150.0, length / 10)
    need = 4 * (max(first + wide["shell out"] / 2, last + wide["shell in"] / 2) + 20 + foot / 2)
    if length < need:
        raise ValueError(f"a shell {length:g} mm long is too short for its nozzles and saddles: {need:.0f} mm or more is needed")
    on = lambda x: (x, 0.0, centre)  # noqa: E731
    solids = [rod("shell", on(0), on(length), shell), rod("rear head", on(length), on(length + 0.15 * shell), shell, 0.6 * shell),
              rod("channel", on(-channel), on(0), shell), rod("tubesheet", on(-plate), on(plate), shell + 2 * over), rod("cover", on(-channel - plate), on(-channel), shell + 2 * over)]
    for k in (0.25, 0.75):
        solids.append(box(f"saddle at {k * length:.0f}", (k * length - foot / 2, -0.42 * shell, 0), (k * length + foot / 2, 0.42 * shell, centre - 0.25 * shell)))
    at = lambda name, size, x, up: nozzle(solids, name, size, (x, 0, centre + (face if up else -face)), "+z" if up else "-z", flange)  # noqa: E731
    return {"solids": solids, "nozzles": [at("Shell in", shell_in, length - last, True), at("Shell out", shell_out, first, False),
                                          at("Tube in", tube_in, -channel / 2, False), at("Tube out", tube_out, -channel / 2, True)]}


RELIEF = {  # flanged relief valves of API 526, class 150 or 300 in and 150 out, from a maker's table: inlet, outlet, centre to inlet face, centre to outlet face, about how high
    "D": ("DN25", "DN50", 105, 114, 426), "E": ("DN25", "DN50", 105, 114, 426), "F": ("DN40", "DN50", 124, 121, 515), "G": ("DN40", "DN80", 124, 121, 515),
    "H": ("DN40", "DN80", 130, 124, 521), "J": ("DN50", "DN80", 137, 124, 527), "K": ("DN80", "DN100", 156, 162, 661), "L": ("DN80", "DN100", 156, 165, 769),
    "M": ("DN100", "DN150", 178, 184, 756), "N": ("DN100", "DN150", 197, 210, 959), "P": ("DN100", "DN150", 181, 229, 940)}


def relief(orifice=None, inlet=None, outlet=None, centre=None, outlet_face=None, height=None, inlet_flange="CLASS150", outlet_flange="CLASS150"):
    """An angle relief valve, standing on its inlet: 0, 0, 0 is the middle of the inlet's face, the outlet faces +x. By its orifice's letter, or by its own sizes:
    centre: from the inlet's face to the outlet's middle line; outlet_face: from the valve's middle line to the outlet's face; height: over all."""
    own = {"inlet": inlet, "outlet": outlet, "centre_mm": centre, "outlet_mm": outlet_face, "height_mm": height}
    if orifice is not None:
        if orifice not in RELIEF:
            raise ValueError(f"there is no orifice {orifice} in this tool's table: {', '.join(RELIEF)}, or give the valve's own sizes")
        if any(v is not None for v in own.values()):
            raise ValueError("a relief valve is given by its orifice or by its own sizes, not both")
        if inlet_flange not in ("CLASS150", "CLASS300") or outlet_flange != "CLASS150":
            raise ValueError("the sizes by orifice are for a CLASS150 or CLASS300 inlet and a CLASS150 outlet: give the valve's own sizes for other flanges")
        inlet, outlet, centre, outlet_face, height = RELIEF[orifice]
    elif any(v is None for v in own.values()):
        raise ValueError("a relief valve needs its orifice, or all of its own sizes: " + ", ".join(k for k, v in own.items() if v is None) + " missing")
    i, o = piping.pipe_size(inlet), piping.pipe_size(outlet)
    (across_i, _, _, _, _, neck_i, _), (across_o, thick_o, _, _, _, neck_o, _) = piping.FLANGES[inlet_flange][i["dn"]], piping.FLANGES[outlet_flange][o["dn"]]
    half, r = o["od"] / 2 + 2, max(o["od"], i["od"]) / 2 + 2  # of the body: how high and how wide around the outlet
    if centre - half < neck_i + 1:
        raise ValueError(f"centre_mm {centre:g} leaves no room for the inlet's flange under the body: {neck_i + 1 + half:.0f} mm or more is needed")
    if outlet_face - r < neck_o + 1:
        raise ValueError(f"outlet_mm {outlet_face:g} leaves no room for the outlet's flange beside the body: {neck_o + 1 + r:.0f} mm or more is needed")
    if centre - across_o / 2 < piping.FLANGES[inlet_flange][i["dn"]][1] and outlet_face - thick_o < across_i / 2:
        raise ValueError(f"with centre_mm {centre:g} and outlet_mm {outlet_face:g} its two flanges run into each other")
    top = centre + half
    if height < top + 100:
        raise ValueError(f"a relief valve {height:g} mm high has no room for its spring: {top + 100:.0f} mm or more is needed")
    on = lambda z: (0.0, 0.0, z)  # noqa: E731
    seat, cap = top + min(30.0, 0.1 * (height - top)), height - 0.22 * (height - top)
    solids = [rod("body", on(centre - half), on(top), 2 * r), rod("bonnet flange", on(top), on(seat), 2.3 * r), rod("bonnet", on(seat), on(cap), 1.5 * r), rod("cap", on(cap), on(height), 0.8 * r)]
    return {"solids": solids, "nozzles": [nozzle(solids, "Inlet", inlet, on(0), "-z", inlet_flange, room=1), nozzle(solids, "Outlet", outlet, (outlet_face, 0, centre), "+x", outlet_flange, room=1)]}


def layout(value, f):
    """The solids and nozzles of a job's step. value: turns a job's number into a float."""
    many, flange = lambda v: tuple(value(x) for x in v), f.get("flange", "PN16")  # noqa: E731
    if "pump" in f:
        p = f["pump"]
        return pump(p["suction"], p["discharge"], *(value(p[k]) for k in ("shaft_mm", "suction_face_mm", "discharge_face_mm")), many(p["base_mm"]), many(p["motor_mm"]),
                    value(p["casing_mm"]) if "casing_mm" in p else None, flange)
    if "relief" in f:
        v = f["relief"]
        if "flange" in f:
            raise ValueError("a relief valve has two flanges: say inlet_flange and outlet_flange in relief instead of flange")
        sizes = {"centre_mm": "centre", "outlet_mm": "outlet_face", "height_mm": "height"}
        if "set_barg" in v and value(v["set_barg"]) <= 0:
            raise ValueError("set_barg has to be more than 0")
        return relief(**{k: v[k] for k in ("orifice", "inlet", "outlet", "inlet_flange", "outlet_flange") if k in v}, **{b: value(v[a]) for a, b in sizes.items() if a in v})
    if "exchanger" in f:
        x = f["exchanger"]
        return exchanger(*(value(x[k]) for k in ("shell_mm", "length_mm", "centre_mm", "channel_mm")), *(x[k] for k in ("shell_in", "shell_out", "tube_in", "tube_out")), value(x["face_mm"]), flange)
    return shapes([{**{k[:-3]: many(s[k]) for k in ("box_mm", "cylinder_mm", "cone_mm", "at_mm") if k in s}, "along": s.get("along", "z")} for s in f["shapes"]],
                  [{"name": n["name"], "size": n["size"], "face": many(n["at_mm"]), "facing": n["facing"], "flange": n.get("flange", flange), "wall": value(n["wall_mm"]) if "wall_mm" in n else None}
                   for n in f.get("nozzles", [])], flange)
