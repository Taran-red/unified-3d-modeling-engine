"""The verifier's own measuring of a steel hall: from the job's sizes alone it works out where every column, rafter, haunch, base plate, eaves beam
and brace has to be, and looks for each in the measured parts. Plain numpy; shares no code with halls.py, which builds them.

Everything is in the hall's own axes: x along it from the middle of its first frame, y across it from the middle of its first line of columns, z up from
the floor, all in mm."""
import numpy as np

import framecheck as fc

TOL = 1.0  # mm
STEEL = 7850.0  # kg per m3


def measure(parts, asked):
    """parts: [{"name", "class", "kind", "verts", "faces"}]; asked: span, spans, bays, eaves, pitch, column, rafter, eaves_beam, brace (profiles as
    framecheck takes them) and, where the job gives them, haunch_length, haunch_depth, apex_haunch, plate, braced.
    {"clear_width_mm", "clear_height_mm", "ridge_mm", "steel_t", "parts", "problems"}."""
    left, problems = list(parts), []
    of = lambda *kinds: [p for p in left if p["class"] in kinds or p["kind"] in kinds]  # noqa: E731
    span, eaves, tan = asked["span"], asked["eaves"], np.tan(np.radians(asked["pitch"]))
    wide, deep = (fc.expected(asked["column"])[i] for i in (0, 1))
    raft_wide, raft_deep = (fc.expected(asked["rafter"])[i] for i in (0, 1))
    beam_deep = fc.expected(asked["eaves_beam"])[1]
    plate, cos = asked.get("plate", 25.0), np.cos(np.radians(asked["pitch"]))
    frames = np.cumsum([0.0, *asked["bays"]])
    rows = [span * i for i in range(asked["spans"] + 1)]
    roof = lambda y, k: eaves + tan * (min(y - rows[k], rows[k + 1] - y) + deep / 2)  # the top of the steel over span k  # noqa: E731

    def take(what, among, near, judge):
        """Find the part that stands nearest to a place, judge it, and strike it off."""
        near = np.asarray(near, float)
        mids = [(p["verts"].min(0) + p["verts"].max(0)) / 2 for p in among]
        best = min(range(len(among)), key=lambda i: np.linalg.norm(mids[i] - near), default=None)
        if best is None or np.linalg.norm(mids[best] - near) > 400:
            problems.append(f"there is no {what}")
            return None
        found = among[best]
        left[:] = [p for p in left if p is not found]
        problems.extend(f"{what} ({found['name']}) {said}" for said in judge(found))
        return found

    def bar(profile, start, end, plumb=0.0):
        """Judge a level or sloping I section by its line, the middle of its top from start to end."""
        start, end = np.array(start, float), np.array(end, float)
        long = np.linalg.norm(end - start)
        along = (end - start) / long
        side = np.array([-along[1], along[0], 0.0]) / np.hypot(*along[:2])
        axes = np.stack([side, np.cross(along, side), along], 1)
        half = fc.expected(profile)[1] / 2
        return lambda p: fc.member((p["verts"] - start) @ axes + [0, half, 0], p["faces"], profile, long, plumb)["problems"]

    columns = {}
    for i, x in enumerate(frames, 1):
        for k, y in enumerate(rows, 1):
            at = f"of frame {i}, line {k}"
            c = take(f"column {at}", of("IfcColumn"), [x, y, (eaves + plate) / 2],
                     lambda p, x=x, y=y: fc.member(p["verts"] - [x, y, plate], p["faces"], asked["column"], eaves - plate)["problems"])
            columns[i, k] = c
            if plate:
                take(f"base plate {at}", of("IfcPlate"), [x, y, plate / 2], lambda p, x=x, y=y: _plate(p, x, y, wide, deep, plate))
    gaps = [columns[i, k + 1]["verts"][:, 1].min() - columns[i, k]["verts"][:, 1].max()
            for i in range(1, len(frames) + 1) for k in range(1, len(rows)) if columns[i, k] and columns[i, k + 1]]

    long = asked.get("haunch_length", span / 10)
    under = lambda y, k: roof(y, k) - raft_deep / cos  # the rafter's underside  # noqa: E731
    lows = []
    for i, x in enumerate(frames, 1):
        for k in range(len(rows) - 1):
            middle = (rows[k] + rows[k + 1]) / 2
            for side, face, way in (("left", rows[k] + deep / 2, 1), ("right", rows[k + 1] - deep / 2, -1)):
                at = f"of frame {i}, span {k + 1} {side}"
                start, end = [x, face, roof(face, k)], [x, middle, roof(middle, k)]
                r = take(f"rafter {at}", of("RAFTER"), [x, (face + middle) / 2, (start[2] + end[2]) / 2 - raft_deep / 2], bar(asked["rafter"], start, end, tan))
                lows += [r["verts"][:, 2].min()] if r and not long else []
                if long:
                    drop = asked.get("haunch_depth", max(span / 50 - raft_deep / cos / 2, raft_deep / 2))
                    h = take(f"eaves haunch {at}", of("HAUNCH"), [x, face + way * long / 2, under(face, k) + (long * tan - drop) / 2],
                             lambda p, face=face, way=way, k=k, x=x, drop=drop: _haunch(p, x, face, face + way * long, raft_wide, under(face, k) - drop, lambda y, k=k: under(y, k)))
                    lows += [h["verts"][:, 2].min()] if h else []
            flat = asked.get("apex_haunch", long / 2)
            if flat and ("apex_haunch" in asked or flat * tan > 2 * fc.expected(asked["rafter"])[3]):
                take(f"apex haunch of frame {i}, span {k + 1}", of("HAUNCH"), [x, middle, under(middle, k) - flat * tan / 2],
                     lambda p, k=k, x=x, middle=middle: _haunch(p, x, middle - flat, middle + flat, raft_wide, under(middle - flat, k), lambda y, k=k: under(y, k)))

    for n, (x, far) in enumerate(zip(frames, frames[1:]), 1):
        for k, y in enumerate(rows, 1):
            held = [_web(columns[i, k], end, way) for i, end, way in ((n, x, 1), (n + 1, far, -1))]
            if None not in held:
                take(f"eaves beam in bay {n}, line {k}", of("BEAM", "IfcBeam"), [(x + far) / 2, y, eaves - beam_deep / 2],
                     bar(asked["eaves_beam"], [held[0], y, eaves], [held[1], y, eaves]))

    webs = [(frames[i - 1], columns[i, 1]) for i in range(1, len(frames) + 1)]
    column_web = next((_web(c, x, 1) - x for x, c in webs if c), 0.0)
    raft = next((p for p in parts if p["kind"] == "RAFTER"), None)
    near = float(frames[np.argmin(abs(frames - raft["verts"][:, 0].mean()))]) if raft else 0.0
    rafter_web = _web(raft, near, 1) - near if raft else 0.0
    for n in asked.get("braced", sorted({1, len(asked["bays"])})):
        x, far = frames[n - 1], frames[n]
        for k in (0, len(rows) - 1):
            in_wall = lambda q, k=k: (q[:, 2] - plate, q[:, 1] - rows[k])  # how high, and how far from the middle of the wall  # noqa: E731
            _braces(problems, left, f"the wall along line {k + 1}, bay {n}", asked["brace"], x + column_web, far - column_web, in_wall, eaves - plate - beam_deep)
        for k in range(len(rows) - 1):
            for side, face, way in (("left", rows[k] + deep / 2, 1), ("right", rows[k + 1] - deep / 2, -1)):
                foot, up = np.array([face, roof(face, k)]), np.array([way * cos, np.sin(np.radians(asked["pitch"]))])
                out = np.array([-up[1], up[0]]) * way
                in_roof = lambda q, foot=foot, up=up, out=out: ((q[:, 1:] - foot) @ up, (q[:, 1:] - foot) @ out + raft_deep / 2)  # noqa: E731
                _braces(problems, left, f"the roof over span {k + 1} {side}, bay {n}", asked["brace"], x + rafter_web, far - rafter_web, in_roof,
                        (span / 2 - deep / 2) / cos)
    problems += [f"{p['name']}: the hall has no place for this {p['class'][3:].lower()}" for p in left]
    volume = sum(_volume(p) for p in parts)
    every = np.concatenate([p["verts"] for p in parts])
    return {"clear_width_mm": round(float(min(gaps)), 1) if gaps else None, "clear_height_mm": round(float(min(lows)), 1) if lows else None,
            "ridge_mm": round(float(every[:, 2].max()), 1), "steel_t": round(volume / 1e9 * STEEL / 1000, 2), "parts": len(parts), "problems": problems}


def _volume(p):
    a, b, c = (p["verts"][p["faces"][:, i]] for i in range(3))
    return abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum())) / 6


def _web(p, middle, way):
    """Where the side of an I section's web is, near the middle of it, along x."""
    if p is None:
        return None
    away = (p["verts"][:, 0] - middle) * way
    return middle + way * float(away[away > 0.5].min())


def _plate(p, x, y, wide, deep, thick):
    lo, hi = p["verts"].min(0), p["verts"].max(0)
    if abs(lo[2]) > TOL or abs(hi[2] - thick) > TOL:
        yield f"lies from {lo[2]:.0f} to {hi[2]:.0f} mm, not from 0 to {thick:g}"
    if min(x - wide / 2 - lo[0], hi[0] - x - wide / 2, y - deep / 2 - lo[1], hi[1] - y - deep / 2) < 5:
        yield "doesn't stand out from its column on every side"


def _haunch(p, x, y0, y1, wide, low, under):
    """A haunch fills what is between y0 and y1 under a rafter, down to `low`."""
    v = p["verts"]
    lo, hi = v.min(0), v.max(0)
    ends = sorted((y0, y1))
    if abs(lo[1] - ends[0]) > TOL or abs(hi[1] - ends[1]) > TOL:
        yield f"runs from {lo[1]:.0f} to {hi[1]:.0f} mm across the hall, not from {ends[0]:.0f} to {ends[1]:.0f}"
    if abs(lo[0] + hi[0] - 2 * x) > 2 * TOL or abs(hi[0] - lo[0] - wide) > TOL:
        yield f"isn't {wide:g} mm wide in the middle of its frame"
    if abs(lo[2] - low) > TOL:
        yield f"reaches down to {lo[2]:.0f} mm, not {low:.0f}"
    room = np.array([under(y) for y in v[:, 1]]) - v[:, 2]
    if room.min() < -TOL:
        yield f"stands {-room.min():.0f} mm into the rafter"
    joint = v[np.abs(room) < TOL][:, 1]
    if not len(joint) or np.ptp(joint) < 0.4 * (ends[1] - ends[0]):
        yield "doesn't meet the rafter along its length"


def _braces(problems, left, where, profile, x0, x1, place, high):
    """One bay's braces in one wall or slope: each from web to web, on the middle of the wall, and together from its foot to its top."""
    width, _, area, _, _ = fc.expected(profile)
    reach = []
    for p in [p for p in left if p["kind"] == "BRACE"]:
        up, off = place(p["verts"])
        inside = p["verts"][:, 0].min() > x0 - 300 and p["verts"][:, 0].max() < x1 + 300
        if not inside or abs(off.min() + off.max()) / 2 > 200 or up.min() < -200 or up.max() > high + 200:
            continue
        left[:] = [q for q in left if q is not p]
        reach.append((up.min(), up.max(), p["name"]))
        lo, hi = p["verts"][:, 0].min(), p["verts"][:, 0].max()
        mid = p["verts"].mean(0)
        along = np.linalg.svd(p["verts"] - mid, full_matrices=False)[2][0]
        t = (p["verts"] - mid) @ along
        thick = 2 * np.linalg.norm(p["verts"] - mid - np.outer(t, along), axis=1).max()
        if abs(lo - x0) > 2 or abs(hi - x1) > 2:
            problems.append(f"the brace in {where} ({p['name']}) ends {max(abs(lo - x0), abs(hi - x1)):.0f} mm from a web")
        if abs(off.min() + off.max()) / 2 > TOL:
            problems.append(f"the brace in {where} ({p['name']}) is {abs(off.min() + off.max()) / 2:.0f} mm out of its plane")
        if abs(thick - width) > TOL + 0.005 * width or abs(_volume(p) / np.ptp(t) / area - 1) > 0.03:
            problems.append(f"the brace in {where} ({p['name']}) has another section than {profile}")
    reach.sort()
    if not reach:
        problems.append(f"there is no brace in {where}")
    else:
        problems += [f"the braces in {where} overlap: {a[2]} and {b[2]}" for a, b in zip(reach, reach[1:]) if b[0] < a[1]]
        if reach[0][0] > 500 or reach[-1][1] < high - 700 or any(b[0] - a[1] > 200 for a, b in zip(reach, reach[1:])):
            problems.append(f"the braces in {where} don't reach from its foot to its top")
