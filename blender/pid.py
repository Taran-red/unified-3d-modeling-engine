"""P&ID sheets: equipment, lines, valves, instruments and signals from a list of what is joined to what, laid out from left to right in the
direction of flow, on a grid of 5 mm: equipment in columns, lines at right angles, each on its own track, what is on a line spread along it.
Pure Python. Not to scale. pidcheck.py reads the sheet back without this file."""
import heapq
import math

import paper as papers

G = 5.0  # mm, the grid
LETTER = 0.6  # a letter's width by its size, on the safe side
TEXT, TAG, SMALL = 2.5, 3.0, 2.0  # sizes of words, mm
LEGEND_ROW = 9.0
WAYS = {"right": (1, 0), "down": (0, 1), "left": (-1, 0), "up": (0, -1)}
SIZES = {  # equipment: its width and height in grid steps, and whether it is round, with one place for a line on each side
    "vessel": (4, 8, False), "silo": (4, 8, False), "column": (4, 14, False), "drum": (8, 4, False), "tank": (6, 6, False), "pump": (4, 4, True), "compressor": (4, 4, True),
    "exchanger": (4, 4, True), "relief": (4, 4, True), "filter": (4, 4, False), "box": (6, 4, False),
    "block": (6, 4, False)}  # a box with its name inside, as wide as that needs: block diagrams
VALVES = {"gate": "Gate valve", "globe": "Globe valve", "ball": "Ball valve", "check": "Check valve", "control": "Control valve"}
ON_LINE = {**VALVES, "reducer": "Reducer"}
ON_IT = {*ON_LINE, "stream"}  # "stream": a diamond with the stream's number in it, on flow diagrams
DIAMOND = 4.0  # mm, from its middle to its corners
PLACES = {"field": "Instrument, in the field", "panel": "Instrument, on the panel", "dcs": "Instrument, on the control system's screen"}
SIGNALS = {"electric": "Electric signal", "pneumatic": "Pneumatic signal"}
NOTE = "Not to scale. Arrows: direction of flow. Lines that cross with a gap aren't joined; a dot is a joint."
CSS = """
.blender-mcp-pid path { fill: none; stroke: #000; stroke-width: 0.25; stroke-linejoin: miter; }
.blender-mcp-pid path.run { stroke-width: 0.7; }
.blender-mcp-pid path.gap { stroke: #fff; stroke-width: 3; }
.blender-mcp-pid path.over { stroke-width: 0.7; }
.blender-mcp-pid path.run.thin, .blender-mcp-pid path.over.utility { stroke-width: 0.35; }
.blender-mcp-pid path.signal { stroke-dasharray: 2 1; }
.blender-mcp-pid path.over.thin { stroke-width: 0.25; }
.blender-mcp-pid path.shell { fill: #fff; stroke-width: 0.5; }
.blender-mcp-pid circle.shell { fill: #fff; stroke: #000; stroke-width: 0.5; }
.blender-mcp-pid path.inner { stroke-width: 0.35; }
.blender-mcp-pid path.body { fill: #fff; stroke-width: 0.35; }
.blender-mcp-pid path.bar { stroke-width: 0.35; }
.blender-mcp-pid circle.full, .blender-mcp-pid circle.dot, .blender-mcp-pid path.arrow { fill: #000; stroke: none; }
.blender-mcp-pid circle.open, .blender-mcp-pid circle.ring { fill: #fff; stroke: #000; stroke-width: 0.35; }
.blender-mcp-pid path.square { fill: #fff; stroke-width: 0.35; }
.blender-mcp-pid path.leader { stroke-width: 0.25; }
.blender-mcp-pid text { font-family: Arial, sans-serif; font-size: 2.5px; fill: #000; stroke: none; text-anchor: middle; }
.blender-mcp-pid text.tag { font-size: 3px; font-weight: bold; }
.blender-mcp-pid text.small { font-size: 2px; }
.blender-mcp-pid text.left { text-anchor: start; }
.blender-mcp-pid text.head { font-size: 3px; font-weight: bold; text-anchor: start; }
"""


class Tight(Exception):
    """No room for something: lay it out wider, a line where it is the line's."""

    def __init__(self, why, line=None):
        super().__init__(why)
        self.line = line


# ---- what is asked

def sort_out(want):
    """Complain about what can't be drawn; nothing is guessed."""
    tags, seen = {}, set()
    for e in want["equipment"]:
        if e["kind"] not in SIZES:
            raise ValueError(f"{e['tag']} is a {e['kind']}: a diagram knows {', '.join(SIZES)}")
        if e["tag"] in tags:
            raise ValueError(f"{e['tag']} is there twice")
        tags[e["tag"]] = e
    lines = {}
    for ln in want["lines"]:
        if ln["name"] in lines:
            raise ValueError(f"line {ln['name']} is there twice")
        lines[ln["name"]] = ln
    for ln in want["lines"]:
        for way, word in (("from", "comes from"), ("to", "goes to")):
            end = ln[way]
            if "equipment" in end and end["equipment"] not in tags:
                raise ValueError(f"{ln['name']} {word} {end['equipment']}, which isn't on the diagram")
            if "line" in end:
                if end["line"] not in lines:
                    raise ValueError(f"{ln['name']} {word} line {end['line']}, which isn't on the diagram")
                if not any(p["kind"] == "tee" and p["line"] == ln["name"] for p in lines[end["line"]]["parts"]):
                    raise ValueError(f"{end['line']} has no tee for {ln['name']}")
        for p in ln["parts"]:
            if p["kind"] in ("tee", "tap"):
                continue
            if p["kind"] not in ON_IT:
                raise ValueError(f"{p.get('tag')} on {ln['name']} is a {p['kind']}: a diagram knows {', '.join(ON_LINE)}")
            if p["kind"] != "reducer" and p["tag"] in seen:
                raise ValueError(f"{p['tag']} is there twice")
            seen.add(p["tag"])
    at = {p["tag"]: ln["name"] for ln in want["lines"] for p in ln["parts"] if p["kind"] == "tap"}
    bubbles = {}
    for i in want["instruments"]:
        if i["tag"] in bubbles or i["tag"] in tags or i["tag"] in seen:
            raise ValueError(f"{i['tag']} is there twice")
        if i.get("on") and i["on"] not in tags:
            raise ValueError(f"{i['tag']} is on {i['on']}, which isn't on the diagram")
        bubbles[i["tag"]] = i
    for t in at:
        if t not in bubbles:
            raise ValueError(f"{t} on {at[t]} isn't among the instruments")
    moved = {p["tag"] for ln in want["lines"] for p in ln["parts"] if p["kind"] == "control"}
    for s in want["signals"]:
        for way, word in (("from", "starts at"), ("to", "ends at")):
            if s[way] not in bubbles and s[way] not in moved:
                raise ValueError(f"a signal {word} {s[way]}, which isn't " + ("a control valve" if s[way] in seen else "on the diagram"))
        if s["from"] == s["to"]:
            raise ValueError(f"a signal goes from {s['from']} to itself")
    return tags, lines, at, bubbles


def _wide(said, size):
    return LETTER * size * len(said)


# ---- where things stand, in grid steps

class Place:
    """Equipment, or the flag of a line that goes on elsewhere."""

    def __init__(self, tag, kind, name="", wide=None):
        self.tag, self.kind, self.name = tag, kind, name
        self.w, self.h, self.round = (wide, 2, False) if kind == "flag" else (wide or SIZES[kind][0], *SIZES[kind][1:])
        self.ends = []  # (line's name, "from" or "to")
        self.roomy = set()  # lines with something beside them: an instrument, an actuator, a branch
        self.at, self.x, self.y, self.column = {}, 0, 0, 0
        self.side = {}  # of an exchanger, where it is known: {end: "tube" or "shell"}
        self.over = {}  # {end: "top" or "bottom"}, where it is asked for

    def spread(self, order):
        """Give each line that ends here a place on a side: what leaves on the right, what comes in on the left. order: how high its other end is."""
        beside_ = [e for e in self.ends if e not in self.over]
        sides = {"left": sorted((e for e in beside_ if e[1] == "to"), key=order), "right": sorted((e for e in beside_ if e[1] == "from"), key=order)}
        if self.kind == "relief":  # an angle valve: in from below, out to the side
            if any(len(v) > 1 for v in sides.values()):
                raise ValueError(f"{self.tag} is a relief valve with {len(self.ends)} lines: one comes in and one goes out")
            self.at = {e: ((self.w // 2, self.h), "down") if e[1] == "to" else ((self.w, self.h // 2), "right") for e in self.ends}
            return
        if self.round and self.side:  # the tubes across, as its zigzag goes, and the shell from top to bottom
            self.at = {e: {("tube", "to"): ((0, self.h // 2), "left"), ("tube", "from"): ((self.w, self.h // 2), "right"),
                           ("shell", "to"): ((self.w // 2, 0), "up"), ("shell", "from"): ((self.w // 2, self.h), "down")}[self.side[e], e[1]] for e in self.ends}
            if len({at for at, _ in self.at.values()}) < len(self.ends):
                raise ValueError(f"{self.tag} has two lines that flow into, or out of, the same side of it. Say what it is with kind box")
            return
        if self.round:
            if len(self.ends) > 3 or max(len(v) for v in sides.values()) > 2:
                raise ValueError(f"{self.tag} has {len(self.ends)} lines: a {self.kind} is drawn with three at most, two on one side of the flow. Say what it is with kind box")
            self.at = {}
            for side, ends in sides.items():
                for n, e in enumerate(sorted(ends, key=lambda e: order(e)[1])):  # the line that the job names first goes straight through
                    self.at[e] = ((0 if side == "left" else self.w, self.h // 2), side) if n == 0 else ((self.w // 2, 0), "up")
            return
        steps = {side: [5 if {a[0], b[0]} & self.roomy else 2 for a, b in zip(ends, ends[1:])] for side, ends in sides.items()}
        if self.kind != "flag":
            self.h = max(SIZES[self.kind][1], *(sum(v) + 4 for v in steps.values()))
            if self.kind == "drum":  # it stays longer than it is high
                self.w = max(SIZES["drum"][0], 2 * math.ceil((self.h + 3) / 2))
        for side, ends in sides.items():
            first = (self.h - sum(steps[side])) // 2
            for n, e in enumerate(ends):
                self.at[e] = ((0 if side == "left" else self.w, first + sum(steps[side][:n])), side)
        for e, at in self.over.items():
            self.at[e] = ((self.w // 2, 0), "up") if at == "top" else ((self.w // 2, self.h), "down")

    def label(self, half):
        """The middle of its name in grid steps, half as long as `half`: right below it, or beside the line that leaves there."""
        return self.x + self.w / 2 - (half + 0.3 if any(way == "down" for _, way in self.at.values()) else 0)

    def port(self, end):
        (dx, dy), way = self.at[end]
        return (self.x + dx, self.y + dy), WAYS[way]


def columns(want, places, stretch):
    """Which column each place stands in: after all that flows into it. Ways back are left out of the count."""
    lines = {ln["name"]: ln for ln in want["lines"]}

    def stands(ln, way, seen=()):
        end = ln[way]
        if "equipment" in end:
            return end["equipment"]
        if "line" in end and end["line"] not in seen:
            return stands(lines[end["line"]], way, (*seen, ln["name"]))
        return None if "line" in end else (ln["name"], way)
    after = {t: [] for t in places}
    for ln in want["lines"]:
        a, b = stands(ln, "from"), stands(ln, "to")
        if a is not None and b is not None and a != b:
            after[a].append(b)
    state, order = {}, []

    def visit(t):
        state[t] = 1
        for n in list(after[t]):
            if state.get(n) == 1:
                after[t].remove(n)  # a way back
            elif n not in state:
                visit(n)
        state[t] = 2
        order.append(t)
    into = {n for v in after.values() for n in v}
    for t in [*(t for t in places if t not in into), *places]:
        if t not in state:
            visit(t)
    for t in places:
        places[t].column = 0
    for t in reversed(order):
        for n in after[t]:
            places[n].column = max(places[n].column, places[t].column + 1)
    for t in order:  # close to what follows: a source stands right before it
        if after[t] and t not in into:
            places[t].column = min(places[n].column for n in after[t]) - 1
    return stands


def stand(want, places, stretch, longer):
    """Columns from left to right, and in each the places one above the other, as level with their neighbours as they go."""
    stands = columns(want, places, stretch)
    joins = [(ln["name"], stands(ln, "from"), stands(ln, "to"), ln) for ln in want["lines"]]
    cols = {}
    for t, p in places.items():
        cols.setdefault(p.column, []).append(t)
    level = {t: float(n) for v in cols.values() for n, t in enumerate(v)}
    other = {(name, "from"): b for name, _, b, _ in joins} | {(name, "to"): a for name, a, _, _ in joins}
    index = {ln["name"]: n for n, ln in enumerate(want["lines"])}
    apart = 8 + stretch
    y = {}
    for sweep in range(7):  # there and back, and the last one along the flow
        for p in places.values():
            p.spread(lambda e: (level.get(other[e], 0.0), index[e[0]]))
        for c in sorted(cols, reverse=bool(sweep % 2)):
            wish, firm = {}, {}
            for t in cols[c]:
                p, at = places[t], []
                for e in p.ends:
                    q = places.get(other[e])
                    if q is not None and q is not p and q.tag in y and q.column != c:
                        back = (e[0], "to" if e[1] == "from" else "from")
                        behind = 3 * ((q.column > c) != bool(sweep % 2))  # what this sweep hasn't been to yet
                        at.append((behind + (2 if q.kind == "flag" else 0 if back in q.at else 1), y[q.tag] + (q.at[back][0][1] if back in q.at else q.h // 2) - p.at[e][0][1]))
                firm[t] = min(at)[0] if at else 9
                at = sorted(v for rank, v in at if rank == min(at)[0])  # straight lines count first, then what comes through a tee, then flags
                wish[t] = at[(len(at) - 1) // 2] if at else y.get(t, 0.0)  # level with one of them, not between two
            ranked = sorted(cols[c], key=lambda t: (wish[t] + places[t].h / 2, level[t]))
            k = min(range(len(ranked)), key=lambda n: (firm[ranked[n]], cols[c].index(ranked[n])))  # this one stays level, the others make room
            y[ranked[k]] = round(wish[ranked[k]])
            for a, b in zip(ranked[k:], ranked[k + 1:]):
                y[b] = max(round(wish[b]), y[a] + places[a].h + apart)
            for b, a in zip(ranked[k::-1], ranked[:k][::-1]):
                y[a] = min(round(wish[a]), y[b] - places[a].h - apart)
            level.update({t: y[t] + places[t].h / 2 for t in ranked})
    x = 0
    for c in sorted(cols):
        for t in cols[c]:
            p = places[t]
            p.x, p.y = x + (max(places[q].w for q in cols[c]) - p.w) // 2, y[t]
        x += max(places[t].w for t in cols[c])
        need, through = 8, 0
        for name, a, b, ln in joins:
            if a in places and b in places and places[a].column <= c < places[b].column:
                span, through = places[b].column - places[a].column, through + 1
                need = max(need, math.ceil((5 + 3 * len(ln["parts"]) + longer.get(name, 0)) / span), math.ceil(_wide(ln["tag"] or name, TEXT) / G / span) + 5)
        x += need + max(0, through - 1) + stretch


# ---- lines

class Tracks:
    def __init__(self, box):
        self.box, self.shut, self.own, self.on, self.near, self.beside = box, set(), {}, {}, set(), set()

    def close(self, x0, y0, x1, y1):
        self.shut |= {(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}

    def free(self, x0, y0, x1, y1):
        return all((x, y) not in self.shut and (x, y) not in self.own and (x, y) not in self.on for x in range(x0, x1 + 1) for y in range(y0, y1 + 1))

    def way(self, name, starts, goals):
        """The best way from one of starts to one of goals, each a (node, direction): few bends and few crossings. -> nodes, one grid step apart."""
        aim = [n for n, _ in goals]

        def rest(n, d):  # at least so far still, and so many bends
            return min(abs(n[0] - a) + abs(n[1] - b) + (0.0 if (d[1] == 0 and n[1] == b and (a - n[0]) * d[0] >= 0) or (d[0] == 0 and n[0] == a and (b - n[1]) * d[1] >= 0) else 6.0) for a, b in aim)
        heap, best, came, count = [], {}, {}, 0
        for n, d in starts:
            heapq.heappush(heap, (rest(n, d), 0.0, count, n, d))
            best[(n, d)], count = 0.0, count + 1
        x0, y0, x1, y1 = self.box
        ends = {n for n, _ in starts} | set(aim)
        while heap:
            _, cost, _, n, d = heapq.heappop(heap)
            cost = -cost  # of two as good, first the one that is further along
            if cost > best[(n, d)]:
                continue
            if (n, d) in goals:
                out = [n]
                while (n, d) in came:
                    n, d = came[(n, d)]
                    out.append(n)
                return out[::-1]
            crossing = n in self.on and n not in ends
            for e in WAYS.values():
                if e == (-d[0], -d[1]) or (e != d and (crossing or n in ends)):
                    continue
                m = (n[0] + e[0], n[1] + e[1])
                if not (x0 <= m[0] <= x1 and y0 <= m[1] <= y1) or m in self.shut and self.own.get(m) != name or self.own.get(m, name) != name:
                    continue
                more = 1.0 + (6.0 if e != d else 0.0) + (1.0 if m in self.near else 0.6 if m in self.beside else 0.0)  # room for an actuator or a bubble
                if m in self.on:
                    if (m, e) not in goals:
                        if m in ends or self.on[m] != ("h" if e[0] == 0 else "v"):
                            continue
                        more += 8.0
                elif m in ends and (m, e) not in goals:
                    continue
                if cost + more < best.get((m, e), math.inf):
                    best[(m, e)], came[(m, e)], count = cost + more, (n, d), count + 1
                    heapq.heappush(heap, (cost + more + rest(m, e), -(cost + more), count, m, e))
        raise Tight(f"no way for {name}", name)

    def lay(self, path):
        for i, n in enumerate(path):
            a, b = path[max(0, i - 1)], path[min(len(path) - 1, i + 1)]
            flat = "h" if a[1] == b[1] else "v" if a[0] == b[0] else "x"
            self.on[n] = "x" if n in self.on else flat
            self.near |= {(n[0] + dx, n[1] + dy) for dx, dy in WAYS.values()}
            self.beside |= {(n[0] + k * dx, n[1] + k * dy) for dx, dy in WAYS.values() for k in (2, 3, 4)}


def across(path, i):
    """Both directions square to a path at a node on one of its straights."""
    dx, dy = path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1]
    return sorted([(dy, -dx), (-dy, dx)], key=lambda d: (d[1], d[0]))  # up first, then left


def beside(path, i, side, part):
    """The grid nodes that a part's name takes on one side of its line."""
    flat, wide = side[0] == 0, _wide(part.get("tag") or "", TEXT) / G
    if flat:
        half = math.ceil(wide / 2 - 0.4)
        return [(path[i][0] + k, path[i][1] + side[1]) for k in range(-half, half + 1)]
    return [(path[i][0] + k * side[0], path[i][1]) for k in range(1, math.ceil(wide + 0.8) + 1)]


def around(tracks, path, a, b, held):
    """A bypass's way from node a to node b of its own line's path, when both are on one straight: square off it, along it and back, four steps away or more, so
    that names, valves and what is on the bypass have room. Not on the side of an actuator, held: [(node's place on the path, side)]. None: no such way."""
    lo, hi = sorted((a, b))
    if len({n[0] for n in path[lo:hi + 1]}) > 1 and len({n[1] for n in path[lo:hi + 1]}) > 1:
        return None
    busy = {s for i, s in held if lo < i < hi}
    for d in sorted(across(path, a), key=lambda s: s in busy):
        for far in range(5 if d in busy else 4, 14):
            off = lambda n, k: (n[0] + k * d[0], n[1] + k * d[1])  # noqa: E731,B023
            step = 1 if b > a else -1
            way = [*(off(path[a], k) for k in range(far)), *(off(path[i], far) for i in range(a, b + step, step)), *(off(path[b], k) for k in range(far - 1, -1, -1))]
            if all(tracks.free(*n, *n) for n in way[1:-1]):
                return way
    return None


def stations(name, path, parts, tracks, room=()):
    """Where along its path each part of a line sits, in order and spread out: [(index, side)]: the side its bubble, its actuator or its name is on.
    room: {branch: (how much it needs, whether it leaves here)}: a branch leaves early enough, and joins late enough, for what it carries."""
    n, last = len(parts), len(path) - 1
    if not n:
        return []

    def fits(part, i):
        half = 1 if part["kind"] in ("tee", "tap") else 2
        if i - half < 0 or i + half > last - 1:
            return None
        if len({p[0] for p in path[i - half:i + half + 1]}) > 1 and len({p[1] for p in path[i - half:i + half + 1]}) > 1:
            return None
        if any(tracks.on.get(p) == "x" for p in path[i - half + 1 if half > 1 else i:i + half]) or tracks.on.get(path[i]) == "x":
            return None
        if half == 2:
            empty = lambda s: all(n not in tracks.shut and n not in tracks.own and n not in tracks.on for n in beside(path, i, s, part))  # noqa: E731
            if part["kind"] != "control":
                return next(((s,) for s in (across(path, i) if path[i][1] == path[i + 1][1] else across(path, i)[::-1]) if empty(s)), None)
            for s in across(path, i):
                if not empty((-s[0], -s[1])):
                    continue
                a, b = (path[i][0] + s[0], path[i][1] + s[1]), (path[i][0] + 2 * s[0], path[i][1] + 2 * s[1])
                c = (path[i][0] + 3 * s[0], path[i][1] + 3 * s[1])
                if tracks.free(*a, *a) and tracks.free(*b, *b) and tracks.free(*c, *c):
                    return (s,)
            return None
        if part["kind"] == "tee":
            passes = "h" if path[i][1] == path[i + 1][1] else "v"  # a branch may cross the line next to this one
            open_ = [s for s in across(path, i) if tracks.free(*([path[i][0] + s[0], path[i][1] + s[1]] * 2))
                     and (tracks.free(*([path[i][0] + 2 * s[0], path[i][1] + 2 * s[1]] * 2)) or tracks.on.get((path[i][0] + 2 * s[0], path[i][1] + 2 * s[1])) == passes)]
            return (None,) if open_ else None
        for s in across(path, i):
            c = (path[i][0] + 3 * s[0], path[i][1] + 3 * s[1])
            if tracks.free(c[0] - 1, c[1] - 1, c[0] + 1, c[1] + 1) and tracks.free(*([path[i][0] + s[0], path[i][1] + s[1]] * 2)):
                return (s,)
        return None
    can = [{i: f for i in range(1, last) if (f := fits(p, i)) is not None} for p in parts]
    gap = lambda a, b: max(3, math.ceil((_wide(a.get("tag") or "", TEXT) + _wide(b.get("tag") or "", TEXT)) / 2 / G + 0.3) if a["kind"] in ON_LINE and b["kind"] in ON_LINE else 3)  # noqa: E731
    room, share = dict(room), [5.0] * (n + 1)
    for k, p in enumerate(parts):
        if p["kind"] == "tee" and p["line"] in room:
            need, leaves = room[p["line"]]
            if "end" in p:  # a bypass: room between its two tees, whichever comes first
                leaves = any(q.get("line") == p["line"] for q in parts[k + 1:])
            share[k + 1 if leaves else k] += need
    aim = [last * sum(share[:k + 1]) / sum(share) for k in range(n)]
    best = {i: (abs(i - aim[0]), (i,)) for i in can[0]}
    for k in range(1, n):
        wide, new = gap(parts[k - 1], parts[k]), {}
        for i in can[k]:
            before = [v for j, v in best.items() if j <= i - wide]
            if before:
                cost, chain = min(before)
                new[i] = (cost + abs(i - aim[k]), (*chain, i))
        best = new
    if not best:
        raise Tight(f"no room for what is on {name}", name)
    return [(i, can[k][i][0]) for k, i in enumerate(min(best.values())[1])]


def lay_out(want, stretch, longer=()):
    """{"places", "runs": {line: nodes}, "parts": {line: [(part, node, along, side)]}, "bubbles": {tag: (node, leader's end)}, "signals": [nodes]}"""
    tags, lines, taps, bubbles = sort_out(want)
    places = {t: Place(t, e["kind"], e.get("name") or "", max(6, 2 * math.ceil((_wide(t, TAG) + 4) / G / 2)) if e["kind"] == "block" else None) for t, e in tags.items()}
    for ln in want["lines"]:
        for way in ("from", "to"):
            if "sheet" in ln[way]:
                said = ln[way]["sheet"]
                p = places[(ln["name"], way)] = Place((ln["name"], way), "flag", said, wide=math.ceil((_wide(said, TEXT) + 7) / G))
                p.ends.append((ln["name"], way))
            elif "equipment" in ln[way]:
                p = places[ln[way]["equipment"]]
                p.ends.append((ln["name"], way))
                if ln[way].get("side"):
                    p.side[ln["name"], way] = ln[way]["side"]
                if ln[way].get("at"):
                    p.over[ln["name"], way] = ln[way]["at"]
    roomy = {ln["name"] for ln in want["lines"] if any(p["kind"] in ("tap", "tee", "control") for p in ln["parts"])}
    for p in places.values():
        p.roomy = roomy
        if len(p.side) != len(p.ends):
            p.side = {}
    stand(want, places, stretch, dict(longer))
    xs, ys = [p.x for p in places.values()] + [p.x + p.w for p in places.values()], [p.y for p in places.values()] + [p.y + p.h for p in places.values()]
    tracks = Tracks((min(xs) - 12, min(ys) - 16, max(xs) + 12, max(ys) + 18))
    for p in places.values():
        tracks.close(p.x - 1, p.y - 1, p.x + p.w + 1, p.y + p.h + 1)
        if p.kind not in ("flag", "block"):
            half = max(_wide(p.tag, TAG), _wide(p.name, SMALL)) / 2 / G
            mid = p.label(half)
            tracks.close(math.floor(mid - half), p.y + p.h, math.ceil(mid + half), p.y + p.h + (2 if p.name else 1))
        for e in p.ends:
            at, d = p.port(e)
            for k in range(3):
                tracks.own[(at[0] + k * d[0], at[1] + k * d[1])] = e[0]
    spots = {}
    for i in want["instruments"]:
        if not i.get("on"):
            continue
        p = places[i["on"]]
        used = {at[1] for at, _ in p.at.values() if at[0] in (0, p.w)}
        tries = [((p.x + p.w // 2, p.y - 3), (p.x + p.w // 2, p.y))] if not any(w == "up" for _, w in p.at.values()) else []
        if not p.round:
            tries += [((p.x + s, p.y + k), (p.x + (0 if s < 0 else p.w), p.y + k)) for k in range(2, p.h - 1) if not any(abs(k - u) < 2 for u in used) for s in (p.w + 3, -3)]
        for c, foot in tries:
            box = (c[0] - 1, c[1] - 1, c[0] + 1, c[1] + 1)
            if all(n not in tracks.own for n in [(x, y) for x in range(box[0], box[2] + 1) for y in range(box[1], box[3] + 1)]) and tracks.free(*box):
                tracks.close(*box)
                spots[i["tag"]] = (c, foot)
                break
        else:
            raise Tight(f"no room for {i['tag']}")
    room = {ln["name"]: (3 * len(ln["parts"]) + dict(longer).get(ln["name"], 0), "line" in ln["from"]) for ln in want["lines"]}
    runs, parts = {}, {}
    todo = sorted(want["lines"], key=lambda ln: (abs(sum(places[ln[w].get("equipment") or (ln["name"], w)].column * s for w, s in (("from", -1), ("to", 1)))) if not any("line" in ln[w] for w in ("from", "to")) else 99,
                                                 want["lines"].index(ln)))
    while todo:
        ln = next((q for q in todo if all("line" not in q[w] or q[w]["line"] in runs for w in ("from", "to"))), None)
        if ln is None:
            raise ValueError(f"{', '.join(q['name'] for q in todo)}: each branches off the other")
        todo.remove(ln)
        name, ends, tees = ln["name"], {}, {}
        for way in ("from", "to"):
            if "line" in ln[way]:
                mother = ln[way]["line"]
                node, i = next((node, i) for p, node, i, _ in parts[mother] if p["kind"] == "tee" and p["line"] == name and p.get("end", way) == way)
                tees[way] = i
                sides = across(runs[mother], i)
                ends[way] = [(node, d) for d in sides] if way == "from" else [(node, (-d[0], -d[1])) for d in sides]
            else:
                at, d = places[ln[way].get("equipment") or (name, way)].port((name, way))
                ends[way] = [(at, d if way == "from" else (-d[0], -d[1]))]
        path = None
        if len(tees) == 2 and ln["from"]["line"] == ln["to"]["line"]:
            mother = ln["from"]["line"]
            path = around(tracks, runs[mother], tees["from"], tees["to"], [(i, side) for p, _, i, side in parts[mother] if p["kind"] == "control"])
        path = path or tracks.way(name, ends["from"], ends["to"])
        tracks.lay(path)
        for way, n in (("from", path[0]), ("to", path[-1])):
            if "line" in ln[way]:
                tracks.on[n] = "x"
        runs[name], parts[name] = path, []
        for p, (i, side) in zip(ln["parts"], stations(name, path, ln["parts"], tracks, room)):
            parts[name].append((p, path[i], i, side))
            for k in range(-1, 2) if p["kind"] in ON_IT else (0,):
                tracks.on[path[i + k]] = "x"
            if p["kind"] in ON_LINE:  # nothing else where its name goes
                tracks.shut |= set(beside(path, i, side if p["kind"] != "control" else (-side[0], -side[1]), p))
            if p["kind"] == "control":
                for k in (1, 2):
                    tracks.shut.add((path[i][0] + k * side[0], path[i][1] + k * side[1]))
            if p["kind"] == "tap":
                c = (path[i][0] + 3 * side[0], path[i][1] + 3 * side[1])
                tracks.close(c[0] - 1, c[1] - 1, c[0] + 1, c[1] + 1)
                tracks.shut.add((path[i][0] + side[0], path[i][1] + side[1]))
                spots[p["tag"]] = (c, path[i])
    heads = {p["tag"]: ((node[0] + 2 * s[0], node[1] + 2 * s[1]), s) for v in parts.values() for p, node, _, s in v if p["kind"] == "control"}
    left = [i["tag"] for i in want["instruments"] if i["tag"] not in spots]
    while left:  # those on no line stand near what they are wired to
        tag = max(left, key=lambda t: (sum(1 for s in want["signals"] if t in (s["from"], s["to"]) and ({s["from"], s["to"]} - {t}) <= set(spots) | set(heads)), -left.index(t)))
        left.remove(tag)
        mates = [spots[m][0] if m in spots else heads[m][0] for s in want["signals"] if tag in (s["from"], s["to"]) for m in {s["from"], s["to"]} - {tag} if m in spots or m in heads]
        x0, y0, x1, y1 = tracks.box
        mx, my = (sum(m[0] for m in mates) / len(mates), min(m[1] for m in mates) - 4) if mates else (x0 + 4, y0 + 3)
        spot = min((n for n in ((x, y) for x in range(x0 + 2, x1 - 1) for y in range(y0 + 2, y1 - 1)) if tracks.free(n[0] - 2, n[1] - 2, n[0] + 2, n[1] + 2)),
                   key=lambda n: (abs(n[0] - mx) + abs(n[1] - my), n), default=None)
        if spot is None:
            raise Tight(f"no room for {tag}")
        tracks.close(spot[0] - 1, spot[1] - 1, spot[0] + 1, spot[1] + 1)
        spots[tag] = (spot, None)
    signals = []
    for n, s in enumerate(want["signals"]):
        name, ends = f"signal {n}", {}
        for way in ("from", "to"):
            turn = 1 if way == "from" else -1
            if s[way] in spots:
                c, foot = spots[s[way]]
                ends[way] = [((c[0] + d[0], c[1] + d[1]), (turn * d[0], turn * d[1])) for d in WAYS.values()
                             if (c[0] + d[0], c[1] + d[1]) not in tracks.on and not (foot and (foot[0] - c[0]) * d[0] + (foot[1] - c[1]) * d[1] > 0)]
            else:
                at, d = heads[s[way]]
                ends[way] = [(at, (turn * d[0], turn * d[1]))]
        for at, _ in ends["from"] + ends["to"]:
            tracks.own[at] = name
        path = tracks.way(name, ends["from"], ends["to"])
        for at, _ in ends["from"] + ends["to"]:
            tracks.own.pop(at)
        tracks.lay(path)
        tracks.on[path[0]] = tracks.on[path[-1]] = "x"
        signals.append(path)
    return {"places": places, "runs": runs, "parts": parts, "bubbles": spots, "signals": signals}


# ---- words

class Ink:
    """What is taken on the paper, in mm."""

    def __init__(self):
        self.boxes = []

    def add(self, x0, y0, x1, y1):
        self.boxes.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))

    def free(self, box, room=0.4):
        return not any(box[0] < b[2] + room and b[0] < box[2] + room and box[1] < b[3] + room and b[1] < box[3] + room for b in self.boxes)


def corners(path):
    return [path[0], *(b for a, b, c in zip(path, path[1:], path[2:]) if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1])), path[-1]]


def _lap(p, q):
    return min(p[2], q[2]) > max(p[0], q[0]) and min(p[3], q[3]) > max(p[1], q[1])


def write(want, laid):
    """Where each word goes: [(said, x, y, turned, class)], x and y its middle, on nothing else."""
    ink, out, mm = Ink(), [], lambda n: (n[0] * G, n[1] * G)
    for p in laid["places"].values():
        ink.add(p.x * G, p.y * G, (p.x + p.w) * G, (p.y + p.h) * G)
        if p.kind == "flag":
            out.append((p.name, (p.x + p.w / 2) * G, (p.y + p.h / 2) * G, False, ""))
            continue
        if p.kind == "block":
            out.append((p.tag, (p.x + p.w / 2) * G, (p.y + p.h / 2) * G, False, "tag"))
            continue
        y = (p.y + p.h) * G
        for said, size, cls, down in ((p.tag, TAG, "tag", 3.0), (p.name, SMALL, "small", 6.6)):
            if said:
                x = p.label(_wide(said, size) / 2 / G) * G
                out.append((said, x, y + down, False, cls))
                ink.add(x - _wide(said, size) / 2, y + down - size / 2, x + _wide(said, size) / 2, y + down + size / 2)
    for path in [*laid["runs"].values(), *laid["signals"]]:
        c = [mm(n) for n in corners(path)]
        for a, b in zip(c, c[1:]):
            ink.add(a[0] - 0.35 * (a[0] == b[0]), a[1] - 0.35 * (a[1] == b[1]), b[0] + 0.35 * (a[0] == b[0]), b[1] + 0.35 * (a[1] == b[1]))
        (ax, ay), (bx, by) = c[-2], c[-1]
        ink.add(bx - 1.3, by - 1.3, bx + 1.3, by + 1.3)
    for tag, (c, foot) in laid["bubbles"].items():
        x, y = mm(c)
        ink.add(x - G, y - G, x + G, y + G)
        if foot:
            ink.add(*mm(c), *mm(foot))
    for name, on in laid["parts"].items():
        path = laid["runs"][name]
        for p, node, i, side in on:
            (x, y), flat = mm(node), path[i - 1][1] == path[i + 1][1]
            if p["kind"] in ON_LINE:
                ink.add(x - (5 if flat else 2.5), y - (2.5 if flat else 5), x + (5 if flat else 2.5), y + (2.5 if flat else 5))
            if p["kind"] == "control":
                ink.add(x + 2 * G * side[0] - 3, y + 2 * G * side[1] - 3, x + 3 * bool(side[1]), y + 3 * bool(side[0]))
            if p["kind"] == "tee":
                ink.add(x - 1, y - 1, x + 1, y + 1)
            if p["kind"] == "stream":
                ink.add(x - DIAMOND, y - DIAMOND, x + DIAMOND, y + DIAMOND)
    symbols = []  # a name keeps well away from what isn't its own
    for name, on in laid["parts"].items():
        path = laid["runs"][name]
        for p, node, i, side in on:
            (x, y), flat = mm(node), path[i - 1][1] == path[i + 1][1]
            if p["kind"] in ON_LINE:
                symbols.append((p, (x - (5 if flat else 2.5), y - (2.5 if flat else 5), x + (5 if flat else 2.5), y + (2.5 if flat else 5))))
            if p["kind"] == "control":
                a, b = x + 2 * G * side[0], y + 2 * G * side[1]
                symbols.append((p, (a - 3, b - 3, a + 3, b + 3)))
    for name, on in laid["parts"].items():
        path = laid["runs"][name]
        for p, node, i, side in on:
            if p["kind"] not in ON_LINE or not p.get("tag"):
                continue
            (x, y), flat, half = mm(node), path[i - 1][1] == path[i + 1][1], _wide(p["tag"], TEXT) / 2
            first = side if p["kind"] != "control" else (-side[0], -side[1])
            tries = [(x, y + s * first[1] * 4.4) for s in (1, -1)] if flat else [(x + s * first[0] * (3.4 + half), y) for s in (1, -1)]
            room = lambda a, b: [(a - half - 2, b - TEXT / 2 - 1.5, a + half + 2, b + TEXT / 2 + 1.5), (a - half, b - TEXT / 2, a + half, b + TEXT / 2)]  # noqa: E731
            others = [q for m, q in symbols if m is not p]
            at = next(((a, b) for a, b in tries if ink.free(room(a, b)[1]) and not any(_lap(room(a, b)[0], q) for q in others)), None)
            if at is None:
                raise Tight(f"no room for the name of {p['tag']}", name)
            ink.add(at[0] - half, at[1] - TEXT / 2, at[0] + half, at[1] + TEXT / 2)
            out.append((p["tag"], *at, False, ""))
    for ln in want["lines"]:
        if any(p["kind"] == "stream" for p in ln["parts"]):
            continue  # its number is in the diamond
        said, c, tries = ln["tag"] or ln["name"], [mm(n) for n in corners(laid["runs"][ln["name"]])], []
        half = _wide(said, TEXT) / 2
        for a, b in zip(c, c[1:]):
            flat, long = a[1] == b[1], abs(b[0] - a[0]) + abs(b[1] - a[1])
            if long < 2 * half + 1:
                continue
            for k in range(int((long - 2 * half) / 2.5) + 1):
                s = half + 0.5 + k * 2.5
                if s + half > long:
                    break
                q = (a[0] + (b[0] - a[0]) / long * s, a[1] + (b[1] - a[1]) / long * s)
                for off, worse in ((-2.2, 0), (2.2, 5)):
                    tries.append((abs(s - long / 2) / 5 - min(long, 60) / 5 + worse + (0 if flat else 20), (q[0] + (0 if flat else off), q[1] + (off if flat else 0)), flat))
        for _, (x, y), flat in sorted(tries):
            box = (x - half, y - TEXT / 2, x + half, y + TEXT / 2) if flat else (x - TEXT / 2, y - half, x + TEXT / 2, y + half)
            if ink.free(box):
                ink.add(*box)
                out.append((said, x, y, not flat, ""))
                break
        else:
            raise Tight(f"no room for the number of {ln['name']}", ln["name"])
    return out


# ---- the drawing

def inset(kind, w, h, down):
    """How far inside its box a symbol's outline is, `down` mm below the box's top: heads are round, a hopper narrows. mm."""
    head = min(w, h) / 4
    if kind in ("vessel", "column"):
        end = min(down, h - down)
        return w * (1 - math.sqrt(end / head)) / 2 if end < head else 0.0
    if kind == "drum":
        return head * (1 - 2 * down / h) ** 2
    if kind == "silo":
        return max(0.0, (down - (h - 2 * G)) / (2 * G) * (w / 2 - 1.5))
    return w / 2 * (1 - down / G) if kind == "tank" and down < G else 0.0


def reach(place, node, shift):
    """Where on the sheet a line that comes to a node on the side of a place's box meets its outline."""
    x, y = node[0] * G + shift[0], node[1] * G + shift[1]
    if place.round or place.kind == "flag" or node[0] not in (place.x, place.x + place.w):
        return x, y
    off = inset(place.kind, place.w * G, place.h * G, (node[1] - place.y) * G)
    return x + (off if node[0] == place.x else -off), y


def _el(doc, tag, cls, **attributes):
    e = doc.createElement(tag)
    e.setAttribute("class", cls)
    for k, v in attributes.items():
        e.setAttribute(k, f"{v:.3f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v))
    return e


def _d(points, closed=False):
    return "M" + " L".join(f"{x:.3f},{y:.3f}" for x, y in points) + (" Z" if closed else "")


def _text(doc, said, x, y, size, cls="", turned=False):
    t = _el(doc, "text", cls, x=float(x), y=float(y + 0.36 * size)) if not turned else _el(doc, "text", cls, x=0.0, y=float(0.36 * size), transform=f"translate({x:.3f} {y:.3f}) rotate(-90)")
    t.appendChild(doc.createTextNode(said))
    return t


def _equipment(doc, kind, x, y, w, h):
    """The symbol in a box from (x, y), in mm."""
    g, cx, cy, r = _el(doc, "g", "equipment blender-mcp-pid-equipment"), x + w / 2, y + h / 2, w / 2
    path = lambda cls, d: g.appendChild(_el(doc, "path", cls, d=d))  # noqa: E731
    p = lambda a, b: f"{a:.3f},{b:.3f}"  # noqa: E731
    head = min(w, h) / 4
    if kind in ("vessel", "column"):
        path("shell", f"M{p(x, y + head)} Q{p(cx, y - head)} {p(x + w, y + head)} L{p(x + w, y + h - head)} Q{p(cx, y + h + head)} {p(x, y + h - head)} Z")
        for k in range(1, 6) if kind == "column" else ():
            path("inner", _d([(x, y + head + k * (h - 2 * head) / 6), (x + w, y + head + k * (h - 2 * head) / 6)]))
    elif kind == "drum":
        path("shell", f"M{p(x + head, y)} L{p(x + w - head, y)} Q{p(x + w + head, cy)} {p(x + w - head, y + h)} L{p(x + head, y + h)} Q{p(x - head, cy)} {p(x + head, y)} Z")
    elif kind == "tank":
        path("shell", _d([(x, y + G), (cx, y), (x + w, y + G), (x + w, y + h), (x, y + h)], True))
        path("inner", _d([(x, y + G), (x + w, y + G)]))
    elif kind == "silo":
        path("shell", _d([(x, y), (x + w, y), (x + w, y + h - 2 * G), (cx + 1.5, y + h), (cx - 1.5, y + h), (x, y + h - 2 * G)], True))
        path("inner", _d([(x, y + h - 2 * G), (x + w, y + h - 2 * G)]))
    elif kind == "relief":  # two triangles at right angles, and a spring
        path("shell", _d([(cx, cy), (cx - 4, y + h), (cx + 4, y + h), (cx, cy), (x + w, cy + 4), (x + w, cy - 4)], True))
        path("inner", _d([(cx, cy), (cx, cy - 2), (cx - 2, cy - 3), (cx + 2, cy - 4.5), (cx - 2, cy - 6), (cx + 2, cy - 7.5), (cx, cy - 8.5), (cx, y)]))
    elif kind in ("pump", "compressor", "exchanger"):
        g.appendChild(_el(doc, "circle", "shell", cx=float(cx), cy=float(cy), r=float(r)))
        if kind == "pump":
            path("inner", _d([(cx, cy - r), (cx + r, cy), (cx, cy + r)]))
        elif kind == "compressor":
            c, s = r * math.cos(math.radians(50)), r * math.sin(math.radians(50))
            c2, s2 = r * math.cos(math.radians(20)), r * math.sin(math.radians(20))
            path("inner", _d([(cx - c, cy - s), (cx + c2, cy - s2)]))
            path("inner", _d([(cx - c, cy + s), (cx + c2, cy + s2)]))
        else:
            path("inner", _d([(cx - r, cy), (cx - r / 2, cy), (cx - r / 5, cy - r / 2), (cx + r / 5, cy + r / 2), (cx + r / 2, cy), (cx + r, cy)]))
    else:
        path("shell", _d([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True))
        if kind == "filter":
            path("inner", _d([(x, y + h), (x + w, y)]))
    return g


def _valve(doc, kind, x, y, along, side=None):
    """What sits on a line, 10 mm long, pointing along it."""
    u, v = along, (-along[1], along[0])
    at = lambda a, b: (x + a * u[0] + b * v[0], y + a * u[1] + b * v[1])  # noqa: E731
    g = _el(doc, "g", ("reducer" if kind == "reducer" else "valve") + " blender-mcp-pid-valve")
    path = lambda cls, points, closed=False: g.appendChild(_el(doc, "path", cls, d=_d(points, closed)))  # noqa: E731
    if kind == "control":
        c, w = (x + side[0] * 6, y + side[1] * 6), (-side[1], side[0])
        top = (x + side[0] * 2 * G, y + side[1] * 2 * G)
        path("bar", [(x, y), c])
        a, b = (c[0] - 3 * w[0], c[1] - 3 * w[1]), (c[0] + 3 * w[0], c[1] + 3 * w[1])
        far = lambda q: (q[0] + side[0] * 4, q[1] + side[1] * 4)  # noqa: E731
        d = f"M{a[0]:.3f},{a[1]:.3f} Q{far(a)[0]:.3f},{far(a)[1]:.3f} {top[0]:.3f},{top[1]:.3f} Q{far(b)[0]:.3f},{far(b)[1]:.3f} {b[0]:.3f},{b[1]:.3f} Z"
        g.appendChild(_el(doc, "path", "body", d=d))
    if kind == "check":
        path("gap", [at(-5, 0), at(5, 0)])
        path("bar", [at(-5, -2.5), at(-5, 2.5)])
        path("bar", [at(5, -2.5), at(5, 2.5)])
        path("bar", [at(-5, -2.5), at(5, 2.5)])
    elif kind == "reducer":
        path("body", [at(-3, -2.5), at(3, -1.2), at(3, 1.2), at(-3, 2.5)], True)
    else:
        path("body", [at(-5, -2.5), at(5, 2.5), at(5, -2.5), at(-5, 2.5)], True)
        if kind in ("globe", "ball"):
            g.appendChild(_el(doc, "circle", "full" if kind == "globe" else "open", cx=float(x), cy=float(y), r=1.2 if kind == "globe" else 1.5))
    return g


def _diamond(doc, number, x, y):
    g = _el(doc, "g", "stream blender-mcp-pid-stream")
    g.appendChild(_el(doc, "path", "body", d=_d([(x - DIAMOND, y), (x, y - DIAMOND), (x + DIAMOND, y), (x, y + DIAMOND)], True)))
    g.appendChild(_text(doc, number, x, y, TEXT))
    return g


def _bubble(doc, tag, place, x, y):
    g = _el(doc, "g", "bubble blender-mcp-pid-instrument")
    if place == "dcs":
        g.appendChild(_el(doc, "path", "square", d=_d([(x - G, y - G), (x + G, y - G), (x + G, y + G), (x - G, y + G)], True)))
    g.appendChild(_el(doc, "circle", "ring", cx=float(x), cy=float(y), r=G))
    if place != "field":
        g.appendChild(_el(doc, "path", "bar", d=_d([(x - G, y), (x + G, y)])))
    letters, _, number = tag.partition("-")
    for said, down in ((letters, -1.6 if number else 0), (number, 1.8)):
        if said:
            size = min(TEXT, 8.0 / (LETTER * len(said)))
            t = _text(doc, said, x, y + down, size)
            if size < TEXT:
                t.setAttribute("style", f"font-size:{size:.2f}px")
            g.appendChild(t)
    return g


def _arrow(doc, tip, way, back=0.0):
    x, y = tip[0] - back * way[0], tip[1] - back * way[1]
    return _el(doc, "path", "arrow", d=_d([(x, y), (x - 3 * way[0] - 1.2 * way[1], y - 3 * way[1] - 1.2 * way[0]), (x - 3 * way[0] + 1.2 * way[1], y - 3 * way[1] + 1.2 * way[0])], True))


def legend(doc, want, x, y):
    """The symbols that this sheet uses, and what they are: a group, its width and its height."""
    parts = {p["kind"] for ln in want["lines"] for p in ln["parts"]}
    rows = [(k, said) for k, said in ON_LINE.items() if k in parts]
    rows += [(k, said) for k, said in PLACES.items() if any(i["place"] == k for i in want["instruments"])]
    rows += [(k, said) for k, said in SIGNALS.items() if any(s["kind"] == k for s in want["signals"])]
    g = _el(doc, "g", "legend")
    if not rows:
        return g, 0.0, 0.0
    g.appendChild(_text(doc, "Symbols", x, y + 2, TAG, "head"))
    down = y + 6
    for k, said in rows:
        tall = 13.0 if k in PLACES else 16.0 if k == "control" else LEGEND_ROW
        mid = down + tall / 2 + (4.0 if k == "control" else 0)  # its actuator stands on top
        if k in ON_LINE:
            g.appendChild(_el(doc, "path", "run", d=_d([(x, mid), (x + 14, mid)])))
            g.appendChild(_valve(doc, k, x + 7, mid, (1, 0), (0, -1)))
        elif k in PLACES:
            g.appendChild(_bubble(doc, "", k, x + 7, mid))
        else:
            g.appendChild(_el(doc, "path", "signal", d=_d([(x, mid), (x + 14, mid)])))
            for m in (3.5, 8.5) if k == "pneumatic" else ():
                g.appendChild(_slashes(doc, x + m, mid, (1, 0)))
        g.appendChild(_text(doc, said, x + 17, mid, TEXT, "left"))
        down += tall
    return g, 17 + max(_wide(said, TEXT) for _, said in rows), down - y


def _slashes(doc, x, y, along):
    u, v = along, (-along[1], along[0])
    at = lambda a, b: f"{x + a * u[0] + b * v[0]:.3f},{y + a * u[1] + b * v[1]:.3f}"  # noqa: E731
    return _el(doc, "path", "slash", d=f"M{at(-0.9, 1)} L{at(-0.1, -1)} M{at(0.1, 1)} L{at(0.9, -1)}")


def draw(doc, want, laid, words, shift):
    mm = lambda n: (n[0] * G + shift[0], n[1] * G + shift[1])  # noqa: E731
    g = _el(doc, "g", "blender-mcp-pid")
    straight = {}  # node: which runs pass it level
    ends = {}
    for ln in want["lines"]:
        path = [mm(n) for n in corners(laid["runs"][ln["name"]])]
        for way, k in (("from", 0), ("to", -1)):
            if "equipment" in ln[way]:
                path[k] = reach(laid["places"][ln[way]["equipment"]], laid["runs"][ln["name"]][k], shift)
        ends[ln["name"]] = path[-1]
        g.appendChild(_el(doc, "path", "run thin" if ln.get("thin") else "run", d=_d(path)))
    for s, path in zip(want["signals"], laid["signals"]):
        g.appendChild(_el(doc, "path", f"signal {s['kind']} blender-mcp-pid-signal", d=_d([mm(n) for n in corners(path)])))
    thin = {ln["name"] for ln in want["lines"] if ln.get("thin")}
    ways = [("over utility" if n in thin else "over", p) for n, p in laid["runs"].items()] + [("over thin blender-mcp-pid-signal", p) for p in laid["signals"]]
    for cls, path in ways:
        for a, n, b in zip(path, path[1:], path[2:]):
            if a[1] == b[1]:
                straight[n] = cls
    for _, path in ways:
        for a, n, b in zip(path, path[1:], path[2:]):
            if a[0] == b[0] and n in straight:  # it goes under the level one
                x, y = mm(n)
                g.appendChild(_el(doc, "path", "gap", d=_d([(x - 1.6, y), (x + 1.6, y)])))
                g.appendChild(_el(doc, "path", straight[n], d=_d([(x - 1.7, y), (x + 1.7, y)])))
    for s, path in zip(want["signals"], laid["signals"]):
        if s["kind"] == "pneumatic":
            c = [mm(n) for n in corners(path)]
            for a, b in zip(c, c[1:]):
                long = abs(b[0] - a[0]) + abs(b[1] - a[1])
                if long > 6:
                    g.appendChild(_slashes(doc, (a[0] + b[0]) / 2 + 1.25 * (a[1] == b[1]), (a[1] + b[1]) / 2 + 1.25 * (a[0] == b[0]), ((b[0] - a[0]) / long, (b[1] - a[1]) / long)))
    for p in laid["places"].values():
        x, y = mm((p.x, p.y))
        w, h = p.w * G, p.h * G
        if p.kind == "flag":
            f = _el(doc, "g", "flag")
            f.appendChild(_el(doc, "path", "shell", d=_d([(x, y + 1.5), (x + w - 3.5, y + 1.5), (x + w, y + h / 2), (x + w - 3.5, y + h - 1.5), (x, y + h - 1.5)], True)))
            g.appendChild(f)
        else:
            g.appendChild(_equipment(doc, p.kind, x, y, w, h))
    for ln in want["lines"]:
        path = laid["runs"][ln["name"]]
        for p, node, i, side in laid["parts"][ln["name"]]:
            if p["kind"] in ON_LINE:
                g.appendChild(_valve(doc, p["kind"], *mm(node), (path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1]), side))
            elif p["kind"] == "tee":
                g.appendChild(_el(doc, "circle", "dot", cx=float(mm(node)[0]), cy=float(mm(node)[1]), r=0.9))
            elif p["kind"] == "stream":
                g.appendChild(_diamond(doc, p["tag"], *mm(node)))
        way = (path[-1][0] - path[-2][0], path[-1][1] - path[-2][1])
        g.appendChild(_arrow(doc, ends[ln["name"]], way, 1.2 if "line" in ln["to"] else 0.0))
    for i in want["instruments"]:
        c, foot = laid["bubbles"][i["tag"]]
        if foot:
            at = reach(laid["places"][i["on"]], foot, shift) if i.get("on") else mm(foot)
            g.appendChild(_el(doc, "path", "leader", d=_d([at, mm(c)])))
        g.appendChild(_bubble(doc, i["tag"], i["place"], *mm(c)))
    for said, x, y, turned, cls in words:
        size = {"tag": TAG, "small": SMALL}.get(cls, TEXT)
        g.appendChild(_text(doc, said, x + shift[0], y + shift[1], size, cls, turned))
    return g


def sheet(doc, want, first="A4", title_h=20.0, foot=lambda width: 0.0):
    """The diagram on the smallest sheet from `first` up that holds it, with foot(its width) mm left free above the title block: {"paper", "size", "groups", "places": {tag: its middle on the sheet}, "runs", "note"}."""
    laid = words = why = None
    stretch, longer = 0, {}
    for n in range(24):
        try:
            laid = lay_out(want, stretch, longer)
            words = write(want, laid)
            break
        except Tight as exc:
            laid, why = None, exc
            if exc.line and longer.get(exc.line, 0) < 6 * (1 + n // 6):  # first only where it is tight
                longer[exc.line] = longer.get(exc.line, 0) + 4
            else:
                stretch += 2
    if laid is None:
        raise ValueError(f"the diagram can't be laid out clearly: {why}. Split it over two diagrams")
    xs, ys = [], []
    for p in laid["places"].values():
        xs += [p.x * G, (p.x + p.w) * G]
        ys += [p.y * G, (p.y + p.h) * G]
    for path in [*laid["runs"].values(), *laid["signals"]]:
        xs += [n[0] * G for n in path]
        ys += [n[1] * G for n in path]
    for c, _ in laid["bubbles"].values():
        xs += [c[0] * G - G, c[0] * G + G]
        ys += [c[1] * G - G, c[1] * G + G]
    for said, x, y, turned, cls in words:
        half = _wide(said, TAG if cls == "tag" else TEXT) / 2
        xs += [x - (2 if turned else half), x + (2 if turned else half)]
        ys += [y - (half if turned else 2), y + (half if turned else 2)]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    _, wide, tall = legend(doc, want, 0.0, 0.0)
    side = wide + 4 if tall else 0.0
    edge = papers.BORDER + papers.PAD
    names = list(papers.SIZES)
    for name in names[names.index(first):]:
        w, h = papers.SIZES[name]
        room = (w - 2 * edge - side, h - 2 * edge - title_h - 4 - foot(w - 2 * edge))
        if x1 - x0 <= room[0] and y1 - y0 <= room[1] and tall <= room[1]:
            break
    else:
        raise ValueError(f"the diagram is {x1 - x0:.0f} x {y1 - y0:.0f} mm, too large for A0: split it over two diagrams")
    shift = (edge + (room[0] - (x1 - x0)) / 2 - x0, edge + (room[1] - (y1 - y0)) / 2 - y0)
    drawn = draw(doc, want, laid, words, shift)
    if tall:
        drawn.appendChild(legend(doc, want, w - edge - wide, edge)[0])
    middle = {p.tag: ((p.x + p.w / 2) * G + shift[0], (p.y + p.h / 2) * G + shift[1]) for p in laid["places"].values() if p.kind != "flag"}
    return {"paper": name, "size": (w, h), "groups": [drawn], "places": middle, "runs": laid["runs"], "note": NOTE}
