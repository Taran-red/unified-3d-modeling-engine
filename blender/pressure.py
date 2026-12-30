"""The pressure a liquid loses in a line of pipe: friction (Darcy-Weisbach, with Colebrook's friction factor), fittings, valves and height.

Fittings and valves without a Kv of their own count as so many velocity heads on top of the pipe's own length, for turbulent flow
(https://neutrium.net/articles/fluid-flow/pressure-loss-from-fittings-excess-head-k-method/; ball valve:
https://www.engineeringtoolbox.com/minor-loss-coefficients-pipes-d_626.html). A reducer counts as a sudden change of size, which is on the
safe side. Not counted: what is lost going in and out of equipment. For liquids: a gas that loses much of its pressure needs more than this.
Pure. The verifier works it out again from the solids with pressurecheck.py, which shares no code with this."""
import math

G = 9.80665
ROUGH = 0.045  # mm, new steel pipe
HEADS = {"gate": 0.17, "globe": 6.0, "ball": 0.05, "check": 2.0}
BENDS = {45: 0.2, 90: 0.45}  # long radius
THROUGH, BRANCH = 0.4, 1.0  # a tee, straight on and round its corner
HEAD = ["Line", "Flow_m3_h", "Flow_out_m3_h", "Density_kg_m3", "Viscosity_mPa_s", "Roughness_mm", "Pipe_m", "Velocity_m_s", "Reynolds", "Friction_bar", "Fittings_bar", "Valves_bar", "Height_bar", "Total_bar", "Note"]


def friction(re, rough):
    """Darcy's friction factor. rough: roughness / bore."""
    if re < 2300:
        return 64 / re
    x = 7.0  # 1 / sqrt(f)
    for _ in range(60):
        inside = rough / 3.7 + 2.51 * x / re
        step = (x + 2 * math.log10(inside)) / (1 + 2 * 2.51 / (re * inside * math.log(10)))
        x -= step
        if abs(step) < 1e-13 * x:
            break
    return 1 / (x * x)


def bend(angle):
    """Velocity heads lost in a long radius bend: the published ones, and in between by its angle."""
    return BENDS[45] * angle / 45 if angle <= 45 else BENDS[45] + (BENDS[90] - BENDS[45]) * (angle - 45) / 45


def change(bore, next_bore):
    """Velocity heads, of the smaller bore, lost where the size changes at once."""
    small, big = sorted((bore, next_bore))
    ratio = (small / big) ** 2
    return (1 - ratio) ** 2 if next_bore > bore else 0.5 * (1 - ratio)


def line(steps, flow, rise):
    """Lost along a line. steps, from its start: {"bore" (mm), and any of "long" (mm), "heads", "kv" (m3/h at 1 bar), "add" (m3/h that join there, or leave)}.
    rise: mm from its start to its end. Returns the numbers of its row."""
    q, density, thick = flow["m3_h"], flow["density_kg_m3"], flow["viscosity_mpa_s"] / 1000
    rough = flow.get("roughness_mm", ROUGH)
    got = {"pipe": 0.0, "friction": 0.0, "fittings": 0.0, "valves": 0.0, "speed": 0.0, "re": 0.0}
    for s in steps:
        after = q + s.get("add", 0.0)
        bore = s["bore"] / 1000
        speed = lambda flow, bore=bore: flow / 3600 / (math.pi / 4 * bore * bore)  # noqa: E731
        long = s.get("long", 0.0) / 1000
        for part in (q, after) if "add" in s else (q,):  # a tee: half its length before its middle, half after
            v = speed(part)
            re = density * v * bore / thick
            if v > 0:
                got["friction"] += friction(re, rough / s["bore"]) * long / (2 if "add" in s else 1) / bore * density * v * v / 2
            if v > got["speed"]:
                got["speed"], got["re"] = v, re
        got["pipe"] += long
        heads = s.get("heads", 0.0) * density * speed(max(q, after)) ** 2 / 2
        got["valves" if s.get("valve") else "fittings"] += heads
        if s.get("kv"):
            got["valves"] += density / 1000 * (q / s["kv"]) ** 2 * 1e5
        q = after
    got["height"] = density * G * rise / 1000
    got["out"] = q
    return got


def row(name, flow, got, note):
    bar = lambda pa: f"{pa / 1e5 + 0.0:.5f}"  # noqa: E731
    total = got["friction"] + got["fittings"] + got["valves"] + got["height"]
    return dict(zip(HEAD, [name, f"{flow['m3_h']:g}", f"{got['out']:g}", f"{flow['density_kg_m3']:g}", f"{flow['viscosity_mpa_s']:g}", f"{flow.get('roughness_mm', ROUGH):g}",
                           f"{got['pipe']:.3f}", f"{got['speed']:.3f}", f"{got['re']:.0f}", *(bar(got[k]) for k in ("friction", "fittings", "valves", "height")), bar(total), note]))
