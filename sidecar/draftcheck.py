"""Judges a changed DXF file without the code that changed it. The job's changes are made once more on the base file with a DXF library, and the two drawings have to
look the same; and the files' own text, record by record, may only differ where a change was asked for."""
import io
import math
import re
from collections import Counter, defaultdict

import ezdxf
from ezdxf import recover
from ezdxf.enums import TextEntityAlignment as Align
from ezdxf.math import OCS, Matrix44, Vec3

ALIGN = {"left": Align.LEFT, "center": Align.CENTER, "right": Align.RIGHT, "middle_left": Align.MIDDLE_LEFT, "middle_center": Align.MIDDLE_CENTER, "middle_right": Align.MIDDLE_RIGHT}
WEIGHTS = (5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 140, 200)
PLACES = {*range(10, 19), *range(20, 29), 42, 43, 44, 45, 46, 1011, 1021, 1012, 1022, 1013, 1023}  # codes that may change when a thing is moved
TURNS = PLACES | {50, 51, 52, 53, 460}
TIES = {330, 331, 332, 340, 350, 360, 5, 3, 71, 97, 102}  # and when something it knows is deleted
MAY = {"move": PLACES, "rotate": TURNS, "change_layer": {8}, "replace_text": {1, 3}, "set_attribute": {1}}
_AT, _TO = {10, 20, 30}, {11, 21, 31}
ADDED = {  # the parts and codes of a record that is added
    "LINE": (["AcDbLine"], _AT | _TO), "CIRCLE": (["AcDbCircle"], _AT | {40}), "ARC": (["AcDbCircle", "AcDbArc"], _AT | {40, 50, 51}), "TEXT": (["AcDbText", "AcDbText"], _AT | _TO | {40, 1, 50, 72, 73}),
    "LWPOLYLINE": (["AcDbPolyline"], {90, 70, 10, 20, 42}), "POLYLINE": (["AcDb2dPolyline"], _AT | {66, 70}), "VERTEX": (["AcDbVertex", "AcDb2dVertex"], _AT | {42}), "SEQEND": ([], set()),
    "HATCH": (["AcDbHatch"], _AT | {210, 220, 230, 2, 70, 71, 91, 92, 72, 73, 93, 97, 75, 76, 98}), "INSERT": (["AcDbBlockReference"], _AT | {66, 2, 41, 42, 43, 50}),
    "ATTRIB": (["AcDbText", "AcDbAttribute"], _AT | _TO | {40, 1, 50, 41, 51, 7, 71, 72, 2, 70, 74})}
FORMAT = re.compile(r"\\[\\{}~]|\\S(?:\\.|[^;])*;|(\\[fFHWQTACcp][^;]*;|\\[LlOoKkX]|[{}])")


def load(data):
    doc, auditor = recover.read(io.BytesIO(data))
    return doc, auditor


# ---- the files' own text

def _records(data):
    """[(key, [(code, value)], as it is)] of a file: key is a record's handle, or what it says when it has none."""
    lines, records = data.split(b"\n"), []
    for i in range(0, len(lines) - 1, 2):
        code, value = int(lines[i]), lines[i + 1].rstrip(b"\r")
        if code == 0 or not records:
            records.append([[], []])
        records[-1][0].append((code, value))
        records[-1][1].append(lines[i] + b"\n" + lines[i + 1])
        if code == 0 and value.strip() == b"EOF":
            break
    out, seen = [], Counter()
    for pairs, raw in records:
        kind = pairs[0][1].strip().upper()
        key = next((v.strip().upper().lstrip(b"0") for c, v in pairs[1:] if c in (5, 105)), None) if kind != b"SECTION" else None
        if kind == b"SECTION" and any(c == 2 and v.strip() == b"HEADER" for c, v in pairs[1:2]):
            key = b"the header"
        if key is None:
            name = next((v.strip().upper() for c, v in pairs[1:] if c == 2), b"")
            key = (kind, name) if kind in (b"LAYER", b"TABLE") else (kind, b"\n".join(raw))
        seen[key] += 1
        out.append(((key, seen[key]), pairs, b"\n".join(raw)))
    return out


def _differences(a, b):
    """The codes whose values differ between two records."""
    x, y = Counter(a), Counter(b)
    return {c for c, _ in ((x - y) + (y - x))}


def _said(value, encoding):
    text = value.decode(encoding, "surrogateescape")
    return re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), text).strip().lower()


def untouched(was, now, asked, new_handles, encoding):
    """What differs in the text of the two files and wasn't asked for."""
    a, b = _records(was), _records(now)
    old, new = {k: (p, r) for k, p, r in a}, {k: (p, r) for k, p, r in b}
    name = lambda k, p: p[0][1].strip().decode("ascii", "replace") + (f" {k[0].decode('ascii', 'replace')}" if isinstance(k[0], bytes) else "")  # noqa: E731
    layers, out = {n.lower() for n in asked.layers}, []
    named = lambda p: _said(next((v for c, v in p if c == 2), b""), encoding)  # noqa: E731
    dead = {h.encode() for h in asked.dead}
    grown = set(dead)  # what belonged to deleted things goes with them
    while more := {k[0] for k, p, _ in a if isinstance(k[0], bytes) and k[0] not in grown and any(c in (330, 331, 332) and v.strip().upper().lstrip(b"0") in grown for c, v in p[1:])
                   and k not in new and p[0][1].strip() in (b"DICTIONARY", b"DIMASSOC", b"XRECORD", b"FIELD", b"ACDBDICTIONARYWDFLT", b"DICTIONARYVAR")}:
        grown |= more
    renamed = {n.lower(): m.lower() for n, m in asked.renamed.items()}
    for k, p, _ in a:
        if k in new or isinstance(k[0], bytes) and k[0] in grown:
            continue
        if p[0][1].strip() == b"LAYER" and named(p) in renamed:
            continue
        out.append(f"{name(k, p)} is gone")
    for k, p, _ in b:
        if k in old:
            continue
        handle = k[0].decode("ascii", "replace") if isinstance(k[0], bytes) else None
        if p[0][1].strip() == b"LAYER" and k[1] == 1 and (named(p) in layers or named(p) in renamed.values()) and [named(q) for _, q, _ in b if q[0][1].strip() == b"LAYER"].count(named(p)) == 1:
            continue
        if k[1] == 1 and (handle in new_handles or handle is None and p[0][1].strip() in (b"SEQEND", b"VERTEX", b"ATTRIB") and new_handles):
            continue
        out.append(f"{name(k, p)} is new")
    for k in old.keys() & new.keys():
        (p, r), (q, s) = old[k], new[k]
        if r == s:
            continue
        handle = k[0].decode("ascii", "replace") if isinstance(k[0], bytes) else None
        may = set().union(*(MAY.get(op, set()) for op in asked.touched.get(handle, ())))
        codes = _differences(p, q)
        if k[0] == b"the header":
            wrong = _header(p, q, renamed, encoding)
            out += [f"the header's {w} is another" for w in wrong]
            continue
        if renamed:  # layers have other names everywhere
            put = lambda v: renamed.get(_said(v, encoding), _said(v, encoding))  # noqa: E731
            layer = p[0][1].strip() == b"LAYER"
            u = [(c, put(v) if c in (8, 1003) or layer and c == 2 else v) for c, v in p]
            w = [(c, _said(v, encoding) if c in (8, 1003) or layer and c == 2 else v) for c, v in q]
            codes = _differences(u, w)
        if any(v.strip().upper().lstrip(b"0") in grown for c, v in p if c >= 320):
            may |= TIES
        if not codes <= may or not codes and not renamed and r != s:
            out.append(f"{name(k, p)} has another {'code ' + ', '.join(map(str, sorted(codes - may))) if codes - may else 'order'}")
        elif not may and not renamed:
            out.append(f"{name(k, p)} is written another way")
    out += [f"{name(k, p)} has a handle that isn't one" for k, p, _ in b if k not in old and isinstance(k[0], bytes) and k[0] != b"the header" and not re.fullmatch(rb"[0-9A-F]{1,16}", k[0])]
    both = old.keys() & new.keys()
    if [k for k, _, _ in a if k in both] != [k for k, _, _ in b if k in both]:
        out.append("the file's records are in another order")
    for k, p, _ in b:
        lost = [v for c, v in p if (320 <= c <= 369 or c in (390, 480, 1005)) and v.strip().upper().lstrip(b"0") in dead]
        if lost:
            out.append(f"{name(k, p)} still points at a deleted {lost[0].strip().decode('ascii', 'replace')}")
    used = [int(k[0], 16) for k, _, _ in b if isinstance(k[0], bytes) and re.fullmatch(rb"[0-9A-F]+", k[0])]
    seed = next((q[1] for _, p, _ in b[:1] for (c, v), q in zip(p, p[1:]) if (c, v.strip()) == (9, b"$HANDSEED")), None)
    if seed and new_handles and used and int(seed, 16) <= max(used):
        out.append("the file's next handle ($HANDSEED) is one that is taken")
    if was.split(b"\n")[0].endswith(b"\r") != all(line.endswith(b"\r") for line in now.split(b"\n")[:-1]) and was.count(b"\r\n") in (0, was.count(b"\n")):
        out.append("its lines end in two ways")
    return out


def written(was, now, asked, pairs, version, encoding):
    """What is wrong in the text of new records: a copy differs from its original only in its place, and an added thing holds nothing strange. pairs: [(as asked, as in the file)]."""
    old, new, out = {k[0]: p for k, p, _ in _records(was)}, {k[0]: p for k, p, _ in _records(now)}, []
    get = lambda p, code: next((v.strip() for c, v in p if c == code), b"")  # noqa: E731
    zero, grouped = old.get(asked.zero.encode()), _loose
    for name in asked.layers:
        r = next((p for p in new.values() if p[0][1].strip() == b"LAYER" and _said(get(p, 2), encoding) == asked.renamed.get(name, name).lower()), None)
        if r and zero and (more := _differences(_loose(zero), _loose(r)) - {5, 2, 62, 6, 70, 370, 420, 430, 440}):
            out.append(f"the new layer {name} has another code {', '.join(map(str, sorted(more)))} than layer 0")
    for e, f in pairs:
        sources, parent = asked.source.get(id(e)), f.dxf.handle.encode()
        for i, x in enumerate(asked.own(f)):
            p, kind = new.get(x.dxf.handle.encode()), x.dxftype()
            if p is None:
                out.append(f"a new {kind} has no record")
                continue
            who, owner = f"the new {kind} {x.dxf.handle}", get(grouped(p), 330)
            if i and owner not in (parent, b"") and not sources:
                out.append(f"{who} belongs to {owner.decode('ascii', 'replace')}, not to its {f.dxftype()}")
            if not i and owner and owner != (e.dxf.owner or "").encode():
                out.append(f"{who} belongs to {owner.decode('ascii', 'replace')}, not to {e.dxf.owner}")
            if sources:
                q = old.get(sources[i].encode()) if i < len(sources) else None
                if q is None:
                    out.append(f"{who} has no original")
                    continue
                ops = asked.touched.get(sources[i], set()) | asked.touched.get(asked.own(e)[i].dxf.handle, set())
                may = PLACES | {5, 330} | ({97, 71} if kind == "HATCH" else set()) | set().union(*(MAY.get(op, set()) for op in ops))
                more = _differences(_loose(q), _loose(p)) - may
                if owner and i and owner != parent and owner != get(_loose(q), 330):
                    more |= {330}
                if more:
                    out.append(f"{who} differs from its original in code {', '.join(map(str, sorted(more)))}")
                continue
            parts, codes = ADDED.get(kind, ([], set()))
            want = ["AcDbEntity", *parts] if version >= "AC1012" else []
            if [v.strip().decode("ascii", "replace") for c, v in p if c == 100] != want:
                out.append(f"{who} hasn't the parts of a {kind}")
            if more := {c for c, _ in p} - codes - {0, 5, 8, 330, 100}:
                out.append(f"{who} has a strange code {', '.join(map(str, sorted(more)))}")
            if kind in ("VERTEX", "SEQEND") and get(p, 8) != get(new[f.dxf.handle.encode()], 8):
                out.append(f"{who} is on another layer than its {f.dxftype()}")
            if kind == "HATCH" and [get(p, c) for c in (71, 75, 76, 98)] != [b"0", b"1", b"1", b"1"]:
                out.append(f"{who} isn't a plain area")
    return out


def _loose(pairs):
    """A record without its ties: reactors and extension dictionary."""
    out, inside = [], False
    for c, v in pairs:
        if c == 102 and v.strip() in (b"{ACAD_REACTORS", b"{ACAD_XDICTIONARY"):
            inside = True
        elif c == 102 and inside:
            inside = False
        elif not inside:
            out.append((c, v))
    return out


def _header(p, q, renamed, encoding):
    def values(pairs):
        out, now = defaultdict(list), None
        for c, v in pairs:
            if c == 9:
                now = v.strip().decode("ascii", "replace")
            out[now].append((c, v))
        return out
    a, b, out = values(p), values(q), []
    for k in a.keys() | b.keys():
        if a.get(k) == b.get(k) or k == "$HANDSEED" and len(a[k]) == len(b[k]):
            continue
        if k == "$CLAYER" and renamed.get(_said(a[k][-1][1], encoding)) == _said(b[k][-1][1], encoding):
            continue
        out.append(k or "beginning")
    return out


# ---- choosing

def _reach(arc):
    """The ends of an ARC and where it reaches furthest."""
    ocs, d = OCS(arc.dxf.extrusion), arc.dxf
    a, b = d.start_angle, d.end_angle
    b += 360 * math.ceil((a - b) / 360 + 1e-15) if b <= a else 0
    at = [a, b] + [k * 90 for k in range(-12, 13) if a < k * 90 < b]
    return [ocs.to_wcs(Vec3(d.center) + Vec3.from_deg_angle(t, d.radius)) for t in at]


def _pieces(e):
    return [p for x in e.virtual_entities() for p in (_reach(x) if x.dxftype() == "ARC" else [x.dxf.start, x.dxf.end])]


def _spots(e):
    t, d = e.dxftype(), e.dxf
    if t == "LINE":
        return [d.start, d.end]
    if t == "CIRCLE":
        c = OCS(d.extrusion).to_wcs(d.center)
        return [c + Vec3(d.radius, d.radius), c - Vec3(d.radius, d.radius)]
    if t == "ARC":
        return _reach(e)
    if t in ("LWPOLYLINE", "POLYLINE"):
        return _pieces(e)
    if t == "ELLIPSE":
        tool = e.construction_tool()
        span = tool.param_span
        return list(tool.vertices([tool.start_param + span * k / 20000 for k in range(20001)]))
    if t == "SPLINE":
        return list(e.control_points) or list(e.fit_points)
    if t == "TEXT":
        return [OCS(d.extrusion).to_wcs(e.get_placement()[1])]
    if t == "MTEXT":
        return [d.insert]
    if t == "INSERT":
        return [OCS(d.extrusion).to_wcs(d.insert)]
    if t == "POINT":
        return [d.location]
    if t in ("SOLID", "TRACE"):
        return list(e.wcs_vertices())
    if t == "LEADER":
        return [Vec3(v) for v in e.vertices]
    if t == "DIMENSION":
        return [d.get(n) for n in ("defpoint", "defpoint2", "defpoint3") if d.hasattr(n)]
    if t == "HATCH":
        out, ocs = [], OCS(d.extrusion)
        for path in e.paths:
            if hasattr(path, "vertices"):
                line = ezdxf.entities.LWPolyline.new(dxfattribs={"flags": int(path.is_closed)})
                line.set_points([(x, y, b) for x, y, b in path.vertices], format="xyb")
                out += _pieces(line)
                continue
            for edge in path.edges:
                kind = type(edge).__name__
                if kind == "LineEdge":
                    out += [Vec3(edge.start), Vec3(edge.end)]
                elif kind == "ArcEdge":
                    out += _reach(ezdxf.entities.Arc.new(dxfattribs={"center": edge.center, "radius": edge.radius, "start_angle": edge.start_angle, "end_angle": edge.end_angle}))
                elif kind == "EllipseEdge":
                    x, y = edge.major_axis
                    w, h = math.hypot(x, y * edge.ratio), math.hypot(y, x * edge.ratio)
                    out += [Vec3(edge.center) + Vec3(w, h), Vec3(edge.center) - Vec3(w, h)]
                else:
                    out += [Vec3(v) for v in (*edge.control_points, *edge.fit_points)]
        return [ocs.to_wcs(v) for v in out]
    return None


class Asked:
    """The job's changes made with the library."""

    def __init__(self, doc, job):
        self.doc, self.words, self.new, self.dead, self.touched = doc, {}, [], set(), defaultdict(set)
        self.renamed, self.wrong, self.layers, self.source = {}, [], [x["name"] for x in job.get("layers", [])], {}
        self.zero = doc.layers.get("0").dxf.handle or ""
        self.first = {x.dxf.handle for x in _all(doc)}
        for x in job.get("layers", []):
            doc.layers.add(x["name"], color=x.get("color", 7), linetype=x.get("linetype", "Continuous"), lineweight=round(x["lineweight_mm"] * 100) if "lineweight_mm" in x else -3)
        for f in job["features"]:
            self.one(f)

    def spaces(self, space):
        return [self.doc.modelspace()] if space == "model" else [x for x in self.doc.layouts if x.name != "Model"]

    def plain(self, e):
        return self.words[id(e)] if id(e) in self.words else _words(e)

    def choose(self, select):
        many, squeeze = (lambda v: v if isinstance(v, list) else [v]), (lambda t: " ".join(t.split()).lower())
        out = []
        for space in self.spaces(select.get("space", "model")):
            for e in space:
                t = e.dxftype()
                fits = t != "VIEWPORT"
                fits = fits and ("layer" not in select or e.dxf.layer.lower() in {n.lower() for n in many(select["layer"])})
                fits = fits and ("type" not in select or t in many(select["type"]))
                fits = fits and ("handle" not in select or e.dxf.handle.lstrip("0").upper() in {h.lstrip("0").upper() for h in many(select["handle"])})
                fits = fits and ("block" not in select or t == "INSERT" and e.dxf.name.lower() == select["block"].lower())
                if fits and "text" in select:
                    fits = t in ("TEXT", "MTEXT") and self.like(squeeze(select["text"]), squeeze(self.plain(e)))
                if fits and "window" in select:
                    x0, y0, x1, y1 = select["window"]
                    near = 1e-6 * max(1, *map(abs, select["window"]))
                    spots = _spots(e)
                    fits = bool(spots) and all(x0 - near <= v.x <= x1 + near and y0 - near <= v.y <= y1 + near for v in map(Vec3, spots))
                if fits:
                    out.append((space, e))
        return out

    @staticmethod
    def like(pattern, said):
        first, *rest = pattern.split("*")
        if not rest:
            return said == first
        if not said.startswith(first):
            return False
        at = len(first)
        for piece in rest[:-1]:
            at = said.find(piece, at)
            if at < 0:
                return False
            at += len(piece)
        return said.endswith(rest[-1]) and len(said) - len(rest[-1]) >= at

    def own(self, e):
        """A thing with what belongs to it."""
        t = e.dxftype()
        out = [e, *(e.attribs if t == "INSERT" else e.vertices if t == "POLYLINE" else [])]
        if t in ("INSERT", "POLYLINE") and getattr(e, "seqend", None) is not None:
            out.append(e.seqend)
        return out

    def touch(self, e, op):
        things = self.own(e) if op != "set_attribute" else self.own(e)[1:]
        if e.dxftype() == "DIMENSION" and op == "move" and (block := e.get_geometry_block()) is not None:
            things += [x for b in block for x in self.own(b)]
        for x in things:
            if x.dxf.handle:
                self.touched[x.dxf.handle].add(op)

    def one(self, f):
        op = f["op"]
        if op == "rename_layer":
            self.renamed[f["from"]] = f["to"]
            self.doc.layers.get(f["from"]).rename(f["to"])
            for e in self.doc.entitydb.values():
                if e.dxf.is_supported("layer") and e.dxf.hasattr("layer") and e.dxf.layer.lower() == f["from"].lower():
                    e.dxf.layer = f["to"]
            return
        if "select" not in f:
            self.new.append(self.add(f))
            return
        chosen = self.choose(f["select"])
        if len(chosen) != f["expect"]:
            self.wrong.append(f"{f['id']}: the choice finds {len(chosen)}, not {f['expect']}")
        for space, e in chosen:
            self.touch(e, op)
            getattr(self, op)(f, space, e)

    def move(self, f, space, e, by=None):
        e.transform(Matrix44.translate(*(by or f["by"]), 0))

    def rotate(self, f, space, e):
        x, y = f["about"]
        e.transform(Matrix44.chain(Matrix44.translate(-x, -y, 0), Matrix44.z_rotate(math.radians(f["angle_deg"])), Matrix44.translate(x, y, 0)))

    def copy(self, f, space, e):
        for k in range(1, f.get("times", 1) + 1):
            c = e.copy()
            space.add_entity(c)
            if c.dxftype() == "HATCH":
                c.remove_association()
            for x, y in zip(self.own(e), self.own(c)):
                if id(x) in self.words:
                    self.words[id(y)] = self.words[id(x)]
                if x.dxf.handle in self.touched:  # what was done to the one it is copied from shows in it too
                    self.touched[y.dxf.handle] |= self.touched[x.dxf.handle]
            root = self.source.get(id(e)) or ([x.dxf.handle for x in self.own(e)] if e.dxf.handle in self.first else None)
            if root:
                self.source[id(c)] = root
            self.move(f, space, c, (f["by"][0] * k, f["by"][1] * k))
            self.new.append(c)

    def delete(self, f, space, e):
        if any(e is x for x in self.new):
            self.new = [x for x in self.new if x is not e]
        else:
            self.dead |= {x.dxf.handle for x in self.own(e) if x.dxf.handle}
        space.delete_entity(e)

    def change_layer(self, f, space, e):
        e.dxf.layer = f["layer"]
        for x in self.own(e)[1:]:
            if x.dxftype() != "ATTRIB":
                x.dxf.layer = f["layer"]

    def replace_text(self, f, space, e):
        self.words[id(e)] = self.plain(e).replace(f["find"], f["replace"])

    def set_attribute(self, f, space, e):
        for a in e.attribs:
            if a.dxf.tag.upper() == f["tag"].upper():
                self.words[id(a)] = f["value"]

    def add(self, f):
        m, op, on = self.doc.modelspace(), f["op"], {"layer": f["layer"]}
        if op == "line":
            return m.add_line(f["from"], f["to"], on)
        if op == "circle":
            return m.add_circle(f["center"], f["radius"], on)
        if op == "arc":
            return m.add_arc(f["center"], f["radius"], f["from_deg"], f["to_deg"], dxfattribs=on)
        if op == "polyline":
            points = [(p[0], p[1], p[2] if len(p) > 2 else 0) for p in f["points"]]
            return (m.add_polyline2d if self.doc.dxfversion < "AC1014" else m.add_lwpolyline)(points, format="xyb", close=f.get("closed", False), dxfattribs=on)
        if op == "hatch":
            h = m.add_hatch(color=256, dxfattribs=on)
            h.paths.add_polyline_path(f["points"], is_closed=True)
            return h
        if op == "text":
            t = m.add_text("?", height=f["height"], rotation=f.get("rotate_deg", 0), dxfattribs=on).set_placement(f["at"], align=ALIGN[f.get("align", "left")])
            self.words[id(t)] = f["text"]
            return t
        size = f.get("scale", 1)
        i = m.add_blockref(f["block"], f["at"], {**on, "rotation": f.get("rotate_deg", 0), "xscale": size, "yscale": size, "zscale": size})
        i.add_auto_attribs({})
        given = {k.upper(): v for k, v in f.get("attributes", {}).items()}
        defs = {a.dxf.tag: a for a in self.doc.blocks.get(f["block"]).attdefs()}
        for a in i.attribs:
            if a.dxf.layer == "0":
                a.dxf.layer = f["layer"]
            self.words[id(a)] = given.get(a.dxf.tag.upper(), _words(defs[a.dxf.tag]))
        return i


def _words(e):
    return e.plain_text(fast=False) if e.dxftype() == "MTEXT" else e.plain_text()


# ---- what a thing looks like

def look(e, words=None):
    """(what it is, in words; its numbers) of a thing: two that look the same have the same words and nearly the same numbers."""
    t, d, words = e.dxftype(), e.dxf, words or {}
    if not d.is_supported("layer"):
        return (t, repr(e)), []
    name, n = [t, d.layer.lower(), d.get("color", 256), d.get("linetype", "BYLAYER").upper(), d.get("lineweight", -1), d.get("invisible", 0)], []
    way = OCS(d.extrusion) if d.is_supported("extrusion") and d.hasattr("extrusion") else OCS()

    def at(*points):
        for p in points:
            n.extend(Vec3(p).xyz)

    def turned(deg):
        v = Vec3.from_deg_angle(deg)
        n.extend((1e3 * v.x, 1e3 * v.y))  # a thousandth of a radian counts as 1

    if t == "LINE":
        at(d.start, d.end)
    elif t == "POINT":
        at(d.location)
    elif t == "CIRCLE":
        at(way.to_wcs(d.center))
        n.append(d.radius)
    elif t == "ARC":
        at(way.to_wcs(d.center), *_reach(e)[:2])
        n.append(d.radius)
        name.append(way.uz.z > 0)
    elif t == "ELLIPSE":
        at(d.center, d.major_axis)
        n.extend((d.ratio, *(1e3 * f(p) for p in (d.start_param, d.end_param) for f in (math.cos, math.sin))))
    elif t in ("LWPOLYLINE", "POLYLINE"):
        if t == "LWPOLYLINE":
            pts, more = [(way.to_wcs(Vec3(x, y, d.elevation)), b, s, w) for x, y, s, w, b in e.get_points()], (e.closed, d.get("const_width", 0))
        else:
            pts, more = [(way.to_wcs(v.dxf.location), v.dxf.get("bulge", 0), v.dxf.get("start_width", 0), v.dxf.get("end_width", 0)) for v in e.vertices], (e.is_closed, 0)
        name += [len(pts), way.uz.z > 0, bool(more[0])]
        n.append(more[1])
        for p, *rest in pts:
            at(p)
            n.extend(1e3 * v for v in rest)
    elif t == "SPLINE":
        name += [d.degree, len(e.control_points), len(e.fit_points)]
        at(*e.control_points, *e.fit_points)
        n.extend(e.knots)
        n.extend(e.weights)
    elif t in ("TEXT", "ATTRIB", "ATTDEF"):
        align, p, _ = e.get_placement()
        name += [words.get(id(e)) if id(e) in words else _words(e), align.name, d.style.lower(), d.get("text_generation_flag", 0), *(() if t == "TEXT" else (d.tag, d.get("flags", 0)))]
        at(way.to_wcs(p))
        turned(d.rotation)
        n.extend((d.height, 1e3 * d.width, 10 * d.oblique))
    elif t == "MTEXT":
        said = words.get(id(e)) if id(e) in words else _words(e)
        name += [" ".join(said.split()), "".join(m or "" for m in FORMAT.findall(e.text)), d.attachment_point, d.style.lower()]
        at(d.insert)
        turned(e.get_rotation())
        n.extend((d.char_height, d.get("width", 0)))
    elif t == "INSERT":
        name += [d.name.lower(), len(e.attribs)]
        at(way.to_wcs(d.insert))
        turned(d.rotation)
        n.extend(1e3 * v for v in (d.xscale, d.yscale, d.zscale))
        for a in e.attribs:
            more, numbers = look(a, words)
            name.append(more)
            n.extend(numbers)
    elif t in ("SOLID", "TRACE"):
        at(*e.wcs_vertices())
    elif t == "LEADER":
        at(*e.vertices)
    elif t == "HATCH":
        name += [d.pattern_name.upper(), d.solid_fill, len(e.paths)]
        for path in e.paths:
            if hasattr(path, "vertices"):
                name.append(len(path.vertices))
                for x, y, b in path.vertices:
                    at(way.to_wcs(Vec3(x, y)))
                    n.append(1e3 * b)
                continue
            name.append(tuple(type(x).__name__ for x in path.edges))
            for edge in path.edges:
                kind = type(edge).__name__
                if kind == "LineEdge":
                    at(way.to_wcs(Vec3(edge.start)), way.to_wcs(Vec3(edge.end)))
                elif kind in ("ArcEdge", "EllipseEdge"):
                    at(way.to_wcs(Vec3(edge.center)), way.to_wcs(edge.start_point), way.to_wcs(edge.end_point))
                    n.append(edge.radius if kind == "ArcEdge" else 1e3 * edge.ratio)
                    name.append(bool(edge.ccw))
                else:
                    at(*(way.to_wcs(Vec3(v)) for v in (*edge.control_points, *edge.fit_points)))
        for line in e.pattern.lines if e.pattern else ():
            turned(line.angle)
            n.extend((*line.offset, *line.dash_length_items))
            # a pattern's line starts anywhere along itself and one offset further: its place across them is what counts
            across = Vec3.from_deg_angle(line.angle + 90)
            step = abs(across.dot(Vec3(line.offset))) or 1
            shift = 2 * math.pi * across.dot(Vec3(line.base_point)) / step
            n.extend((math.cos(shift), math.sin(shift)))
    elif t == "DIMENSION":
        name += [d.get("text", ""), d.dimtype & 15]
        at(*(d.get(k) for k in ("defpoint", "defpoint2", "defpoint3", "defpoint4", "text_midpoint") if d.hasattr(k)))
        n.append(d.get("angle", 0))
        block = e.get_geometry_block()
        for x in block or ():
            more, numbers = look(x, words)
            name.append(more)
            n.extend(numbers)
    else:
        name.append(repr(sorted((k, v) for k, v in e.dxfattribs().items() if k not in ("handle", "owner"))))
    return tuple(name), n


def same(a, b):
    return a[0] == b[0] and len(a[1]) == len(b[1]) and all(abs(x - y) <= 1e-6 + 1e-9 * max(abs(x), abs(y)) for x, y in zip(a[1], b[1]))


def _why(a, b):
    if a[0] != b[0]:
        k = next((i for i, (x, y) in enumerate(zip(a[0], b[0])) if x != y), None)
        return "it has more or less in it" if k is None else f"{str(b[0][k])[:80]!r}, not {str(a[0][k])[:80]!r}"
    k = next((i for i, (x, y) in enumerate(zip(a[1], b[1])) if abs(x - y) > 1e-6 + 1e-9 * max(abs(x), abs(y))), None)
    return "it has other points" if k is None else f"{b[1][k]:.6g}, not {a[1][k]:.6g}"


def has_handles(data):
    """Do the things of a file have handles of their own? R12 files may go without."""
    return bool(re.search(rb"\n\s*5\r?\n\s*[0-9A-Fa-f]+\r?\n", data[data.find(b"ENTITIES"):]))


def _all(doc):
    return [e for layout in doc.layouts for e in layout if e.dxftype() != "VIEWPORT"]


def changes(was, now, job):
    """{check: (problems, more)} of the file `now`, made from `was` by a job's changes."""
    try:
        return _changes(was, now, job)
    except (ezdxf.DXFError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:  # a file so broken that nothing can be said about it
        return {"changes": ([f"the file can't be compared: {type(exc).__name__}: {str(exc)[:200]}"], {})}


def _changes(was, now, job):
    try:
        doc, errors = load(now)
    except (ezdxf.DXFError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        return {"opens": ([f"the file can't be read: {type(exc).__name__}: {str(exc)[:200]}"], {})}
    before, old_errors = load(was)
    known = Counter(e.code for e in old_errors.errors)
    out = {"opens": ([f"the file has an error it didn't have: {e.message}" for e in errors.errors if known[e.code] < sum(x.code == e.code for x in errors.errors)], {"dxf_version": doc.dxfversion})}
    with_handles = {e.dxf.handle for e in _all(before)}
    named = has_handles(was)
    there = set(before.entitydb.keys())  # attributes and such too, not only whole things
    asked = Asked(before, job)
    wrong, words = list(asked.wrong), asked.words
    layers = lambda d: {x.dxf.name.lower(): (x.dxf.color, x.dxf.linetype.upper(), x.dxf.get("lineweight", -3), x.dxf.flags) for x in d.layers}  # noqa: E731
    a, b = layers(before), layers(doc)
    wrong += [f"there is no layer {k}" if k not in b else f"nobody asked for layer {k}" if k not in a else f"layer {k} is {b[k]}, not {a[k]}" for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]

    fresh = [e for e in _all(doc) if e.dxf.handle not in with_handles] if named else []
    if named:
        for handle in asked.touched.keys() & there:  # what the job made itself is looked for among the new things
            e = before.entitydb.get(handle)
            if e is None or not e.is_alive or handle in asked.dead or e.dxftype() in ("VERTEX", "SEQEND"):
                continue
            other = doc.entitydb.get(handle)
            if other is None or other.dxftype() != e.dxftype():
                wrong.append(f"{e.dxftype()} {handle} is gone")
            elif not same(x := look(e, words), y := look(other)):
                wrong.append(f"{e.dxftype()} {handle}: {_why(x, y)}")
        wrong += [f"{h} should have been deleted" for h in asked.dead if h in doc.entitydb]
        want = asked.new
    else:
        want, fresh = _all(before), _all(doc)
    places = [look(e) for e in fresh]
    free, pairs = list(range(len(fresh))), []
    paper = lambda e: bool(e.dxf.get("paperspace", 0)) or e.get_layout() is not None and e.get_layout().name != "Model"  # noqa: E731
    for e in want:
        x = look(e, words)
        k = next((k for k in free if same(x, places[k]) and paper(e) == paper(fresh[k])), None)
        if k is None:
            wrong.append(f"there is no new {e.dxftype()} on layer {e.dxf.layer} as asked" if named else f"a {e.dxftype()} on layer {e.dxf.layer} isn't as it should be")
        else:
            free.remove(k)
            pairs.append((e, fresh[k]))
    wrong += [f"nobody asked for the {fresh[k].dxftype()} {fresh[k].dxf.handle} on layer {fresh[k].dxf.layer}" for k in free]
    out["changes"] = (wrong, {"changed": len({h for h, ops in asked.touched.items() if ops - {"copy", "delete"} and h in with_handles and h not in asked.dead}), "new": len(asked.new), "deleted": len(asked.dead & with_handles)})

    own = lambda e: {x.dxf.handle for x in asked.own(e)}  # noqa: E731
    encoding = "utf-8" if doc.dxfversion >= "AC1021" else doc.encoding
    if named:
        rest = untouched(was, now, asked, set().union(*(own(e) for e in fresh)), encoding) + written(was, now, asked, pairs, doc.dxfversion, encoding)
    else:
        rest = []
        gone, added = Counter(r for _, _, r in _records(was)), Counter(r for _, _, r in _records(now))
        many = sum(len(asked.own(e)) for e in asked.new) + len(asked.touched) + len(job.get("layers", [])) + 1
        if sum((gone - added).values()) > len(asked.touched) + 1 or sum((added - gone).values()) > many:
            rest = ["more of the file changed than was asked for"]
        if renamed := asked.renamed:
            rest = [] if renamed else rest
    out["nothing_else"] = (rest, {"records": len(_records(now))})
    return out


# ---- a new drawing, read without the library that wrote it

SAME = 1e-6
UNITS = {"in": 1, "ft": 2, "mm": 4, "cm": 5, "m": 6}
PLACED = {"left": (0, 0), "center": (1, 0), "right": (2, 0), "middle_left": (0, 2), "middle_center": (1, 2), "middle_right": (2, 2)}
LOOKS = {6, 48, 60, 62, 370, 420, 430, 440}  # codes that give one thing another look than its layer's
SIGN = re.compile(r"%%(?:(\d{3})|([dcpuok%]))", re.I)


class Read:
    """A DXF file's layers, blocks and things, by its codes."""

    def __init__(self, data):
        self.units, self.layers, self.blocks, self.model, self.version = None, {}, {}, [], ""
        section, block, last, holder = None, None, None, None
        for _, pairs, _ in _records(data):
            kind, first = pairs[0][1].strip().decode("ascii", "replace"), {}
            body = [(c, v.decode("utf-8", "replace") if c in (1, 2, 3, 6, 7, 8) else v.strip().decode("utf-8", "replace")) for c, v in _loose(pairs)[1:]]
            for c, v in body:
                first.setdefault(c, v)
            if kind == "SECTION":
                section, block = first.get(2), None
                if section == "HEADER":
                    self.units = next((int(b[1]) for a, b in zip(body, body[1:]) if a == (9, "$INSUNITS")), None)
            elif section == "TABLES" and kind == "LAYER":
                self.layers[first[2].lower()] = (int(first.get(62, 7)), first.get(6, "").upper(), int(first.get(370, -3)), int(first.get(70, 0)) & 5)
            elif section == "BLOCKS" and kind == "BLOCK":
                block = self.blocks.setdefault(first[2].lower(), {"at": (float(first.get(10, 0)), float(first.get(20, 0))), "things": []})
            elif section == "BLOCKS" and kind == "ENDBLK":
                block = None
            elif section in ("BLOCKS", "ENTITIES") and kind != "ENDSEC":
                thing = {"kind": kind, "body": body, "first": first, "layer": first.get(8, "").lower(), "parts": []}
                into = self.model if section == "ENTITIES" and first.get(67, "0").strip() == "0" else block["things"] if block else []
                if kind == "ATTRIB" and last is not None:
                    last["parts"].append(thing)
                elif kind != "SEQEND":
                    into.append(thing)
                    last = thing if kind == "INSERT" else None


def _n(thing, code, default=0.0):
    return float(thing["first"].get(code, default))


def _at(thing, code=10):
    return _n(thing, code), _n(thing, code + 10)


def _close(a, b, by=1.0):
    return abs(a - b) <= SAME * max(1, abs(a), abs(b)) * by


def _spot(a, b):
    return _close(a[0], b[0]) and _close(a[1], b[1])


def _turn(a, b):
    """Are two angles the same but for full turns?"""
    return abs((a - b + 180) % 360 - 180) < 1e-6


def _tells(value):
    return SIGN.sub(lambda m: chr(int(m[1])) if m[1] else {"d": "°", "c": "Ø", "p": "±", "%": "%"}.get(m[2].lower(), ""), value)


def _text_is(t, said, at, high, align, turned):
    if _tells(t["first"].get(1, "")) != said:
        return f"says {_tells(t['first'].get(1, ''))!r}, not {said!r}"
    if not _close(_n(t, 40), high):
        return f"is {_n(t, 40):g} high, not {high:g}"
    if not _turn(_n(t, 50), turned):
        return f"is turned by {_n(t, 50):g}°, not {turned:g}°"
    if (int(_n(t, 72)), int(_n(t, 74 if t["kind"] in ("ATTRIB", "ATTDEF") else 73))) != PLACED[align]:
        return f"isn't aligned {align}"
    if _n(t, 71) or not _close(_n(t, 41, 1), 1) or _n(t, 51):
        return "is mirrored, slanted or stretched"
    for code in (10, 11) if align != "left" or 11 in t["first"] else (10,):  # both points: programs differ in which one they use
        if not _spot(_at(t, code), at):
            return f"stands at {_at(t, code)}, not {tuple(at)}"
    return None


def _outline(t):
    """[(x, y, bulge)] of an LWPOLYLINE."""
    out = []
    for c, v in t["body"]:
        if c == 10:
            out.append([float(v), 0.0, 0.0])
        elif c in (20, 42) and out:
            out[-1][1 if c == 20 else 2] = float(v)
    return out


def _hatch_is(t, f, metric):
    pattern = f.get("pattern", "SOLID")
    if t["first"].get(2) != pattern or int(_n(t, 70)) != (pattern == "SOLID"):
        return f"is filled with {t['first'].get(2)}, not {pattern}"
    if int(_n(t, 91)) != 1:
        return f"has {int(_n(t, 91))} outlines, not 1"
    k = next(i for i, (c, _) in enumerate(t["body"]) if c == 93)
    pts, n = [], int(t["body"][k][1])
    for c, v in t["body"][k:]:
        if c == 10 and len(pts) < n:
            pts.append([float(v), 0.0])
        elif c == 20 and pts and len(pts) <= n:
            pts[-1][1] = float(v)
        elif c in (97, 75):
            break
    if len(pts) != len(f["points"]) or not all(_spot(a, b) for a, b in zip(pts, f["points"])):
        return "has another outline"
    if pattern != "SOLID":
        if not _close(_n(t, 41), f.get("scale", 1)):
            return f"has its pattern at scale {_n(t, 41):g}, not {f.get('scale', 1):g}"
        known = {name.upper(): lines for name, lines in _patterns().items()}[pattern]
        size, body = f.get("scale", 1) * (1 if metric else 1 / 25.4), [(c, float(v)) for c, v in t["body"] if c in (53, 43, 44, 45, 46, 49)]
        rows = []
        for c, v in body:
            if c == 53:
                rows.append([v, [], []])
            elif rows:
                rows[-1][2 if c == 49 else 1].append(v)
        if len(rows) != len(known):
            return f"has {len(rows)} families of lines, and {pattern} has {len(known)}"
        for (angle, place, dashes), (a, base, off, items) in zip(rows, known):
            want, gaps = [v * size for v in (*base, *off)], [v * size for v in items]
            if not _turn(angle, a) or len(dashes) != len(gaps) or not all(abs(x - y) < 1e-4 * size for x, y in zip([*place, *dashes], [*want, *gaps])):
                return f"isn't {pattern} at scale {f.get('scale', 1):g}"
    return None


def _patterns():
    from ezdxf.tools.pattern import load
    return load(measurement=1, factor=1.0)


def _dimension_is(t, f, read):
    a, b, at, way = f["from"], f["to"], f["line_at"], f["direction"]
    turn = {"horizontal": 0.0, "vertical": 90.0}.get(way, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])))
    if not -90 < turn <= 90:  # as it is read: from below, or from the right
        turn += 180 if turn <= -90 else -180
    u = (math.cos(math.radians(turn)), math.sin(math.radians(turn)))
    v = (-u[1], u[0])
    along, across = (lambda p: p[0] * u[0] + p[1] * u[1]), (lambda p: p[0] * v[0] + p[1] * v[1])
    big = max(1.0, *(abs(c) for p in (a, b, at) for c in p))
    near = lambda x, y: abs(x - y) <= 1e-6 * big  # noqa: E731
    long, high, decimals = abs(along(b) - along(a)), f["text_height"], f.get("decimals", 0)
    if not any(_spot(_at(t, 13), p) and _spot(_at(t, 14), q) for p, q in ((a, b), (b, a))):
        return f"measures from {_at(t, 13)} to {_at(t, 14)}"
    if int(_n(t, 70)) & 7 not in (0, 1) or int(_n(t, 70)) & 7 == 0 and not _turn(2 * _n(t, 50), 2 * turn):
        return f"isn't {way}"
    if not near(across(_at(t)), across(at)) or not any(near(along(_at(t)), along(p)) for p in (a, b, at)):
        return "has its line in another place"
    if not near(_n(t, 42), long):
        return f"says it measured {_n(t, 42):g}, not {long:g}"
    if t["first"].get(1, "") not in ("", "<>"):
        return f"has a text of its own, {t['first'][1]!r}"
    drawn = read.blocks.get(t["first"].get(2, "").lower())
    if drawn is None:
        return "isn't drawn"
    said = [x for x in drawn["things"] if x["kind"] in ("TEXT", "MTEXT")]
    want = f"{long:.{decimals}f}"
    if len(said) != 1 or not re.fullmatch(r"-?[\d.]+", said[0]["first"].get(1, "")) or abs(float(said[0]["first"][1]) - long) > 0.5000001 * 10 ** -decimals or len(said[0]["first"][1].partition(".")[2]) != decimals:
        return f"shows {', '.join(repr(x['first'].get(1)) for x in said) or 'no number'}, not {want}"
    if not all(near(x, y) for x, y in zip(_at(t, 11), _at(said[0]))):
        return "has its number in two places"
    if not _close(_n(said[0], 40), high):
        return f"has a number {_n(said[0], 40):g} high, not {high:g}"
    if any(x["layer"] not in (("defpoints",) if x["kind"] == "POINT" else ("0", t["layer"])) for x in drawn["things"]):  # layer 0 in a block is the layer of what holds it
        return "has a part on another layer"
    return _strokes(drawn["things"], said[0], (a, b), across(at), high, turn, along, across, near)


def _strokes(things, number, points, row, high, turn, along, across, near):
    """What is wrong with the arrows, lines and the number's place of a dimension: it has these and nothing else."""
    (low, a), (top, b) = sorted((along(p), across(p)) for p in points)
    head, middle = 0.8 * high, (low + top) / 2
    if any((LOOKS & x["first"].keys()) - {62} or int(_n(x, 62, 256)) not in (0, 256) for x in things):
        return "has a part with a look of its own"
    arrows = sorted((x for x in things if x["kind"] == "INSERT"), key=lambda x: along(_at(x)))
    if len(arrows) != 2 or not all(near(along(_at(x)), e) and near(across(_at(x)), row) and all(_close(_n(x, c, 1), head) for c in (41, 42)) and x["first"].get(2, "").lower() == "_closedfilled" for x, e in zip(arrows, (low, top))):
        return "has other arrows than one at each end of its line"
    inside = _turn(_n(arrows[0], 50), turn + 180) and _turn(_n(arrows[1], 50), turn)
    if not inside and not (_turn(_n(arrows[0], 50), turn) and _turn(_n(arrows[1], 50), turn + 180)):
        return "has an arrow that points another way"
    want = [(low + head, top - head)] if inside else [(low - 2 * head, low - head), (top + head, top + 2 * head), (low, top)]
    rows, sides = [], []
    for x in things:
        if x["kind"] == "LINE":
            p, q = _at(x), _at(x, 11)
            if near(across(p), row) and near(across(q), row):
                rows.append(sorted((along(p), along(q))))
            else:
                sides.append((along(p), along(q), across(p), across(q)))
    if len(rows) != len(want) or not all(any(near(r[0], w[0]) and near(r[1], w[1]) for r in rows) for w in want):
        return "has another line between its arrows"
    asked = []
    for e, c in ((low, a), (top, b)):
        if not near(c, row):
            way = math.copysign(0.4 * high, row - c)
            asked.append((e, e, c + way, row + way))
    if len(sides) > 2 or not all(any(all(near(x, y) for x, y in zip(s, w)) for w in asked) for s in sides) or not all(any(all(near(x, y) for x, y in zip(s, w)) for s in sides) for w in asked):
        return "has other lines from what it measures"
    place, lean = _at(number), _n(number, 50)
    if not near(along(place), middle) or not 0.5 * high < across(place) - row < 2.5 * high or int(_n(number, 71)) != 5:
        return "has its number in another place"
    if not _turn(lean, turn):
        return "has its number turned another way"
    kinds = {x["kind"] for x in things} - {"INSERT", "LINE", "MTEXT", "TEXT", "POINT"}
    return f"has a {kinds.pop()} in it" if kinds else None


def _is(t, f, job, read):
    """What is wrong with one thing of the file, or None."""
    op = f["op"]
    kind = {"line": "LINE", "circle": "CIRCLE", "arc": "ARC", "polyline": "LWPOLYLINE", "text": "TEXT", "hatch": "HATCH", "dimension": "DIMENSION", "insert": "INSERT"}[op]
    if t["kind"] != kind:
        return f"is a {t['kind']}"
    if t["layer"] != f["layer"].lower():
        return f"is on layer {t['first'].get(8)}, not {f['layer']}"
    if op != "hatch" and (own := LOOKS & t["first"].keys()) and not (own == {62} and int(_n(t, 62)) == 256):
        return "has a look of its own"
    if op == "hatch" and int(_n(t, 62, 256)) != 256:
        return "has a colour of its own"
    if any(c == 210 and float(v) for c, v in t["body"]) or any(c in (30, 31, 38, 39) and float(v) for c, v in t["body"]):
        return "isn't flat"
    if op == "line":
        return None if _spot(_at(t), f["from"]) and _spot(_at(t, 11), f["to"]) else f"runs from {_at(t)} to {_at(t, 11)}"
    if op in ("circle", "arc"):
        if not _spot(_at(t), f["center"]) or not _close(_n(t, 40), f["radius"]):
            return f"has radius {_n(t, 40):g} round {_at(t)}"
        if op == "arc" and not (_turn(_n(t, 50), f["from_deg"]) and _turn(_n(t, 51), f["to_deg"])):
            return f"goes from {_n(t, 50):g}° to {_n(t, 51):g}°"
        return None
    if op == "polyline":
        pts = _outline(t)
        same = len(pts) == len(f["points"]) and all(_spot(p, q) and abs(p[2] - (q[2] if len(q) > 2 else 0)) < 1e-9 for p, q in zip(pts, f["points"]))
        if not same or any(c in (40, 41, 43) and float(v) for c, v in t["body"]):
            return "has other points, bends or widths"
        return None if bool(int(_n(t, 70)) & 1) == f.get("closed", False) else "is open" if f.get("closed") else "is closed"
    if op == "text":
        return _text_is(t, f["text"], f["at"], f["height"], f.get("align", "left"), f.get("rotate_deg", 0))
    if op == "hatch":
        return _hatch_is(t, f, job["units"] in ("mm", "cm", "m"))
    if op == "dimension":
        return _dimension_is(t, f, read)
    block, size, turn = next(b for b in job["blocks"] if b["name"].lower() == f["block"].lower()), f.get("scale", 1), math.radians(f.get("rotate_deg", 0))
    if t["first"].get(2, "").lower() != f["block"].lower():
        return f"is of block {t['first'].get(2)!r}, not {f['block']!r}"
    if not _spot(_at(t), f["at"]) or not all(_close(_n(t, c, 1), size) for c in (41, 42, 43)) or not _turn(_n(t, 50), f.get("rotate_deg", 0)) or {44, 45, 70, 71} & t["first"].keys():
        return "has another place, size or angle"
    asked = block.get("attributes", [])
    if len(t["parts"]) != len(asked):
        return f"has {len(t['parts'])} attributes, not {len(asked)}"
    for p, a in zip(t["parts"], asked):
        x, y = a["at"][0] * size, a["at"][1] * size
        place = (f["at"][0] + x * math.cos(turn) - y * math.sin(turn), f["at"][1] + x * math.sin(turn) + y * math.cos(turn))
        if p["first"].get(2) != a["tag"] or p["layer"] != (f["layer"] if a.get("layer", "0") == "0" else a["layer"]).lower() or int(_n(p, 70)):
            return f"has attribute {p['first'].get(2)!r} on layer {p['first'].get(8)}, where {a['tag']!r} should be"
        if why := _text_is(p, f.get("attributes", {}).get(a["tag"], a.get("text", "")), place, a["height"] * size, "left", f.get("rotate_deg", 0)):
            return f"attribute {a['tag']} {why}"
    return None


def made(data, job):
    """{check: (problems, more)} of a new drawing's file."""
    try:
        read = Read(data)
        _, auditor = load(data)
    except (ezdxf.DXFError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        return {"opens": ([f"the file can't be read: {type(exc).__name__}: {str(exc)[:200]}"], {})}
    out = {"opens": ([f"the file has an error: {e.message}" for e in auditor.errors], {})}
    wrong = [] if read.units == UNITS[job["units"]] else [f"$INSUNITS is {read.units}, which isn't {job['units']}"]
    want = {x["name"].lower(): (x.get("color", 7), x.get("linetype", "CONTINUOUS"), round(x["lineweight_mm"] * 100) if "lineweight_mm" in x else -3, 0) for x in job.get("layers", [])}
    for name in (want.keys() | read.layers.keys()) - {"0", "defpoints"}:
        if read.layers.get(name) != want.get(name):
            wrong.append(f"layer {name} is {read.layers.get(name) or 'missing'}, not {want.get(name) or 'asked for'}")
    out["layers"] = (wrong, {"layers": len(want)})

    def compare(things, asked, where):
        out = [f"{where}there are {len(things)} things, not {len(asked)}"] if len(things) != len(asked) else []
        for t, f in zip(things, asked):
            try:
                why = _is(t, f, job, read)
            except (ValueError, KeyError, IndexError, StopIteration) as exc:
                why = f"can't be read: {type(exc).__name__}: {exc}"
            if why:
                out.append(f"{where}{f.get('id', f['op'])} {why}")
        return out
    out["drawn"] = (compare(read.model, job["features"], ""), {"things": len(read.model)})
    wrong = []
    for b in job.get("blocks", []):
        got = read.blocks.get(b["name"].lower())
        if got is None or got["at"] != (0, 0):
            wrong.append(f"block {b['name']} " + ("is missing" if got is None else f"has its base at {got['at']}"))
            continue
        wrong += compare([t for t in got["things"] if t["kind"] != "ATTDEF"], b["features"], f"block {b['name']}: ")
        defs, asked = [t for t in got["things"] if t["kind"] == "ATTDEF"], b.get("attributes", [])
        if [t["first"].get(2) for t in defs] != [a["tag"] for a in asked]:
            wrong.append(f"block {b['name']} has other attributes")
            continue
        wrong += [f"block {b['name']}: attribute {a['tag']} {why}" for t, a in zip(defs, asked)
                  if (why := _text_is(t, a.get("text", ""), a["at"], a["height"], "left", 0) or (None if t["layer"] == a.get("layer", "0").lower() else f"is on layer {t['layer']}"))]
    other = [n for n in read.blocks if not n.startswith(("*", "_")) and n not in {b["name"].lower() for b in job.get("blocks", [])}]
    out["blocks"] = (wrong + [f"nobody asked for block {n}" for n in other], {"blocks": len(job.get("blocks", []))})
    return out
