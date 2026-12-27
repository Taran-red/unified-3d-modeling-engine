"""The verifier's own measuring of a hall's skin: do the purlins lie on the rafters and the rails on the columns, close enough together and held at both
ends, do the panels lie on them and close the hall, and is every door and window framed, open and where the job wants it? Plain numpy; shares no code
with cladding.py, which builds it.

Everything is in the hall's own axes: x along it from the middle of its first frame, y across it from the middle of its first line of columns, z up."""
import numpy as np

import framecheck as fc

TOL = 1.0  # mm
STEEL = 7850.0  # kg per m3
SAID = {"first_line": "first line", "last_line": "last line", "start": "start gable", "end": "end gable"}


def measure(parts, asked):
    """parts: {"steel", "roof", "fills", "hall": [item], "walls": {wall: item}}, an item being {"name", "class", "kind", "verts", "faces"}; hall: the
    frames under the skin. asked: the hall's span, spans, bays, eaves, pitch, column; the skin's purlin, rail, post (profiles as framecheck takes them),
    purlin_spacing, rail_spacing, post_spacing, roof, wall, base, overhang openings [{"wall", "name", "offset", "width", "height", "sill", "fill"}],
    and rooflights: {name of a roof panel: the area of the roof windows that the job cuts into it, mm2}.
    {"roof_m2", "walls_m2", "purlins", "rails", "steel_t", "problems"}."""
    m = _Skin(asked)
    problems = []
    lying = [p for p in parts["steel"] if p["kind"] == "PURLIN"]
    posts = [p for p in parts["steel"] if p["class"] == "IfcColumn"]
    problems += m.purlins(lying) + m.posts(posts, parts["hall"])
    rest = [p for p in parts["steel"] if p["kind"] != "PURLIN" and p["class"] != "IfcColumn"]
    on = {w: [] for w in SAID}
    for p in rest:
        w = next((w for w in SAID if m.lies_on(w, p["verts"])), None)
        if w is None:
            problems.append(f"{p['name']} stands off from the columns: it lies on no wall")
        else:
            on[w].append(p)
    rows = m.heights(on)
    for w in SAID:
        problems += m.rails(w, on[w], posts, parts["hall"], rows)
    roof_m2, said = m.roof(parts["roof"])
    problems += said
    walls_m2 = 0.0
    for w in SAID:
        if w not in parts["walls"]:
            problems.append(f"there is no wall for the {SAID[w]}")
            continue
        area, said = m.wall(w, parts["walls"][w])
        walls_m2 += area
        problems += said
    problems += m.fills(parts["fills"])
    volume = sum(_volume(p) for p in parts["steel"])
    return {"roof_m2": round(roof_m2, 2), "walls_m2": round(walls_m2, 2), "purlins": len(lying), "rails": sum(1 for p in rest if np.ptp(p["verts"][:, 2]) < m.rail[0] + TOL),
            "steel_t": round(volume / 1e9 * STEEL / 1000, 2), "problems": problems}


class _Skin:
    def __init__(self, a):
        self.a, self.tan, self.cos = a, np.tan(np.radians(a["pitch"])), np.cos(np.radians(a["pitch"]))
        self.frames = np.cumsum([0.0, *a["bays"]])
        self.rows = [a["span"] * i for i in range(a["spans"] + 1)]
        self.column, self.purlin, self.rail, self.post = (fc.expected(a[k])[:2] for k in ("column", "purlin", "rail", "post"))  # (width, depth)
        self.gable, self.long = self.column[0] / 2, self.column[1] / 2  # from the end frame, and from a line of columns, to the steel's outer face

    def steel(self, y):
        """The plane of the rafters' tops."""
        from_line = np.min([np.where((y >= a) & (y <= b), np.minimum(y - a, b - y), np.inf) for a, b in zip(self.rows, self.rows[1:])], axis=0)
        return self.a["eaves"] + self.tan * (np.where(np.isfinite(from_line), from_line, np.minimum(y - self.rows[0], self.rows[-1] - y)) + self.long)

    def on_wall(self, w, verts):
        """(along the wall, out from the columns' outer face, up)."""
        x, y, z = verts.T
        return np.stack({"first_line": (x, -y - self.long, z), "last_line": (x, y - self.rows[-1] - self.long, z),
                         "start": (y, -x - self.gable, z), "end": (y, x - self.frames[-1] - self.gable, z)}[w], 1)

    def lies_on(self, w, verts):
        out = self.on_wall(w, verts)[:, 1]
        return abs(out.min()) < TOL and abs(out.max() - self.rail[1]) < TOL

    def purlins(self, lying):
        problems, slopes = [], {}
        wide, deep = self.purlin
        limits = [-self.gable - self.rail[1], *self.frames[1:-1], self.frames[-1] + self.gable + self.rail[1]]
        for p in lying:
            v = p["verts"]
            y = (v[:, 1].min() + v[:, 1].max()) / 2
            k = int(np.clip(np.searchsorted(self.rows, y) - 1, 0, len(self.rows) - 2))
            way = 1 if y < (self.rows[k] + self.rows[k + 1]) / 2 else -1
            foot = np.array([self.rows[k] if way > 0 else self.rows[k + 1], 0.0])
            foot[1] = self.steel(foot[0])
            up, out = np.array([way * self.cos, self.tan * self.cos]), np.array([-way * self.tan * self.cos, self.cos])
            s, n = (v[:, 1:] - foot) @ up, (v[:, 1:] - foot) @ out
            if abs(n.min()) > TOL:
                problems.append(f"{p['name']}: this purlin is {n.min():.0f} mm off the rafters' tops")
            middle, start = (s.min() + s.max()) / 2, v[:, 0].min()
            bay = min(range(len(limits) - 1), key=lambda i: abs(limits[i] - start))
            away = max(abs(limits[bay] - start), abs(limits[bay + 1] - v[:, 0].max()))
            if away > TOL:
                problems.append(f"{p['name']}: this purlin ends {away:.0f} mm from where bay {bay + 1} does")
            size = fc.member(np.stack([s - middle, n - n.min() - deep / 2, v[:, 0] - start], 1), p["faces"], self.a["purlin"], limits[bay + 1] - limits[bay])["problems"]
            problems += [f"{p['name']}: this purlin {x}" for x in size]
            slopes.setdefault((k, way), {}).setdefault(bay, []).append(middle)
        apart = self.a["purlin_spacing"]
        edge = max(apart / 2, wide / 2 + deep * self.tan + 60)
        for k in range(len(self.rows) - 1):
            for way, side in ((1, "left"), (-1, "right")):
                first = -self.long / self.cos if k == (0 if way > 0 else len(self.rows) - 2) else 0.0
                for bay in range(len(limits) - 1):
                    got = sorted(slopes.get((k, way), {}).get(bay, []))
                    at = [first - max(edge - apart, 0), *got, self.a["span"] / 2 / self.cos]
                    gaps = [b - a for a, b in zip(at, at[1:])]
                    if len(got) < 2 or max(gaps[1:-1]) > apart + TOL or max(gaps[0], gaps[-1]) > edge + TOL:
                        problems.append(f"slope {k + 1} {side}, bay {bay + 1}: {len(got)} purlins, up to {max(gaps):.0f} mm apart, asked was {apart:g}")
                    elif min(gaps) < wide - TOL:
                        problems.append(f"slope {k + 1} {side}, bay {bay + 1}: two purlins in one place, {min(gaps):.0f} mm apart")
        return problems

    def posts(self, posts, hall):
        problems, wide, deep = [], *self.post
        places = {"start": [], "end": []}
        above = [p for p in hall if p["kind"] in ("RAFTER", "HAUNCH")]
        for p in posts:
            v = p["verts"]
            w = "start" if v[:, 0].mean() < self.frames[-1] / 2 else "end"
            at = self.on_wall(w, v)
            if abs(at[:, 1].max()) > TOL:
                problems.append(f"{p['name']}: this post is {abs(at[:, 1].max()):.0f} mm out of line with the columns' outer face")
            y, height = (at[:, 0].min() + at[:, 0].max()) / 2, np.ptp(v[:, 2])
            if abs(v[:, 2].min()) > TOL:
                problems.append(f"{p['name']}: this post starts at {v[:, 2].min():.0f} mm, not on the floor")
            problems += [f"{p['name']}: this post {x}" for x in fc.member(np.stack([at[:, 0] - y, at[:, 1] - at[:, 1].max() + deep / 2, v[:, 2] - v[:, 2].min()], 1), p["faces"], self.a["post"], height)["problems"]]
            frame = 0.0 if w == "start" else self.frames[-1]
            over = min((_over(q, frame + 7, y + d, v[:, 2].max() - 300) for q in above for d in (-wide / 2 + 0.5, 0, wide / 2 - 0.5)), default=np.inf)
            if not -TOL < over - v[:, 2].max() < 5:
                problems.append(f"{p['name']}: this post's top is at {v[:, 2].max():.0f} mm and the rafter over it at {over:.0f}")
            places[w].append((y, p["name"]))
        for w, got in places.items():
            at = sorted([*(y for y, _ in got), *self.rows])
            gap = max(b - a for a, b in zip(at, at[1:]))
            if gap > self.a["post_spacing"] + TOL:
                problems.append(f"{SAID[w]}: no post for {gap:.0f} mm, asked was one every {self.a['post_spacing']:g}")
            for (a, one), (b, other) in zip(sorted(got), sorted(got)[1:]):
                if b - a < wide:
                    problems.append(f"{SAID[w]}: two posts in one place, {one} and {other}")
        return problems

    def top(self, w, along):
        """How high the steel behind a wall can go: to the panel's top, or in a gable to under the purlins."""
        return self.under_roof(-self.long - self.rail[1] - self.a["wall"]) if w in ("first_line", "last_line") else float(self.steel(np.array(along)))

    def under_roof(self, y):
        return float(self.steel(np.array(y))) + self.purlin[1] / self.cos

    def heights(self, on):
        """The heights of the rows of rails: those that two walls or more have, as the rows run round the building."""
        found = {}
        for w, parts in on.items():
            mine = [o for o in self.a["openings"] if o["wall"] == w]
            for p in parts:
                at = self.on_wall(w, p["verts"])
                lo, hi = at.min(0), at.max(0)
                if hi[2] - lo[2] < self.rail[0] + TOL and not any(abs(lo[0] - o["offset"]) < TOL and (abs(lo[2] - o["sill"] - o["height"]) < TOL or abs(hi[2] - o["sill"]) < TOL) for o in mine):
                    found.setdefault(round((lo[2] + hi[2]) / 2), set()).add(w)
        return sorted(z for z, walls in found.items() if len(walls) > 1)

    def broken(self, w, rows, level, held, mine, ends):
        """Where a row of rails doesn't run on, though it has room under the roof and isn't cut by a door or window."""
        problems, wide = [], self.rail[0]
        stops = sorted({*ends, *((a + b) / 2 for _, a, b in held), *(e for o in mine for e in (o["offset"] - wide, o["offset"] + o["width"] + wide))})
        for z in rows:
            for a, b in zip(stops, stops[1:]):
                if any(a > o["offset"] - wide - TOL and b < o["offset"] + o["width"] + wide + TOL and z - wide / 2 < o["sill"] + o["height"] + wide
                       and (o["sill"] - self.a["base"] < 300 or z + wide / 2 > o["sill"] - wide) for o in mine):
                    continue
                u = np.linspace(a, b, 401)
                room = u[(self.steel(u) if w in ("start", "end") else np.full(len(u), self.top(w, 0))) >= z + wide / 2]
                if len(room) < 2 or room[-1] - room[0] < 110:  # shorter pieces are left out
                    continue
                for x in (room[0] + 10, (room[0] + room[-1]) / 2, room[-1] - 10):
                    if not any(p <= x <= q and abs((lo + hi) / 2 - z) < 2 for _, p, q, lo, hi in level):
                        problems.append(f"{SAID[w]}: the row of rails at {z:.0f} mm is broken between {room[0]:.0f} and {room[-1]:.0f} mm along it")
                        break
        return problems

    def rails(self, w, parts, posts, hall, rows):
        problems, wide, said = [], self.rail[0], SAID[w]
        side = "first_line" if w in ("first_line", "last_line") else "gable"
        frame = {"start": 0.0, "end": self.frames[-1]}.get(w)
        near = [p for p in hall if p["class"] == "IfcColumn" and (abs(np.mean(p["verts"][:, 0]) - frame) < 10 if side == "gable" else abs(np.mean(p["verts"][:, 1]) - {"first_line": 0.0, "last_line": self.rows[-1]}[w]) < 10)]
        near += [p for p in posts if side == "gable" and abs(p["verts"][:, 0].mean() - frame) < self.gable + 10]
        held = [(p["name"], *(f(self.on_wall(w, p["verts"])[:, 0]) for f in (np.min, np.max))) for p in near]
        level, upright = [], []
        for p in parts:
            at = self.on_wall(w, p["verts"])
            lo, hi = at.min(0), at.max(0)
            lying = hi[2] - lo[2] < wide + TOL and hi[0] - lo[0] > 2 * TOL
            (level if lying else upright).append((p["name"], lo[0], hi[0], lo[2], hi[2]))
            u, z = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2
            local = [at[:, 2] - z, at[:, 1] - self.rail[1] / 2, at[:, 0] - lo[0]] if lying else [at[:, 0] - u, at[:, 1] - self.rail[1] / 2, at[:, 2] - lo[2]]
            problems += [f"{p['name']} {x}" for x in fc.member(np.stack(local, 1), p["faces"], self.a["rail"], (hi[0] - lo[0]) if lying else hi[2] - lo[2])["problems"]]
            if hi[2] > min(self.top(w, lo[0]), self.top(w, hi[0])) + TOL:
                problems.append(f"{p['name']} sticks out over the {'panel' if side != 'gable' else 'rafters'}")
        for name, a, b, lo, hi in level:
            for end in (a, b):
                on = any(p - TOL <= end <= q + TOL for _, p, q in held) or any(min(abs(end - q), abs(end - p)) < TOL and z0 < hi - TOL and z1 > lo + TOL for _, p, q, z0, z1 in upright)
                if not on and not (side == "gable" and abs(self.top(w, end) - hi) < 2 * TOL + 2 * self.tan):
                    problems.append(f"{name}: nothing holds its end at {end:.0f} mm along the {said}")
        for i, a in enumerate(parts_ := [*level, *upright]):
            for b in parts_[i + 1:]:
                if min(a[2], b[2]) - max(a[1], b[1]) > TOL and min(a[4], b[4]) - max(a[3], b[3]) > TOL:
                    problems.append(f"{a[0]} and {b[0]} are in one place on the {said}")
        mine = [o for o in self.a["openings"] if o["wall"] == w]
        ends = (-self.gable, self.frames[-1] + self.gable) if side != "gable" else (-self.long, self.rows[-1] + self.long)
        worst = (0.0, 0.0)
        for u in np.arange(ends[0] + 150, ends[1] - 100, 500):
            if any(o["offset"] - wide - 1 < u < o["offset"] + o["width"] + wide + 1 for o in mine):
                continue
            at = sorted((lo + hi) / 2 for _, a, b, lo, hi in level if a - TOL <= u <= b + TOL)
            room = self.top(w, u)
            gaps = [b - a for a, b in zip([self.a["base"], *at], [*at, room])]
            gaps[-1] -= wide if at else 0
            worst = max(worst, (max(gaps), u))
        if worst[0] > self.a["rail_spacing"] + TOL:
            problems.append(f"{said}: no rail for {worst[0]:.0f} mm at {worst[1]:.0f} mm along it, asked was one every {self.a['rail_spacing']:g}")
        problems += self.broken(w, rows, level, held, mine, ends)
        for o in mine:
            problems += self.frame(w, o, level, upright, [*parts, *near, *(p for p in hall if p["kind"] == "BRACE")])
        return problems

    def frame(self, w, o, level, upright, others):
        a, b, low, head, wide = o["offset"], o["offset"] + o["width"], o["sill"], o["sill"] + o["height"], self.rail[0]
        door, problems = low - self.a["base"] < 300, []
        for at, way, side in ((a, -1, "left"), (b, 1, "right")):
            jamb = next((q for q in upright if abs((q[2] if way < 0 else q[1]) - at) < TOL and q[3] < low + TOL and q[4] > head + wide - TOL), None)
            if jamb is None:
                problems.append(f"{o['name']}: no upright along its {side} side")
            elif door and jamb[3] > TOL:
                problems.append(f"{o['name']}: the upright on its {side} side starts {jamb[3]:.0f} mm above the floor")
            elif not any(abs(q[3] - jamb[4]) < TOL and q[1] < jamb[1] + TOL and q[2] > jamb[2] - TOL for q in level) and jamb[4] < min(self.top(w, jamb[1]), self.top(w, jamb[2])) - 60:
                problems.append(f"{o['name']}: nothing holds the top of the upright on its {side} side")
        for z, over, what in ((head, 3, "over"), *(() if door else ((low, 4, "under"),))):
            if not any(abs(q[over] - z) < TOL and q[1] < a + TOL and q[2] > b - TOL for q in level):
                problems.append(f"{o['name']}: no rail right {what} it")
        for p in others:
            at = self.on_wall(w, p["verts"])
            if at[:, 1].max() < -self.column[1] - 50 or (not door and p["class"] == "IfcColumn") or (not door and p["kind"] == "BRACE"):
                continue
            if _crosses(at[:, [0, 2]], p["faces"], (a + 2, low + 2, b - 2, head - 2)):
                problems.append(f"{o['name']}: {p['name']} stands in it")
        return problems

    def roof(self, slabs):
        problems, area, left, thick = [], 0.0, list(slabs), self.a["roof"]
        out = self.rail[1] + self.a["wall"] + self.a["overhang"]
        x0, x1 = -self.gable - out, self.frames[-1] + self.gable + out
        for k in range(len(self.rows) - 1):
            middle = (self.rows[k] + self.rows[k + 1]) / 2
            for side, lo, hi in (("left", self.rows[k] - (self.long + out if k == 0 else 0), middle), ("right", middle, self.rows[k + 1] + (self.long + out if k == len(self.rows) - 2 else 0))):
                found = next((s for s in left if abs((s["verts"][:, 1].min() + s["verts"][:, 1].max()) / 2 - (lo + hi) / 2) < 200), None)
                if found is None:
                    problems.append(f"there is no roof panel on slope {k + 1} {side}")
                    continue
                left.remove(found)
                v = found["verts"]
                if max(abs(v[:, 0].min() - x0), abs(v[:, 0].max() - x1), abs(v[:, 1].min() - lo), abs(v[:, 1].max() - hi)) > TOL:
                    problems.append(f"{found['name']}: this roof panel covers {v[:, 0].min():.0f} to {v[:, 0].max():.0f} by {v[:, 1].min():.0f} to {v[:, 1].max():.0f} mm, not {x0:.0f} to {x1:.0f} by {lo:.0f} to {hi:.0f}")
                # its two faces: square to the slope, how high each corner is over the purlins' tops
                over = (v[:, 2] - self.a["eaves"] - self.tan * ((v[:, 1] - self.rows[k] if side == "left" else self.rows[k + 1] - v[:, 1]) + self.long)) * self.cos - self.purlin[1]
                if np.minimum(abs(over), abs(over - thick)).max() > TOL:
                    problems.append(f"{found['name']}: this roof panel lies {over.min():.0f} to {over.max():.0f} mm over the purlins, not 0 to {thick:g}")
                size, full = _volume(found) / thick, (x1 - x0) * (hi - lo) / self.cos - self.a.get("rooflights", {}).get(found["name"], 0)
                if abs(size - full) > max(1e5, full * 1e-4):
                    problems.append(f"{found['name']}: this roof panel has {size / 1e6:.2f} m2, not {full / 1e6:.2f}")
                area += size / 1e6
        return area, problems + [f"{s['name']}: the hall has no place for this roof panel" for s in left]

    def wall(self, w, panel):
        at, thick, said, problems = self.on_wall(w, panel["verts"]), self.a["wall"], SAID[w], []
        rail, base = self.rail[1], self.a["base"]
        if w in ("first_line", "last_line"):
            a, b = -self.gable - rail - thick, self.frames[-1] + self.gable + rail + thick
            line = [(a, self.top(w, a)), (b, self.top(w, b))]
        else:
            a, b = -self.long - rail, self.rows[-1] + self.long + rail
            at_ = sorted({a, b, *self.rows[1:-1], *((p + q) / 2 for p, q in zip(self.rows, self.rows[1:]))})
            line = [(y, self.under_roof(y)) for y in at_]
        if abs(at[:, 1].min() - rail) > TOL or abs(at[:, 1].max() - rail - thick) > TOL:
            problems.append(f"{said}: the panel stands {at[:, 1].min():.0f} to {at[:, 1].max():.0f} mm out from the columns, not {rail:g} to {rail + thick:g}")
        want = (a, b, base, max(z for _, z in line))
        got = (at[:, 0].min(), at[:, 0].max(), at[:, 2].min(), at[:, 2].max())
        if max(abs(p - q) for p, q in zip(want, got)) > TOL:
            problems.append(f"{said}: the panel goes from {got[0]:.0f} to {got[1]:.0f} mm and {got[2]:.0f} to {got[3]:.0f} mm high, not {want[0]:.0f} to {want[1]:.0f} and {want[2]:.0f} to {want[3]:.0f}")
        mine = [o for o in self.a["openings"] if o["wall"] == w]
        full = sum((q[0] - p[0]) * ((p[1] + q[1]) / 2 - base) for p, q in zip(line, line[1:])) - sum(o["width"] * (o["sill"] + o["height"] - max(o["sill"], base)) for o in mine)
        size = _volume(panel) / thick
        if abs(size / full - 1) > 0.002:
            problems.append(f"{said}: the panel has {size / 1e6:.2f} m2, not {full / 1e6:.2f}")
        a_, b_, c_ = (at[panel["faces"][:, i]] for i in range(3))
        inside = lambda u, z: fc._within(np.array([u, rail + thick / 2, z]), a_, b_, c_)  # noqa: E731
        for o in mine:
            lo, hi, low, head = o["offset"], o["offset"] + o["width"], max(o["sill"], base), o["sill"] + o["height"]
            holes = [(u, z) for u in (lo + 5, (lo + hi) / 2, hi - 5) for z in (low + 5, (low + head) / 2, head - 5)]
            solid = [(lo - 5, (low + head) / 2), (hi + 5, (low + head) / 2), ((lo + hi) / 2, head + 5), *([((lo + hi) / 2, low - 5)] if low - 5 > base else [])]
            if any(inside(*p) for p in holes) or not all(inside(*p) for p in solid):
                problems.append(f"{o['name']}: the hole for it isn't {lo:.0f} to {hi:.0f} mm along the {said} and {low:.0f} to {head:.0f} high")
        return size / 1e6, problems

    def fills(self, fills):
        problems, left = [], list(fills)
        for o in self.a["openings"]:
            if not o.get("fill"):
                continue
            want = np.array([o["offset"], o["offset"] + o["width"], o["sill"], o["sill"] + o["height"]], float)
            best = None
            for p in left:
                at = self.on_wall(o["wall"], p["verts"])
                off = max(abs(np.array([at[:, 0].min(), at[:, 0].max(), at[:, 2].min(), at[:, 2].max()]) - want).max(), self.rail[1] - at[:, 1].min(), at[:, 1].max() - self.rail[1] - self.a["wall"])
                if p["class"] == o["fill"] and (best is None or off < best[0]):
                    best = (off, p)
            if best is None or best[0] > TOL:
                problems.append(f"{o['name']}: there is no {o['fill'][3:].lower()} that fills it" + (f"; the nearest is {best[0]:.0f} mm off" if best else ""))
            if best:
                left = [p for p in left if p is not best[1]]
        return problems + [f"{p['name']}: the job has no opening for it" for p in left]


def _volume(p):
    a, b, c = (p["verts"][p["faces"][:, i]] for i in range(3))
    return abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum())) / 6


def _over(p, x, y, above):
    """The lowest place over (x, y) and `above` where a mesh is hit, going straight up."""
    a, b, c = (p["verts"][p["faces"][:, i]] for i in range(3))
    cross = lambda u, v: u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]  # noqa: E731
    at, flat = np.array([[x, y]]), cross((b - a)[:, :2], (c - a)[:, :2])
    keep = abs(flat) > 1e-6
    a, b, c, flat = a[keep], b[keep], c[keep], flat[keep]
    v, w = cross(at - a[:, :2], (c - a)[:, :2]) / flat, cross((b - a)[:, :2], at - a[:, :2]) / flat
    z = (a[:, 2] + v * (b - a)[:, 2] + w * (c - a)[:, 2])[(v > -1e-9) & (w > -1e-9) & (v + w < 1 + 1e-9)]
    return float(min(z[z > above], default=np.inf))


def _crosses(at, faces, box):
    """Does the outline of a mesh, seen square to the wall, enter a rectangle (u0, z0, u1, z1)?"""
    lo, hi = np.array(box[:2], float), np.array(box[2:], float)
    p, q = (np.concatenate([at[faces[:, i]] for i in k]) for k in ((0, 1, 2), (1, 2, 0)))
    d, t0, t1 = q - p, np.zeros(len(p)), np.ones(len(p))
    ok = np.ones(len(p), bool)
    for i in (0, 1):
        with np.errstate(divide="ignore", invalid="ignore"):
            a, b = (lo[i] - p[:, i]) / d[:, i], (hi[i] - p[:, i]) / d[:, i]
        still = abs(d[:, i]) < 1e-9
        ok &= ~still | ((p[:, i] > lo[i]) & (p[:, i] < hi[i]))
        t0, t1 = np.where(still, t0, np.maximum(t0, np.minimum(a, b))), np.where(still, t1, np.minimum(t1, np.maximum(a, b)))
    return bool((ok & (t0 < t1)).any())
