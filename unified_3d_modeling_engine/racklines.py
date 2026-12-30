"""Many lines at once: every rack_lines step of a job becomes one ordinary pipe step for each of its lines, side by side on the beams of a pipe_rack. The step
itself stays in the job, before its pipes, so the verifier can measure them against what was asked."""
import math

WAYS = {0: ("-x", "+x"), 90: ("-y", "+y"), 180: ("+x", "-x"), 270: ("+y", "-y")}  # the way the ends point, by the way the rack runs
PASSED = ("as", "material", "wall_mm", "valves", "hole_margin_mm", "data", "flow")


def lay(f, rack, made, number, modules):
    """The pipe steps of one rack_lines step. rack: the pipe_rack step, made: its racks.layout(); number(value): a job number worked out, or None;
    modules(name): the builder's own geometry. Raises ValueError with what is wrong."""
    def n(of, field, default):
        v = number(of.get(field, default))
        if v is None:
            raise ValueError(f"{field} has to be a number that is known before the run")
        return v

    piping, racks = modules("piping"), modules("racks")
    level, levels = f["level"], made["levels"]
    if level > len(levels):
        raise ValueError(f"there is no level {level}: the rack has {len(levels)} levels")
    turn = n(rack, "direction_deg", 0) % 360
    if turn not in WAYS:
        raise ValueError(f"lines can only lie on a rack that runs along X or Y, not at {turn:g} degrees")
    names = [line["name"] for line in f["lines"]]
    twice = next((x for x in names if names.count(x) > 1), None)
    if twice:
        raise ValueError(f"lines: {twice} twice; give each line its own name")
    sizes = [piping.pipe_size(line["size"], n(line, "wall_mm", 0) or None) for line in f["lines"]]
    rings = piping.FLANGES[f.get("flange", "PN16")]
    face = made["column"]["depth"] / 2
    across = racks.lanes([(s["od"], rings[s["dn"]][0]) for s in sizes], made["width"] - 2 * face, *(n(f, k, None) if k in f else None for k in ("first_mm", "spacing_mm")))

    between = int(n(rack, "beams_between", 1)) + 1
    frames, beyond = made["frames"], n(f, "beyond_mm", 500)
    beams = [a + (b - a) * j / between for a, b in zip(frames, frames[1:]) for j in range(between)] + frames[-1:]
    apart = max(b - a for a, b in zip(beams, beams[1:]))
    x, y = (n({"at": v}, "at", None) for v in rack["at_mm"])
    c, s = round(math.cos(math.radians(turn))), round(math.sin(math.radians(turn)))
    out = []
    for line, size, side in zip(f["lines"], sizes, across):
        most = n(f, "most_span_mm", 0) or modules("pipespans").SPANS[size["dn"]]
        if apart > most:
            raise ValueError(f"{line['name']}: the beams are {apart:g} mm apart and a DN{size['dn']} pipe usually takes at most {most:g}: give the rack more beams_between "
                             "(or most_span_mm here, when it has been calculated)")
        ends = n(line, "from_mm", frames[0] - beyond), n(line, "to_mm", frames[-1] + beyond)
        if ends[1] - ends[0] < 100:
            raise ValueError(f"{line['name']}: from_mm has to be at least 100 mm before to_mm, not {ends[0]:g} and {ends[1]:g}")
        held = [b for b in beams if ends[0] <= b <= ends[1]]
        if not held:
            raise ValueError(f"{line['name']}: no beam holds it between {ends[0]:g} and {ends[1]:g} mm")
        loose = max(held[0] - ends[0], ends[1] - held[-1])
        if loose > most / 2:
            raise ValueError(f"{line['name']}: an end sticks out {loose:g} mm past its last beam; a DN{size['dn']} pipe takes at most {most / 2:g}")
        up = round(n(rack, "base_mm", 0) + levels[level - 1] + size["od"] / 2, 3)
        at = [[_tidy(x + c * along - s * (face + side)), _tidy(y + s * along + c * (face + side)), up] for along in ends]
        pipe = {"op": "pipe", "name": line["name"], "container": rack["container"], "size": line["size"], **{k: line[k] for k in PASSED if k in line}}
        out.append({**pipe, "from": {"at_mm": at[0], "facing": WAYS[turn][0]}, "to": {"at_mm": at[1], "facing": WAYS[turn][1]}})
    return out


def _tidy(v):
    v = round(v, 3)
    return int(v) if v == int(v) else v
