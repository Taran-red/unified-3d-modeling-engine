"""Which sizes the drawing of a part gives. On each axis the part's faces and the middles of its round shapes are places; every size ties two of them together,
and a size is taken only while its ends aren't tied yet. So each place can be worked out from the sheet, and no size is there twice.

The features say what belongs together (a bolt pattern, a slot); the finished solid says which faces are really there.
"""
import math

from build123d import GeomType
from OCP.BRepAdaptor import BRepAdaptor_Surface

from make_part import AXES, spots, steps

NEAR = 1e-3
LETTERS = "xyz"


def number(v):
    return f"{round(v, 2) + 0.0:g}"


def _axis(way):
    """Which axis a direction runs along, or None."""
    return next((i for i in range(3) if abs(abs(way[i]) - 1) < 1e-6), None)


def facts(solid):
    """What the finished solid has: {"box", "planes": per axis the places of its flat faces, "slants": [(points of a slanting face, axes it slants on, how much it cuts off an edge)], "cones": how wide each 45 degree cone is,
    "round": [(axis, a point on it, diameter, hollow, from, to)], "whole": those that go more than half round,
    "part": [(axis, a point on it, diameter, [the middles of its faces])] of the others, "half": those exactly half round, "radii": of every rounded face, "odd": how many faces of other kinds}"""
    box = solid.bounding_box()
    out = {"box": (tuple(box.min), tuple(box.max)), "planes": [set(), set(), set()], "slants": [], "cones": [], "half": [], "radii": set(), "round": [], "whole": [], "part": [], "odd": 0}
    turned, middles = {}, {}
    beside = {}
    for face in solid.faces():
        for e in face.edges():
            beside.setdefault(e, []).append(face)
    for face in solid.faces():
        if face.geom_type == GeomType.PLANE:
            way = tuple(face.normal_at())
            i = _axis(way)
            if i is not None:
                out["planes"][i].add(round(tuple(face.center())[i], 6))
            else:
                out["slants"].append(([tuple(v) for v in face.vertices()], [k for k in range(3) if abs(way[k]) > 1e-6], _cuts_off(face, beside)))
        elif face.geom_type == GeomType.CYLINDER:
            s = BRepAdaptor_Surface(face.wrapped)
            c = s.Cylinder()
            at, way = c.Axis().Location(), c.Axis().Direction()
            out["radii"].add(c.Radius())
            i = _axis((way.X(), way.Y(), way.Z()))
            if i is None:
                out["odd"] += 1
                continue
            at = [at.X(), at.Y(), at.Z()]
            at[i] = 0.0
            fb, mid = face.bounding_box(), face.position_at(0.5, 0.5)
            out_ = tuple(face.normal_at(mid))
            hollow = sum(o * (m - a) for k, (o, m, a) in enumerate(zip(out_, tuple(mid), at)) if k != i) < 0
            key = (i, *(round(v, 4) + 0.0 for v in at), round(2 * c.Radius(), 4), hollow)
            middles.setdefault(key, []).append(tuple(mid))
            old = turned.setdefault(key, [0.0, math.inf, -math.inf])
            old[0] += s.LastUParameter() - s.FirstUParameter()
            old[1], old[2] = min(old[1], tuple(fb.min)[i]), max(old[2], tuple(fb.max)[i])
        else:
            out["odd"] += 1
            if face.geom_type == GeomType.CONE:
                s = BRepAdaptor_Surface(face.wrapped)
                if abs(abs(math.degrees(s.Cone().SemiAngle())) - 45) < 0.01:
                    out["cones"].append(s.LastVParameter() - s.FirstVParameter())
            if face.geom_type == GeomType.TORUS:
                out["radii"].add(BRepAdaptor_Surface(face.wrapped).Torus().MinorRadius())
    for (i, x, y, z, d, hollow), (angle, lo, hi) in turned.items():
        out["round"].append((i, (x, y, z), d, hollow, lo, hi))
        if angle > math.pi + 0.01:
            out["whole"].append(out["round"][-1])
        else:
            if angle > math.pi - 0.01:
                out["half"].append((i, (x, y, z), d))
            out["part"].append((i, (x, y, z), d, middles[(i, x, y, z, d, hollow)]))
    return out


def _cuts_off(face, beside):
    """How much a flat face takes off the edge between its two neighbours, if it is a chamfer."""
    lines = [e for e in face.edges() if e.geom_type == GeomType.LINE]
    if not lines:
        return 0.0
    long = max(lines, key=lambda e: e.length)
    a, way = long @ 0, long % 0
    wide = max((v.center() - a).cross(way).length for v in face.vertices())
    ways = [tuple(g.normal_at()) for e in lines if (e % 0).cross(way).length < 1e-6 for g in beside[e] if g.geom_type == GeomType.PLANE and not g.is_same(face)]
    if len(ways) != 2:
        return wide / math.sqrt(2)
    return wide / max(math.sqrt(max(2 + 2 * sum(p * q for p, q in zip(*ways)), 0)), 1e-9)  # the angle between the neighbours tells


class Own:
    """What one feature puts where: places on an axis, round shapes, rounded corners, holes. Mirrored along with the part."""

    def __init__(self, f):
        self.f, self.name = f, f["name"]
        self.ends, self.sides, self.slots, self.rounds, self.corners, self.holes, self.rings, self.tips, self.odd = [], [], [], [], [], [], [], [], False
        self.look = AXES[f["on"]][2] if "on" in f else None

    def across(self, i, at):
        turn = lambda v: 2 * at - v  # noqa: E731
        flip = lambda p: tuple(turn(v) if k == i else v for k, v in enumerate(p))  # noqa: E731
        for name in ("ends", "sides"):
            getattr(self, name).extend([(k, sorted(turn(v) for v in vs)) for k, vs in getattr(self, name) if k == i])
        self.tips += [(k, turn(v)) for k, v in self.tips if k == i]
        self.slots += [(k, flip(p), long, wide) for k, p, long, wide in self.slots if self.look != i]
        for name in ("rounds", "corners"):
            getattr(self, name).extend([(n, flip(p), d) for n, p, d in getattr(self, name) if n != i])
        self.holes += [flip(p) for p in self.holes if self.look != i]
        self.rings += [flip(p) for p in self.rings if self.look != i]


def _point(axes, u, v, n=0.0):
    out = [0.0] * 3
    out[axes[0]], out[axes[1]], out[axes[2]] = u, v, n
    return tuple(out)


def _shape(own, s, axes):
    turn = s.get("turn_deg", 0) % 360
    if "ring" in s:
        own.rings.append(_point(axes, *s["ring"].get("at_mm", (0, 0))))
    for cu, cv in spots(s):
        if "circle_mm" in s:
            own.rounds.append((axes[2], _point(axes, cu, cv), s["circle_mm"]))
        elif "path_mm" in s:
            own.odd = True
        elif "slot_mm" in s and turn % 90 == 0:
            long, wide = s["slot_mm"]
            a, b = (0, 1) if turn % 180 == 0 else (1, 0)
            own.slots.append((axes[a], _point(axes, cu, cv), long, wide))
            own.sides.append((axes[b], [(cu, cv)[b] - wide / 2, (cu, cv)[b] + wide / 2]))
        elif "slot_mm" in s:
            own.odd = True
        elif "rect_mm" in s and turn % 90 == 0:
            w, h = s["rect_mm"] if turn % 180 == 0 else s["rect_mm"][::-1]
            own.sides += [(axes[0], [cu - w / 2, cu + w / 2]), (axes[1], [cv - h / 2, cv + h / 2])]
            r = s.get("corner_mm")
            own.corners += [(axes[2], _point(axes, cu + i * (w / 2 - r), cv + j * (h / 2 - r)), 2 * r) for i in (-1, 1) for j in (-1, 1)] if r else []
        elif "rect_mm" in s and "corner_mm" in s:
            own.odd = True
        else:  # a polygon, a hexagon, a rectangle at an angle: its corners
            a = math.radians(turn)
            for x, y in [p for p in steps(s) if not isinstance(p[0], tuple)]:
                own.tips += [(axes[0], cu + x * math.cos(a) - y * math.sin(a)), (axes[1], cv + x * math.sin(a) + y * math.cos(a))]


def _revolved(own, f, axes):
    along = LETTERS.index(f["axis"])
    foot = _point(axes, *((0, f["axis_at_mm"]) if along == axes[0] else (f["axis_at_mm"], 0)))
    out = axes[1] if along == axes[0] else axes[0]
    if f["angle_deg"] != 360:
        own.odd = True
    for s in f["shapes"]:
        corners = [(-s["rect_mm"][0] / 2, -s["rect_mm"][1] / 2), (s["rect_mm"][0] / 2, -s["rect_mm"][1] / 2), (s["rect_mm"][0] / 2, s["rect_mm"][1] / 2),
                   (-s["rect_mm"][0] / 2, s["rect_mm"][1] / 2)] if "rect_mm" in s else s.get("polygon_mm")
        if not corners or s.get("turn_deg") or "corner_mm" in s:
            own.odd = True
            continue
        for at in spots(s):
            points = [_point(axes, u + at[0], v + at[1]) for u, v in corners]
            own.ends.append((along, sorted({p[along] for p in points})))
            for p, q in zip(points, points[1:] + points[:1]):
                far = abs(p[out] - foot[out])
                if abs(p[out] - q[out]) < NEAR:
                    own.rounds += [(along, foot, 2 * far)] if far > NEAR else []
                elif abs(p[along] - q[along]) > NEAR:
                    own.odd = True


def owned(features):
    out = []
    for f in features:
        if f["op"] == "mirror":
            for own in out:
                own.across(LETTERS.index(f["across"]), f.get("at_mm", 0))
            continue
        own = Own(f)
        out.append(own)
        if f["op"] in ("extrude", "loft"):
            own.ends.append((own.look, [f["from_mm"], f["to_mm"]]))
        if f["op"] == "extrude":
            for s in f["shapes"]:
                _shape(own, s, AXES[f["on"]])
        elif f["op"] == "revolve":
            _revolved(own, f, AXES[f["on"]])
            own.look = None
        elif f["op"] == "hole":
            own.holes = [_point(AXES[f["on"]], u, v, f["from_mm"]) for u, v in spots(f)]
            own.rings = [_point(AXES[f["on"]], *f["ring"].get("at_mm", (0, 0)))] if "ring" in f else []
        elif f["op"] in ("loft", "sweep"):
            own.odd = True
    return out


def _deep(f, key="depth_mm"):
    return f"{number(f[key])} DEEP"


def _times(n):
    return f"{n}× " if n > 1 else ""


def _round_it(ring, axes):
    """How a ring of holes is said: its circle, and where it starts unless a hole lies straight beside or above the middle."""
    step, start = 360 / ring["count"], ring.get("start_deg", 0) % 360
    first = start % step
    square = any(abs((first + step * k) % 90) < 1e-6 or abs((first + step * k) % 90 - 90) < 1e-6 for k in range(int(ring["count"])))
    return f"ON Ø{number(ring['diameter_mm'])}" + ("" if square else f", FIRST AT {number(first)}°")


def _note(own):
    f, drill = own.f, f"Ø{number(own.f['diameter_mm'])}"
    end = "THRU" if f.get("through") else None
    if "thread" in f:
        deep = f.get("thread_mm", f.get("depth_mm"))
        said = [f"{f['thread']} THRU", drill] if end and "thread_mm" not in f else [f"{f['thread']}, {number(deep)} DEEP", f"{drill} THRU" if end else f"{drill}, {_deep(f)}"]
    else:
        said = [f"{drill} THRU" if end else f"{drill}, {_deep(f)}"]
    if "counterbore" in f:
        said.append(f"C'BORE Ø{number(f['counterbore']['diameter_mm'])}, {_deep(f['counterbore'])}")
    if "countersink" in f:
        said.append(f"CSK Ø{number(f['countersink']['diameter_mm'])} × {number(f['countersink']['angle_deg'])}°")
    if "ring" in f:
        said.append(_round_it(f["ring"], AXES[f["on"]]))
    return [_times(len(own.holes)) + said[0], *said[1:]]


def _all_there(own, known):
    """Is every hole still as the feature made it? Something added later may fill it, or a cut may take its floor away."""
    f, i, way = own.f, own.look, 1 if own.f["into"] == "+" else -1
    for at in own.holes:
        for d, deep in [(f["diameter_mm"], f.get("depth_mm"))] + ([(f["counterbore"]["diameter_mm"], f["counterbore"]["depth_mm"])] if "counterbore" in f else []):
            there = [r for r in known["round"] if r[0] == i and r[3] and abs(r[2] - d) < NEAR and all(abs(r[1][k] - at[k]) < NEAR for k in range(3) if k != i)]
            if not there or (deep is not None and not any(abs(r[5 if way > 0 else 4] - (at[i] + way * deep)) < 0.01 for r in there)):
                return False
    return True


class Axis:
    """The places on one axis and the sizes that tie them together."""

    def __init__(self, i, lo, hi):
        self.i, self.lo, self.hi, self.mid = i, lo, hi, (lo + hi) / 2
        self.of, self.items = {}, []

    def key(self, v):
        return next((k for k in self.of if abs(k - v) < NEAR), None)

    def place(self, v):
        if self.key(v) is None:
            self.of[v] = v
        return self.key(v)

    def root(self, v):
        v = self.key(v)
        while self.of[v] != v:
            v = self.of[v]
        return v

    def tied(self, a, b):
        return self.root(a) == self.root(b)

    def tie(self, a, b, feature, look, middle=None):
        """A size from a to b, if it says anything new. middle: both ends lie as far from this place, so it is tied too."""
        ends = [self.place(a), self.place(b)] + ([self.place(middle)] if middle is not None else [])
        if len({self.root(e) for e in ends}) < len(ends):
            return False
        for e in ends[1:]:
            self.of[self.root(e)] = self.root(ends[0])
        self.items.append({"kind": "linear", "axis": LETTERS[self.i], "a": min(a, b), "b": max(a, b), "said": [number(abs(b - a))], "feature": feature, "look": look, "middle": middle})
        return True


def _linear(i, owns, known, chamfered, unsaid):
    axis = Axis(i, known["box"][0][i], known["box"][1][i])
    real = [v for v in known["planes"][i]]
    is_real = lambda v: any(abs(v - r) < NEAR for r in real)  # noqa: E731
    slants, tips = {}, [v for own in owns for k, v in own.tips if k == i]
    for points, on, _ in known["slants"]:
        if i in on and len(on) == 2 and not chamfered(points):
            for v in dict.fromkeys(round(p[i], 4) for p in points):
                if any(abs(v - t) < NEAR for t in tips):
                    slants[v] = None
                elif not is_real(v):  # where cuts happen to meet: nobody makes a part by such a number
                    unsaid.add("the places where slanting faces are cut")
    needed = []  # (place, feature, the way one looks to see it, does it lie across the feature's own sketch)
    for own in owns:
        for k, vs in own.ends:
            needed += [(v, own, None, "end") for v in vs if k == i and is_real(v)]
        for k, vs in own.sides:
            needed += [(v, own, own.look, "side") for v in vs if k == i and is_real(v)]
        needed += [(p[k], own, own.look, "slot") for k, p, *_ in own.slots if k == i]
        middles = own.rings or [p for n, p, _ in own.rounds if n != i]
        needed += [(p[i], own, own.look, "round") for p in middles if own.look != i or own.look is None]
        needed += [(p[i], own, own.look, "hole") for p in (own.holes if not own.rings else []) if own.look != i]
    noted = [p[i] + (1 if own.f["into"] == "+" else -1) * own.f["counterbore"]["depth_mm"] for own in owns if own.holes and own.look == i and "counterbore" in own.f for p in own.holes]
    needed += [(v, None, None, "end") for v in real if not any(abs(v - n) < NEAR for n in noted)] + [(v, None, None, "slant") for v in slants]
    for v, *_ in needed:
        axis.place(v)
    if not needed:
        return []
    faces = is_real(axis.lo) or axis.key(axis.lo) is not None, is_real(axis.hi) or axis.key(axis.hi) is not None
    if all(faces):
        whose = next((own for v, own, *_ in needed if own and abs(v - axis.hi) < NEAR), None)
        look = next((l for v, own, l, _ in needed if own and l is not None and abs(v - axis.hi) < NEAR), None)
        axis.tie(axis.lo, axis.hi, whose.name if whose else None, look, axis.mid)
    # no flat end on either side: from the round shape nearest the part's middle, or whatever there is
    datum = axis.lo if faces[0] else axis.hi if faces[1] else min(needed, key=lambda n: (n[3] != "round", abs(n[0] - axis.mid)))[0]
    groups = {}
    for v, own, look, kind in needed:
        if own and kind != "end":
            groups.setdefault((own.name, kind), (own, look, []))[2].append(v)
    if axis.key(axis.mid) is not None and axis.tied(axis.mid, datum):
        for (name, kind), (own, look, vs) in groups.items():  # pairs either side of the part's middle
            for v in sorted(set(vs)):
                if v > axis.mid + NEAR and any(abs(2 * axis.mid - v - w) < NEAR for w in vs) and not axis.tied(v, axis.mid) and not axis.tied(2 * axis.mid - v, axis.mid):
                    axis.tie(v, 2 * axis.mid - v, name, look, axis.mid)
    for own in owns:
        for c, long in dict.fromkeys((p[k], long) for k, p, long, _ in own.slots if k == i):
            axis.items.append({"kind": "linear", "axis": LETTERS[i], "a": c - long / 2, "b": c + long / 2, "said": [number(long)], "feature": own.name, "look": own.look, "middle": c})
    for (name, kind), (own, look, vs) in groups.items():
        free = sorted((v for v in {axis.key(v) for v in vs} if not axis.tied(v, datum)), key=lambda v: abs(v - datum))
        if kind in ("side", "hole", "round") and free:
            held = [v for v in {axis.key(v) for v in vs} if axis.tied(v, datum)]
            first = min(held, key=lambda v: abs(v - free[0])) if held and kind == "side" else None
            if first is None:
                axis.tie(datum, free[0], name, look)
                first, free = free[0], free[1:]
            for v in free:
                axis.tie(first, v, name, look)
    for v, own, look, _ in sorted(needed, key=lambda n: abs(n[0] - datum)):
        axis.tie(datum, v, own.name if own else None, look)
    return axis.items


def choose(features, known, edges):
    """Every size of the sheet: [{"kind": linear, diameter, hole, radius, chamfer or left out, "said": lines of text, ...where it is}]"""
    owns, out = owned(features), []
    for own in owns:  # a slot whose round ends were cut into is no slot any more
        there = [s for s in own.slots if all(any(n == own.look and abs(d - s[3]) < NEAR and all(abs(at[k] - s[1][k] - (way * (s[2] - s[3]) / 2 if k == s[0] else 0)) < NEAR for k in range(3) if k != n)
                                                 for n, at, d in known["half"]) for way in (-1, 1))]
        own.odd |= len(there) < len(own.slots)
        own.slots = there
        if own.holes and not _all_there(own, known):
            own.odd, own.holes, own.rings = True, [], []
    cut = []
    for f in features:
        if f["op"] == "chamfer":
            cut += [(line, f["size_mm"]) for line in edges.get(f["name"], ())]
        if f["op"] == "mirror":
            i, at = LETTERS.index(f["across"]), f.get("at_mm", 0)
            cut += [([tuple(2 * at - v if k == i else v for k, v in enumerate(p)) for p in line], size) for line, size in cut]

    unsaid = set()

    def chamfered(points):
        middle = [sum(p[k] for p in points) / len(points) for k in range(3)]
        return any(min(math.dist(middle, q) for q in line) < size + math.dist(line[0], line[1]) for line, size in cut)
    for own in owns:
        if own.odd:
            out.append({"kind": "left out", "feature": own.name, "said": []})
    for i in range(3):
        out += _linear(i, owns, known, chamfered, unsaid)
    out += [{"kind": "left out", "feature": u, "said": []} for u in sorted(unsaid)]
    seen = set()
    for own in owns:
        found = {}
        for n, p, d in own.rounds:
            there = [r for r in known["whole"] if r[0] == n and abs(r[2] - d) < NEAR and all(abs(r[1][k] - p[k]) < NEAR for k in range(3) if k != n)]
            key = (n, *(round(p[k], 3) for k in range(3) if k != n), round(d, 3))
            if there and key not in seen:
                seen.add(key)
                found.setdefault((n, round(d, 4)), []).append((p, there[0][3], min(r[4] for r in there), max(r[5] for r in there)))
        for (n, d), those in found.items():
            ring = next((s["ring"] for s in own.f.get("shapes", ()) if "ring" in s and s.get("circle_mm") and abs(s["circle_mm"] - d) < NEAR), None)
            out.append({"kind": "diameter", "axis": LETTERS[n], "d": d, "at": [p for p, *_ in those], "hollow": those[0][1], "from": those[0][2], "to": those[0][3],
                        "said": [f"{_times(len(those))}Ø{number(d)}"] + ([_round_it(ring, None)] if ring else []), "feature": own.name})
        if own.holes:
            out.append({"kind": "hole", "axis": LETTERS[own.look], "into": own.f["into"], "at": own.holes, "d": own.f["diameter_mm"], "said": _note(own), "feature": own.name,
                        "thread": int(own.f["thread"][1:]) if "thread" in own.f else None, "deep": own.f.get("thread_mm", own.f.get("depth_mm")), "bore": own.f.get("counterbore", {}).get("diameter_mm"),
                        "wide": max(own.f["diameter_mm"], own.f.get("counterbore", {}).get("diameter_mm", 0), own.f.get("countersink", {}).get("diameter_mm", 0))})
        real = [c for c in own.corners if any(r[0] == c[0] and abs(r[2] - c[2]) < NEAR and all(abs(r[1][k] - c[1][k]) < NEAR for k in range(3) if k != c[0]) for r in known["round"])]
        for n, d in dict.fromkeys((n, d) for n, _, d in real):
            at = [p for m, p, e in real if (m, e) == (n, d)]
            out.append({"kind": "radius", "axis": LETTERS[n], "r": d / 2, "at": at, "said": [f"{_times(len(at))}R{number(d / 2)}"], "feature": own.name})
        if own.f["op"] in ("fillet", "chamfer"):
            lines, f = edges.get(own.name, []), own.f
            if f["op"] == "fillet" and not any(abs(r - f["radius_mm"]) < NEAR for r in known["radii"]):
                continue  # what was made later took it away
            if f["op"] == "chamfer" and not any(abs(w - f["size_mm"] * math.sqrt(2)) < 0.01 for w in known["cones"]) and not any(abs(w - f["size_mm"]) < 0.005 and chamfered(points) for points, _, w in known["slants"]):
                out.append({"kind": "left out", "feature": own.name, "said": []})
                continue
            size = f"R{number(f['radius_mm'])}" if f["op"] == "fillet" else f"{number(f['size_mm'])} × 45°"
            out.append({"kind": "radius" if f["op"] == "fillet" else "chamfer", "axis": None, "r": f.get("radius_mm", f.get("size_mm")), "lines": lines, "said": [_times(len(lines)) + size],
                        "feature": own.name})
    said = [(i["axis"], p, d) for i in out if i["kind"] in ("diameter", "hole") for p in i["at"] for d in (i["d"], i.get("bore"))]
    same = lambda n, p, d: any(a == LETTERS[n] and e and abs(e - d) < NEAR and all(abs(q[k] - p[k]) < NEAR for k in range(3) if k != n) for a, q, e in said)  # noqa: E731
    for n, p, d, hollow, lo, hi in known["whole"]:  # what no feature gives by itself, such as the inside of a shell
        if not same(n, p, d):
            more = next((i for i in out if i["kind"] == "diameter" and i["feature"] is None and (i["axis"], i["d"], i["hollow"]) == (LETTERS[n], d, hollow)), None)
            if more:
                more["at"].append(p)
                more["said"] = [f"{len(more['at'])}× Ø{number(d)}"]
            else:
                out.append({"kind": "diameter", "axis": LETTERS[n], "d": d, "at": [p], "hollow": hollow, "from": lo, "to": hi, "said": [f"Ø{number(d)}"], "feature": None})
    known_r = {round(i["r"], 3) for i in out if i["kind"] == "radius"} | {round(s["slot_mm"][1] / 2, 3) for f in features for s in f.get("shapes", ()) if "slot_mm" in s}
    loose = {}
    for n, p, d, middles in known["part"]:  # and the corners a shell rounds by itself
        if round(d / 2, 3) not in known_r and not same(n, p, d):
            loose.setdefault((n, d), []).append((p, middles[0]))
    for (n, d), those in loose.items():
        out.append({"kind": "radius", "axis": LETTERS[n], "r": d / 2, "at": [p for p, _ in those], "on": [m for _, m in those], "said": [f"{_times(len(those))}R{number(d / 2)}"], "feature": None})
    return out
