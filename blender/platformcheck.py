"""The verifier's own measuring of a platform: from the job's sizes alone it looks at the deck, along every side for the railing and its openings, and at every
ladder for its rungs, width, reach and cage. Plain numpy; shares no code with platforms.py, which lays them out. Steel is measured with framecheck.py.

Everything is in the platform's own axes: x along it, y across it to the left, z up from its foot, all in mm. Limits: rungs 250 to 360 mm apart, 410 mm clear,
180 to 300 mm from the landing, stiles 1070 mm above it (OSHA 1910.23); nothing open over 480 mm in a railing, a toe plate of 90 mm (OSHA 1910.29)."""
import numpy as np

LADDER = 700.0  # mm of a side that a ladder's opening takes
STRIP = 60.0  # mm from the deck's edge in which its railing stands
SIDES = {"right": (0, 1, False), "left": (0, 1, True), "start": (1, 0, False), "end": (1, 0, True)}  # the axis along it, the one across, at the far edge?


def _solid(tri, points):
    """Which 2D points lie inside any of the triangles (t, 3, 2)?"""
    if not len(tri):
        return np.zeros(len(points), bool)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    keep = np.abs(area) > 1e-6
    a, b, c, way = a[keep], b[keep], c[keep], np.sign(area[keep])
    out = np.zeros(len(points), bool)
    for some in np.array_split(np.arange(len(points)), max(1, len(points) // 2000)):
        p, inside = points[some, None], True
        for m, n in ((a, b), (b, c), (c, a)):
            inside = inside & (((n[:, 0] - m[:, 0]) * (p[..., 1] - m[:, 1]) - (n[:, 1] - m[:, 1]) * (p[..., 0] - m[:, 0])) * way >= 0)
        out[some] = inside.any(1)
    return out


def _runs(flags, at):
    """Stretches of True in flags as [(from, to)] of `at`."""
    edge = np.flatnonzero(np.diff(np.concatenate([[False], flags, [False]]).astype(int)))
    return [(at[a], at[b - 1]) for a, b in zip(edge[::2], edge[1::2])]


def _from_side(mesh, side, length, width):
    """The mesh's triangles as (along the side, out from the deck's edge, z)."""
    along, across, far = SIDES[side]
    v = np.asarray(mesh[0], float)
    out = v[:, across] - (width if across == 1 else length) if far else -v[:, across]
    return np.stack([v[:, along], out, v[:, 2]], 1)[np.asarray(mesh[1], int)]


def _deck(mesh, asked):
    v, said = np.asarray(mesh[0], float), []
    low, high = v.min(0), v.max(0)
    if abs(high[2] - asked["top"]) > 1:
        said.append(f"the deck's top is at {high[2]:.0f} mm, expected {asked['top']:.0f}")
    if abs(high[2] - low[2] - asked["deck"]) > 1:
        said.append(f"the deck is {high[2] - low[2]:.0f} mm thick, expected {asked['deck']:.0f}")
    if np.abs(low[:2]).max() > 1 or np.abs(high[:2] - [asked["length"], asked["width"]]).max() > 1:
        said.append(f"the deck runs from ({low[0]:.0f}, {low[1]:.0f}) to ({high[0]:.0f}, {high[1]:.0f}), expected (0, 0) to ({asked['length']:.0f}, {asked['width']:.0f})")
    return said


def _railing(tri, side, size, gaps, top, height):
    """One side: [problems], the rail's height."""
    tri = tri[((tri[..., 1] <= 5) & (tri[..., 1] >= -STRIP)).all(1)]
    flat, said = tri[..., [0, 2]], []
    at = np.unique(np.concatenate([np.arange(33.0, size - 30, 97.0), *([a - 12, a + 12, b - 12, b + 12] for a, b in gaps)]))
    at = at[(at > 5) & (at < size - 5)]
    free = np.array([any(a < x < b for a, b in gaps) for x in at], bool)
    z = np.unique(np.concatenate([np.arange(4.0, height + 1000, 8.0), np.arange(height - 20.5, height + 21, 1.0)]))
    seen = _solid(flat, np.stack(np.meshgrid(at, z + top, indexing="ij"), -1).reshape(-1, 2)).reshape(len(at), len(z))
    seen[free & ((at < STRIP) | (at > size - STRIP))] = False  # the next side's railing ends there
    if seen[free].any():
        said.append(f"something of the railing is in the way of the opening on the {side} side, {at[free][seen[free].any(1)][0]:.0f} mm along it")
    at, seen = at[~free], seen[~free]
    if not len(at):
        return said, None
    bare = ~seen.any(1)
    if bare.any():
        return [*said, f"there is no railing on the {side} side {at[bare][0]:.0f} mm along it"], None
    high = np.array([z[s][-1] for s in seen])
    worst = high[np.argmax(np.abs(high - height))]
    if abs(worst - height) > 2:
        said.append(f"the rail on the {side} side is {worst:.0f} mm above the deck, expected {height:.0f}")
    if not seen[:, z < 90].all():
        said.append(f"the toe plate on the {side} side is not 90 mm high everywhere")
    below = z < height - 5
    widest = max((b - a for s in seen for a, b in _runs(~s[below], z[below])), default=0.0)
    if widest > 480:
        said.append(f"the railing on the {side} side leaves {widest:.0f} mm open, at most 480 allowed")
    return said, float(np.median(high))


def _ladder(tri, name, at, top, cage):
    """tri: (along the side, out from the deck, z)."""
    said, u = [], tri - [at, 0, 0]
    near = u[(u[..., 1] < 420).all(1)]  # the ladder itself; its cage's back lies further out
    levels = np.arange(3.0, top + 1500, 2.0)
    rungs = [(a + b) / 2 for a, b in _runs(_solid(near[..., [0, 2]], np.stack([np.full(len(levels), 0.3), levels], 1)), levels)]
    low = float(tri[..., 2].min())
    if abs(low) > 5:
        said.append(f"{name} ends {abs(low):.0f} mm {'above' if low > 0 else 'below'} the ground")
    if len(rungs) < 2:
        return [*said, f"{name} has no rungs {at:.0f} mm along its side"], None
    steps = np.diff([0.0, *rungs])
    if steps.max() - steps.min() > 6 or steps.min() < 247 or steps.max() > 363:
        said.append(f"{name}: its rungs are {steps.min():.0f} to {steps.max():.0f} mm apart, they have to be even and 250 to 360")
    if abs(rungs[-1] - top) > 5:
        said.append(f"{name}: its top rung is at {rungs[-1]:.0f} mm, the deck at {top:.0f}")
    across = np.arange(-700.5, 701, 1.0)

    def clear(z):
        free = [r for r in _runs(~_solid(near[..., [0, 2]], np.stack([across, np.full(len(across), z)], 1)), across) if r[0] <= 0 <= r[1]]
        return (free[0][0] - 0.5, free[0][1] + 0.5) if free else (0.0, 0.0)

    a, b = clear((rungs[0] + rungs[1]) / 2)
    wide = float(b - a)
    if wide < 409:
        said.append(f"{name} is {wide:.0f} mm wide between its stiles, 410 or more is needed")
    if abs(a + b) / 2 > 5:
        said.append(f"{name} stands {abs(a + b) / 2:.0f} mm beside its place")
    c, d = clear(top + 535)
    if not 608 <= d - c <= 762:
        said.append(f"{name}: its stiles are {d - c:.0f} mm apart above the deck, 610 to 760 is needed")
    reach = float(near[..., 2].max()) - top
    if reach < 1068:
        said.append(f"{name} ends {reach:.0f} mm above the deck, 1070 is needed")
    out = np.arange(-100.0, 420.0, 2.0)
    rung = _runs(_solid(near[..., [0, 1]][(np.abs(near[..., 0]) < 240).all(1)], np.stack([np.full(len(out), 0.3), out], 1)), out)
    off = float(sum(rung[0]) / 2) if rung else 0.0
    if not 178 <= off <= 302:
        said.append(f"{name}: its rungs are {off:.0f} mm from the deck, 180 to 300 is needed")
    hoops = [(p + q) / 2 for p, q in _runs(_solid(u[(u[..., 1] > 420).any(1)][..., [0, 2]], np.stack([np.full(len(levels), 0.3), levels], 1)), levels)]
    if cage and not hoops:
        said.append(f"{name} has no cage")
    elif cage:
        if not 2100 <= hoops[0] <= 3000:
            said.append(f"{name}: its cage starts {hoops[0]:.0f} mm up, 2100 to 3000 is needed")
        if hoops[-1] < top + 1000:
            said.append(f"{name}: its cage ends {hoops[-1] - top:.0f} mm above the deck, 1000 is needed")
        if len(hoops) > 1 and np.diff(hoops).max() > 1505:
            said.append(f"{name}: its cage's hoops are {np.diff(hoops).max():.0f} mm apart, at most 1500")
        back = float(u[..., 1].max()) - off
        if not 680 <= back <= 780:
            said.append(f"{name}: its cage is {back:.0f} mm behind the rungs, 690 to 760 is needed")
    return said, {"rungs_mm": round(float(steps.mean()), 1), "clear_mm": round(wide), "above_mm": round(reach), "from_deck_mm": round(off), "hoops": len(hoops)}


def measure(parts, asked):
    """parts: {"deck": mesh, "railings" and "ladders": [{"name", "mesh"}]}, a mesh being (corners, faces). asked: length, width, top, deck, railing and, where the
    job gives them, ladders [{"side", "at", "cage"}] and openings [{"side", "at", "width"}]. {"railing_mm", "ladders", "problems"}."""
    length, width, top = asked["length"], asked["width"], asked["top"]
    problems, heights, ladders = _deck(parts["deck"], asked), [], []
    wanted, openings = asked.get("ladders", []), asked.get("openings", [])
    rails = [_from_side(r["mesh"], s, length, width) for s in SIDES for r in parts["railings"]] if parts["railings"] else []
    per = len(parts["railings"])
    for i, side in enumerate(SIDES):
        gaps = [(o["at"] - w / 2, o["at"] + w / 2) for o, w in [*((q, LADDER) for q in wanted), *((q, q["width"]) for q in openings)] if o["side"] == side]
        tri = np.concatenate(rails[i * per:(i + 1) * per]) if rails else np.zeros((0, 3, 3))
        said, high = _railing(tri, side, length if side in ("left", "right") else width, gaps, top, asked["railing"])
        problems += said
        heights += [high] if high else []
    left = list(parts["ladders"])
    for q in wanted:
        far = []
        for one in left:
            tri = _from_side(one["mesh"], q["side"], length, width)
            middle = (tri.reshape(-1, 3).min(0) + tri.reshape(-1, 3).max(0)) / 2
            far.append(float(np.hypot(middle[0] - q["at"], max(0.0, abs(middle[1] - 450) - 450))))
        if not far or min(far) > 600:
            problems.append(f"there is no ladder at {q['at']:.0f} mm of the {q['side']} side")
            continue
        one = left.pop(int(np.argmin(far)))
        said, found = _ladder(_from_side(one["mesh"], q["side"], length, width), one["name"], q["at"], top, q.get("cage", top > 3000))
        problems += said
        ladders += [found] if found else []
    problems += [f"{one['name']}: no ladder was asked for there" for one in left]
    return {"railing_mm": round(float(np.median(heights)), 1) if heights else None, "ladders": ladders, "problems": problems}


def _steel(parts, asked):
    """Columns, base plates, beams, edge beams and joists where the sizes put them: ([problems], the parts left over, what is free below)."""
    import framecheck as fc
    from hallcheck import _plate
    left, said, lows = list(parts), [], []
    wide, deep = fc.expected(asked["column"])[:2]
    steel, plate, width = asked["top"] - asked["deck"], asked["plate"], asked["width"]
    bays = int(np.ceil((asked["length"] - wide) / asked["bay"] - 1e-9))
    frames, rows = np.linspace(wide / 2, asked["length"] - wide / 2, bays + 1), np.linspace(deep / 2, width - deep / 2, int(np.ceil((width - deep) / asked["span"] - 1e-9)) + 1)

    def take(what, kind, near, judge):
        among = [p for p in left if p["class"] == kind]
        far = [np.linalg.norm((p["verts"].min(0) + p["verts"].max(0)) / 2 - near) for p in among]
        if not among or min(far) > 300:
            said.append(f"there is no {what}")
            return None
        found = among[int(np.argmin(far))]
        left[:] = [p for p in left if p is not found]
        said.extend(f"{what} ({found['name']}) {w}" for w in judge(found))
        return found

    def bar(what, profile, start, end):
        start, end = np.array([*start, steel], float), np.array([*end, steel], float)
        long, high = np.linalg.norm(end - start), fc.expected(profile)[1]
        along = (end - start) / long
        side = np.array([-along[1], along[0], 0.0])
        axes = np.stack([side, np.cross(along, side), along], 1)
        found = take(what, "IfcBeam", (start + end) / 2 - [0, 0, high / 2],
                     lambda p: fc.member((p["verts"] - start) @ axes + [0, high / 2, 0], p["faces"], profile, long)["problems"])
        lows.extend([found["verts"][:, 2].min()] if found else [])

    half, web = fc.expected(asked["beam"])[0] / 2, None
    for i, x in enumerate(frames, 1):
        for k, y in enumerate(rows, 1):
            c = take(f"column of frame {i}, line {k}", "IfcColumn", [x, y, (steel + plate) / 2],
                     lambda p, x=x, y=y: fc.member(p["verts"] - [x, y, plate], p["faces"], asked["column"], steel - plate)["problems"])
            if c and web is None:  # half its web: the corners nearest to its middle line
                web = float(np.abs(c["verts"][:, 0] - (c["verts"][:, 0].min() + c["verts"][:, 0].max()) / 2).min())
            if plate:
                take(f"base plate of frame {i}, line {k}", "IfcPlate", [x, y, plate / 2], lambda p, x=x, y=y: _plate(p, x, y, wide, deep, plate))
        for k, (y, far) in enumerate(zip(rows, rows[1:]), 1):
            bar(f"beam {k} of frame {i}", asked["beam"], [x, y + deep / 2], [x, far - deep / 2])
    for i, (x, on) in enumerate(zip(frames, frames[1:]), 1):
        for k, y in enumerate(rows, 1):
            bar(f"{'edge' if k in (1, len(rows)) else 'inner'} beam in bay {i}, line {k}", asked["beam"], [x + (web or 0), y], [on - (web or 0), y])
        n = int(np.ceil((on - x) / asked["joists"] - 1e-9))
        for j in range(1, n):
            at = x + (on - x) * j / n
            for k, (y, far) in enumerate(zip(rows, rows[1:]), 1):
                bar(f"joist {j} in bay {i}, field {k}", asked["joist"], [at, y + half], [at, far - half])
    return said, left, round(float(min(lows)), 1) if lows else None


def whole(parts, asked):
    """parts: [{"name", "class", "verts", "faces"}] of the platform in its own axes; asked: as measure() takes it, with column, beam, joist (profiles as
    framecheck takes them), bay, span, joists and plate."""
    mesh = lambda p: (p["verts"], p["faces"])  # noqa: E731
    plates = [p for p in parts if p["class"] == "IfcPlate"]
    deck = max(plates, key=lambda p: np.ptp(p["verts"][:, 0]) * np.ptp(p["verts"][:, 1]), default=None)
    if deck is None:
        return {"parts": len(parts), "problems": ["there is no deck"]}
    rails, ladders = ([{"name": p["name"], "mesh": mesh(p)} for p in parts if p["class"] == c] for c in ("IfcRailing", "IfcStair"))
    said, left, under = _steel([p for p in parts if p is not deck and p["class"] not in ("IfcRailing", "IfcStair")], asked)
    m = measure({"deck": mesh(deck), "railings": rails, "ladders": ladders}, asked)
    said += m.pop("problems") + [f"{p['name']}: the platform has no place for this {p['class'][3:].lower()}" for p in left]
    return {"under_mm": under, **m, "parts": len(parts), "problems": said}


def climbing(asked):
    """The room a climber takes on every ladder, from just above the ground to a person's height over the deck: (low, high) corners in the platform's axes."""
    out = []
    for q in asked.get("ladders", []):
        a, b, c, d = q["at"] - 340, q["at"] + 340, 215.0, 890.0  # across, and out from the deck's edge
        x, y = {"right": ((a, b), (-d, -c)), "left": ((a, b), (asked["width"] + c, asked["width"] + d)), "start": ((-d, -c), (a, b)),
                "end": ((asked["length"] + c, asked["length"] + d), (a, b))}[q["side"]]
        out.append((np.array([x[0], y[0], 60.0]), np.array([x[1], y[1], asked["top"] + 1000])))
    return out


def hanging(others, asked, room=2000.0):
    """Which of the others ({key: mesh}, in the platform's axes) hang less than `room` over the deck. What stands on the deck is equipment, not in the way."""
    import gatecheck as gc
    zone = lambda a, b: [(np.array([50.0, 50.0, asked["top"] + a]), np.array([asked["length"] - 50, asked["width"] - 50, asked["top"] + b]))]  # noqa: E731
    return [k for k, (v, f) in others.items() if gc.blocked(zone(300, room), v, f) and not gc.blocked(zone(2, 300), v, f)]
