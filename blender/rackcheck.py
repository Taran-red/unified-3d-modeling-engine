"""The verifier's own measuring of a pipe rack: from the job's sizes alone it works out where every column, beam, stringer, base plate and brace has to be, and
looks for each in the measured parts. Plain numpy; shares no code with racks.py, which lays them out.

Everything is in the rack's own axes: x along it from the middle of its first frame, y across it from the middle of its first line of columns, z up from its
foot, all in mm."""
import numpy as np

import framecheck as fc
import pipecheck as pc
from hallcheck import STEEL, _braces, _plate, _volume, _web

NEAR = 400.0  # mm: a part further than this from where one should be is another one
CLEAR = 25.0  # mm between a line's flange and the next line's pipe
REST = 1.5  # mm that a pipe may seem to lie above or in its beam: round pipes are measured on a mesh


def measure(parts, asked):
    """parts: [{"name", "class", "kind", "verts", "faces"}]; asked: width, bays, levels, column, beam, stringer, brace (profiles as framecheck takes them) and,
    where the job gives them, between, plate, braced. {"under_mm", "steel_t", "parts", "problems"}."""
    left, problems = list(parts), []
    frames, width, levels = np.cumsum([0.0, *asked["bays"]]), asked["width"], asked["levels"]
    plate, between = asked.get("plate", 25.0), int(asked.get("between", 1))
    wide, deep = fc.expected(asked["column"])[:2]
    lows, columns = [], {}

    def take(what, kind, near, judge):
        among = [p for p in left if p["class"] == kind]
        far = [np.linalg.norm((p["verts"].min(0) + p["verts"].max(0)) / 2 - near) for p in among]
        if not among or min(far) > NEAR:
            problems.append(f"there is no {what}")
            return None
        found = among[int(np.argmin(far))]
        left[:] = [p for p in left if p is not found]
        problems.extend(f"{what} ({found['name']}) {said}" for said in judge(found))
        return found

    def bar(what, profile, start, end):
        """A level I section by the middle of its top, from start to end."""
        start, end = np.array(start, float), np.array(end, float)
        long, high = np.linalg.norm(end - start), fc.expected(profile)[1]
        along = (end - start) / long
        side = np.array([-along[1], along[0], 0.0])
        axes = np.stack([side, np.cross(along, side), along], 1)
        return take(what, "IfcBeam", (start + end) / 2 - [0, 0, high / 2],
                    lambda p: fc.member((p["verts"] - start) @ axes + [0, high / 2, 0], p["faces"], profile, long)["problems"])

    for i, x in enumerate(frames, 1):
        for k, y in enumerate((0.0, width), 1):
            at = f"of frame {i}, line {k}"
            columns[i, k] = take(f"column {at}", "IfcColumn", [x, y, (levels[-1] + plate) / 2],
                                 lambda p, x=x, y=y: fc.member(p["verts"] - [x, y, plate], p["faces"], asked["column"], levels[-1] - plate)["problems"])
            if plate:
                take(f"base plate {at}", "IfcPlate", [x, y, plate / 2], lambda p, x=x, y=y: _plate(p, x, y, wide, deep, plate))
        for n, z in enumerate(levels, 1):
            b = bar(f"beam of frame {i}, level {n}", asked["beam"], [x, deep / 2, z], [x, width - deep / 2, z])
            lows += [b["verts"][:, 2].min()] if b and n == 1 else []
    tip = fc.expected(asked["stringer"])[0] / 2
    web = next((_web(c, frames[i - 1], 1) - frames[i - 1] for (i, _), c in columns.items() if c), 0.0)
    for i, (x, far) in enumerate(zip(frames, frames[1:]), 1):
        for n, z in enumerate(levels, 1):
            for k, y in enumerate((0.0, width), 1):
                s = bar(f"stringer in bay {i}, line {k}, level {n}", asked["stringer"], [x + web, y, z], [far - web, y, z])
                lows += [s["verts"][:, 2].min()] if s and n == 1 else []
            for j in range(1, between + 1):
                at = x + (far - x) * j / (between + 1)
                bar(f"beam {j} between the frames in bay {i}, level {n}", asked["beam"], [at, tip, z], [at, width - tip, z])
    high = fc.expected(asked["stringer"])[1]
    for i in asked.get("braced", [(len(asked["bays"]) + 1) // 2]):
        for n, (low, z) in enumerate(zip([plate, *levels], levels), 1):
            for k, y in enumerate((0.0, width), 1):
                place = lambda q, low=low, y=y: (q[:, 2] - low, q[:, 1] - y)  # noqa: E731
                _braces(problems, left, f"bay {i}, line {k}, below level {n}", asked["brace"], frames[i - 1] + web, frames[i] - web, place, z - high - low)
    problems += [f"{p['name']}: the rack has no place for this {p['class'][3:].lower()}" for p in left]
    return {"under_mm": round(float(min(lows)), 1) if lows else None, "steel_t": round(sum(_volume(p) for p in parts) / 1e9 * STEEL / 1000, 2), "parts": len(parts), "problems": problems}


def lines(columns, beams, pipes, asked):
    """Do the lines of one level lie as asked? columns, beams: corners of each; pipes: {name: corners of its straight pieces}, all in the rack's own axes.
    asked: level (its height), lines [{"name", "size", "from", "to"}] from the first row of columns across, and where the job gives them flange, first,
    spacing, most. {"lines": where each lies and how far it spans, "problems"}."""
    problems, rows, lie = [], [], []
    sides = sorted({round(float(c[:, 1].mean())) for c in columns})
    inner = [max(c[:, 1].max() for c in columns if abs(c[:, 1].mean() - sides[0]) < NEAR), min(c[:, 1].min() for c in columns if abs(c[:, 1].mean() - sides[-1]) < NEAR)]
    held = [b for b in beams if abs(b[:, 2].max() - asked["level"]) < 100 and np.ptp(b[:, 1]) > np.ptp(b[:, 0])]  # those that cross the rack
    for line in asked["lines"]:
        name, dn = line["name"], int("".join(c for c in line["size"] if c.isdigit()))
        if name not in pipes:
            problems.append(f"{name} isn't there")
            continue
        lo, hi = pipes[name].min(0), pipes[name].max(0)
        for what, got, want in (("starts", lo[0], line["from"]), ("ends", hi[0], line["to"])):
            if abs(got - want) > 2:
                problems.append(f"{name} {what} at {got:.0f} mm along the rack, not at {want:.0f}")
        middle, ring = (lo[1] + hi[1]) / 2, pc.FACES[asked.get("flange", "PN16")][dn][0]
        if middle - ring / 2 < inner[0] - 1 or middle + ring / 2 > inner[1] + 1:
            problems.append(f"{name}: a flange on it would run into a column")
        under = sorted((b for b in held if lo[0] < b[:, 0].mean() < hi[0] and b[:, 1].min() < middle < b[:, 1].max()), key=lambda b: b[:, 0].mean())
        for b in under:
            gap = lo[2] - b[:, 2].max()
            if abs(gap) > REST:
                problems.append(f"{name} lies {abs(gap):.0f} mm {'above' if gap > 0 else 'into'} the beam at {b[:, 0].mean():.0f} mm")
                break
        at = [float(b[:, 0].mean()) for b in under]
        span, most = max((b - a for a, b in zip(at, at[1:])), default=0.0), asked.get("most") or pc.SPANS[dn]
        if not at:
            problems.append(f"{name} lies on no beam")
        elif span > most + 1:
            problems.append(f"{name} spans {span:.0f} mm between two beams; a {line['size']} pipe takes {most:g}")
        elif max(at[0] - lo[0], hi[0] - at[-1]) > most / 2 + 1:
            problems.append(f"{name} sticks out {max(at[0] - lo[0], hi[0] - at[-1]):.0f} mm past its last beam")
        lie.append((name, middle, hi[1] - lo[1], ring))
        rows.append({"line": name, "across_mm": round(float(middle - inner[0]), 1), "beams": len(at), "span_mm": round(span, 1)})
    if [x[0] for x in sorted(lie, key=lambda x: x[1])] != [x[0] for x in lie]:
        problems.append("the lines lie in another order than asked: " + ", ".join(x[0] for x in sorted(lie, key=lambda x: x[1])))
    else:
        for (a, y, od, ring), (b, y2, od2, ring2) in zip(lie, lie[1:]):
            least = max(ring / 2 + od2 / 2, od / 2 + ring2 / 2) + CLEAR
            if y2 - y < least - 1:
                problems.append(f"{a} and {b} are {y2 - y:.0f} mm apart; their flanges need {least:.0f}")
            if "spacing" in asked and abs(y2 - y - asked["spacing"]) > 1:
                problems.append(f"{a} and {b} are {y2 - y:.0f} mm apart, not the spacing of {asked['spacing']:g}")
        if lie and "first" in asked and abs(lie[0][1] - inner[0] - asked["first"]) > 1:
            problems.append(f"the first line, {lie[0][0]}, is {lie[0][1] - inner[0]:.0f} mm from the column, not {asked['first']:g}")
    return {"lines": rows, "problems": problems}
