"""Changes a DXF file that some program made, in its own text: the lines a change is about are written anew and every other byte stays. No DXF library, since one
would write the whole file its own way and leave out what it doesn't know. sidecar/draftcheck.py makes the same changes with a library and compares."""
import math
import re

WIDE = ("TEXT", "ATTRIB", "ATTDEF")
MOVES = {"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "TEXT", "MTEXT", "INSERT", "HATCH", "DIMENSION", "POINT", "SOLID", "TRACE", "LEADER"}
CODEPAGES = {"ANSI_932": "cp932", "ANSI_936": "gbk", "ANSI_949": "cp949", "ANSI_950": "cp950", "ANSI_874": "cp874", **{f"ANSI_{n}": f"cp{n}" for n in range(1250, 1259)}}
POINTERS = {*range(320, 370), 390, 480, 1005}  # codes whose value is a handle of something else
WEIGHT = {0.05: 5, 0.09: 9, 0.13: 13, 0.15: 15, 0.18: 18, 0.2: 20, 0.25: 25, 0.3: 30, 0.35: 35, 0.4: 40, 0.5: 50, 0.53: 53, 0.6: 60, 0.7: 70, 0.8: 80, 0.9: 90, 1.0: 100, 1.4: 140, 2.0: 200}
ALIGN = {"left": (0, 0), "center": (1, 0), "right": (2, 0), "middle_left": (0, 2), "middle_center": (1, 2), "middle_right": (2, 2)}


class EditError(ValueError):
    pass


class Pair:
    __slots__ = ("code", "value", "raw")

    def __init__(self, code, value, raw):
        self.code, self.value, self.raw = code, value, raw  # value: the second line as it is, without its line end


class Record(list):
    """The pairs from one code 0 to the next."""

    @property
    def kind(self):
        return self[0].value.strip().decode("ascii", "replace").upper()

    def body(self):
        """Its own pairs: not those in {groups} other programs keep there, not embedded objects, not extended data."""
        inside = False
        for p in self:
            if p.code == 102:
                inside = p.value.strip().startswith(b"{")
            elif p.code == 101 or p.code >= 1000:
                return
            elif not inside:
                yield p

    def find(self, code):
        return next((p for p in self.body() if p.code == code), None)

    def number(self, code, other=0.0):
        p = self.find(code)
        return other if p is None else float(p.value)


class Turn:
    """Turns by an angle about a point, then moves."""

    def __init__(self, by=(0, 0), about=(0, 0), angle=0.0):
        self.by, self.about, self.angle = by, about, angle
        quarter = angle / 90
        self.c, self.s = [(1, 0), (0, 1), (-1, 0), (0, -1)][int(quarter) % 4] if quarter == int(quarter) else (math.cos(math.radians(angle)), math.sin(math.radians(angle)))

    def vector(self, x, y):
        return (x * self.c - y * self.s, x * self.s + y * self.c) if self.angle else (x, y)

    def point(self, x, y):
        if self.angle:
            x, y = self.vector(x - self.about[0], y - self.about[1])
            x, y = x + self.about[0], y + self.about[1]
        return x + self.by[0], y + self.by[1]

    def mirrored(self):
        """The same, for things drawn on the back of the sheet (extrusion 0, 0, -1), whose x runs the other way."""
        return Turn((-self.by[0], self.by[1]), (-self.about[0], self.about[1]), -self.angle)


def _number(v):
    text = format(v + 0.0, ".16g")
    return text if any(c in text for c in ".en") else text + ".0"


# ---- text

def _plain(value):
    """What a TEXT says, with its %% signs worked out."""
    return "".join(s or "" for _, s in _signs(value))


def _signs(text):
    """A TEXT in pieces, as _tokens gives them."""
    show = lambda m: chr(int(m[3])) if m[3] else {"d": "°", "c": "Ø", "p": "±", "%": "%"}.get(m[2].lower())  # noqa: E731
    return [(m[0], show(m) if m[1] else m[0]) for m in re.finditer(r"(%%(?:([dcpuok%])|(\d{3})))|.", text, re.I | re.S)]


def _tokens(text):
    """MTEXT in pieces: [(as it is written, what it shows or None for formatting)]."""
    out, i = [], 0
    while i < len(text):
        c, n = text[i], text[i + 1:i + 2]
        if c == "\\" and n in "\\{}" and n:
            out.append((text[i:i + 2], n))
        elif c == "\\" and n == "~":
            out.append((text[i:i + 2], " "))
        elif c == "\\" and n in ("P", "X", "N"):
            out.append((text[i:i + 2], None if n == "X" else "\n"))
        elif c == "\\" and n == "S" and (m := re.match(r"\\S((?:\\.|[^;])*);", text[i:])):
            out.append((m[0], ("stack", re.sub(r"\\(.)", r"\1", re.sub(r"[\^#]", "/", m[1])))))
        elif c == "\\" and n in "fFHWQTACcp" and n and (m := re.match(r"\\[fFHWQTACcp][^;]*;", text[i:])):
            out.append((m[0], None))
        elif c == "\\" and n in "LlOoKk" and n:
            out.append((text[i:i + 2], None))
        elif c in "{}":
            out.append((c, None))
        else:
            out.append((c, c))
        i += len(out[-1][0])
    return out


def _shown(text):
    return "".join(s[1] if isinstance(s, tuple) else s or "" for _, s in _tokens(text))


def _fits(pattern, said):
    squeeze = lambda t: " ".join(t.split()).lower()  # noqa: E731
    return re.fullmatch(".*".join(re.escape(p) for p in squeeze(pattern).split("*")), squeeze(said), re.S) is not None


def _swap(tokens, find, new):
    """A text with some of its words replaced, and how many; new is written the way the file does. Formatting stays where it is."""
    shown, owner = "", []
    for k, (_, s) in enumerate(tokens):
        s = s[1] if isinstance(s, tuple) else s
        shown += s or ""
        owner += [k] * len(s or "")
    out, done, at, n = "", 0, shown.find(find), 0
    while at >= 0:
        ks = owner[at:at + len(find)]
        if ks != list(range(ks[0], ks[0] + len(ks))) or any(isinstance(tokens[k][1], tuple) for k in ks):
            raise EditError(f"formatting changes inside {find!r}; replace the pieces before and after it one by one")
        out += "".join(t for t, _ in tokens[done:ks[0]]) + new
        done, n, at = ks[-1] + 1, n + 1, shown.find(find, at + len(find))
    return out + "".join(t for t, _ in tokens[done:]), n


# ---- the file

class Drawing:
    def __init__(self, data):
        if data.startswith(b"AutoCAD Binary DXF"):
            raise EditError("this is a binary DXF; save it as a text (ASCII) DXF")
        if re.match(rb"AC10\d\d", data):
            raise EditError("this is a DWG file; save it as DXF")
        self.head = b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b""
        lines = data[len(self.head):].split(b"\n")
        self.end = b"\r" if lines[0].endswith(b"\r") else b""
        self.records, self.before, self.tail, i = [], [], b"", 0
        while i + 1 < len(lines):
            try:
                code = int(lines[i])
            except ValueError:
                raise EditError(f"this is no DXF file: line {i + 1} should be a group code") from None
            pair = Pair(code, lines[i + 1].removesuffix(b"\r"), lines[i] + b"\n" + lines[i + 1])
            if code == 0:
                self.records.append(Record())
            (self.records[-1] if self.records else self.before).append(pair)
            i += 2
            if code == 0 and pair.value.strip() == b"EOF":
                break
        if not self.records or self.records[-1].kind != "EOF":
            raise EditError("this is no whole DXF file: its end (EOF) is missing")
        self.tail = b"\n".join(lines[i:])
        self.more = i < len(lines)
        self.pad = 3 if re.match(rb"  0", self.records[0][0].raw) else 0
        self._sections()
        head = self.sections["HEADER"][0] if "HEADER" in self.sections else Record()
        self.header = {p.value.strip().decode("ascii", "replace"): q for p, q in zip(head, head[1:]) if p.code == 9}
        version = self.header.get("$ACADVER")
        self.version = version.value.strip().decode("ascii", "replace") if version else "AC1009"
        page = self.header.get("$DWGCODEPAGE")
        page = page.value.strip().decode("ascii", "replace").upper() if page else "ANSI_1252"
        self.encoding = "utf-8" if self.version >= "AC1021" else CODEPAGES.get(page)
        if self.encoding is None:
            raise EditError(f"its text is in {page}, which can't be read here")
        used = [int(p.value, 16) for r in self.records for p in r if p.code in (5, 105) and re.fullmatch(rb"\s*[0-9A-Fa-f]+\s*", p.value)]
        self.handles = bool(used) and any(r.find(5) for r in self.sections.get("ENTITIES", []) or self.records)
        seed = self.header.get("$HANDSEED")
        self.next = max([int(seed.value, 16) if seed else 1, *(u + 1 for u in used)])
        self.added = 0

    def _sections(self):
        self.sections, name = {}, None
        for r in self.records:
            if r.kind == "SECTION":
                name = r[1].value.strip().decode("ascii", "replace").upper()
                self.sections[name] = [r]
            elif r.kind == "ENDSEC":
                name = None
            elif name:
                self.sections[name].append(r)
        if "ENTITIES" not in self.sections:
            raise EditError("this DXF has no ENTITIES section")

    def bytes(self):
        if self.added:
            seed = self.header.get("$HANDSEED")
            if seed:
                self.put(seed, f"{self.next:X}")
        out = b"\n".join(p.raw for p in [*self.before, *(p for r in self.records for p in r)])
        return self.head + out + (b"\n" + self.tail if self.more else b"")

    # -- values
    def say(self, pair):
        text = pair.value.decode(self.encoding, "surrogateescape")
        text = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), text)
        return text.replace("^ ", "^")

    def write(self, text):
        out = b""
        for c in text.replace("^", "^ "):
            try:
                out += c.encode(self.encoding, "surrogateescape")
            except UnicodeEncodeError:
                units = c.encode("utf-16-be")
                out += b"".join(b"\\U+%04X" % int.from_bytes(units[k:k + 2], "big") for k in range(0, len(units), 2))
        return out

    def put(self, pair, value):
        """Another value for a pair; a number keeps its text when it stays the same."""
        value = _number(value) if isinstance(value, float) else value
        pair.value = value if isinstance(value, bytes) else self.write(str(value))
        pair.raw = pair.raw.split(b"\n")[0] + b"\n" + pair.value + self.end

    def new(self, code, value):
        p = Pair(code, b"", str(code).rjust(self.pad).encode() + self.end + b"\n")
        self.put(p, value)
        return p

    def handle(self):
        self.next, self.added = self.next + 1, self.added + 1
        return f"{self.next - 1:X}"

    # -- places
    def layer_of(self, record):
        p = record.find(8)
        return self.say(p).strip() if p else "0"

    def table(self, name):
        inside, out = False, []
        for r in self.sections.get("TABLES", []):
            if r.kind == "TABLE":
                inside = (p := r.find(2)) is not None and p.value.strip().upper() == name.encode()
            elif r.kind == name and inside:
                out.append(r)
        return out

    def layer(self, name):
        return next((r for r in self.table("LAYER") if (p := r.find(2)) and self.say(p).strip().lower() == name.lower()), None)

    def block(self, name):
        """[BLOCK record, ..., ENDBLK] of a block, or None."""
        records = self.sections.get("BLOCKS", [])
        for i, r in enumerate(records):
            if r.kind == "BLOCK" and (p := r.find(2)) and self.say(p).strip().lower() == name.lower():
                return records[i:next(j for j in range(i, len(records)) if records[j].kind == "ENDBLK") + 1]
        return None

    @staticmethod
    def things(records):
        """Records put together: a polyline with its points, an insert with its attributes."""
        out = []
        for r in records:
            if r.kind in ("VERTEX", "ATTRIB", "SEQEND") and out:
                out[-1].append(r)
            else:
                out.append([r])
        return out

    def drawn(self, space):
        own = self.things(self.sections["ENTITIES"][1:])
        if space == "model":
            return [t for t in own if t[0].number(67) != 1]
        out, block = [t for t in own if t[0].number(67) == 1], None
        for r in self.sections.get("BLOCKS", [])[1:]:
            if r.kind == "BLOCK":
                name = self.say(r.find(2)).strip().upper() if r.find(2) else ""
                block = [] if name.startswith(("*PAPER_SPACE", "$PAPER_SPACE")) else None
            elif r.kind == "ENDBLK":
                out += self.things(block or [])
                block = None
            elif block is not None:
                block.append(r)
        return out


# ---- choosing

def _bulged(points, bulges, closed):
    """The points of an outline, and those where its arcs reach furthest."""
    out = list(points)
    for (x0, y0), (x1, y1), b in zip(points, points[1:] + (points[:1] if closed else []), bulges):
        if b:
            turn = 4 * math.atan(b)
            mx, my, k = (x0 + x1) / 2, (y0 + y1) / 2, 1 / math.tan(turn / 2) / 2
            cx, cy = mx - (y1 - y0) * k, my + (x1 - x0) * k
            start = math.atan2(y0 - cy, x0 - cx)
            out += _arc(cx, cy, math.hypot(x0 - cx, y0 - cy), *((start, start + turn) if turn > 0 else (start + turn, start)))[2:]
    return out


def _arc(x, y, r, a, b):
    """The ends of an arc (radians, anticlockwise), and where it reaches furthest."""
    while b <= a + 1e-12:
        b += 2 * math.pi
    quarter = math.pi / 2
    return [(x + r * math.cos(t), y + r * math.sin(t)) for t in (a, b, *(k * quarter for k in range(math.ceil(a / quarter), math.floor(b / quarter) + 1)))]


def _back(record):
    """Is it drawn on the back (extrusion 0, 0, -1)? None when it is tilted."""
    x, y, z = record.number(210), record.number(220), record.number(230, 1.0)
    return (z < 0) if abs(x) < 1e-9 and abs(y) < 1e-9 else None


def _spots(d, thing):
    """The points that have to be in a window for the whole thing to be in it; texts, blocks and dimensions count by the points they are placed by."""
    r, kind = thing[0], thing[0].kind
    xs = lambda code, rec=r: [(float(p.value), float(q.value)) for p, q in _coords(rec, (code,))]  # noqa: E731
    n = r.number
    if kind in ("LINE", "ELLIPSE", "POINT", "MTEXT", "INSERT", "SOLID", "TRACE", "LEADER", "CIRCLE", "ARC", "SPLINE", "LWPOLYLINE"):
        pts = xs(10)
        if kind == "LINE":
            pts += xs(11)
        elif kind == "SPLINE":
            pts = pts or xs(11)
        elif kind in ("SOLID", "TRACE"):
            pts += xs(11) + xs(12) + xs(13)
        elif kind == "CIRCLE":
            pts = [(n(10) + dx * n(40), n(20) + dy * n(40)) for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1))]
        elif kind == "ARC":
            pts = _arc(n(10), n(20), n(40), math.radians(n(50)), math.radians(n(51)))
        elif kind == "ELLIPSE":
            a, b = (n(11), n(21)), (-n(21) * n(40), n(11) * n(40))
            t0, t1 = n(41), n(42, 2 * math.pi)
            t1 += 2 * math.pi if t1 <= t0 else 0
            ts = [t0, t1] + [t + k * math.pi for t in (math.atan2(b[0], a[0]), math.atan2(b[1], a[1])) for k in range(-4, 5) if t0 < t + k * math.pi < t1]
            pts = [(n(10) + a[0] * math.cos(t) + b[0] * math.sin(t), n(20) + a[1] * math.cos(t) + b[1] * math.sin(t)) for t in ts]
        elif kind == "LWPOLYLINE":
            bulges = []
            for p in r.body():
                if p.code == 10:
                    bulges.append(0.0)
                elif p.code == 42 and bulges:
                    bulges[-1] = float(p.value)
            pts = _bulged(pts, bulges, int(n(70)) & 1)
        world = kind in ("LINE", "ELLIPSE", "POINT", "MTEXT", "LEADER", "SPLINE")
    elif kind == "POLYLINE":
        vs = [v for v in thing[1:] if v.kind == "VERTEX"]
        pts, world = _bulged([(v.number(10), v.number(20)) for v in vs], [v.number(42) for v in vs], int(n(70)) & 1), int(n(70)) & 8
    elif kind == "TEXT":
        pts, world = xs(11) if (n(72) or n(73)) and r.find(11) else xs(10), False
    elif kind == "DIMENSION":
        pts, world = xs(10) + xs(13) + xs(14), True
    elif kind == "HATCH":
        pts, world = [], False
        for path in _paths(r)[0]:
            for part in path["parts"]:
                pts += _part_spots(part)
    else:
        return None
    return pts if world or not _back(r) else [(-x, y) for x, y in pts]


def _coords(record, codes):
    body = list(record.body())
    out = []
    for i, p in enumerate(body):
        if p.code in codes:
            if i + 1 == len(body) or body[i + 1].code != p.code + 10:
                raise EditError(f"a {record.kind} has an x without its y")
            out.append((p, body[i + 1]))
    return out


def _paths(record):
    """A hatch's boundary in pieces, and the pairs behind it: ([{"flag", "parts": [{"kind", "at", "along", ...}], "count", "sources"}], the rest)."""
    body = list(record.body())
    i = next((k for k, p in enumerate(body) if p.code == 91), None)
    if i is None:
        raise EditError("a HATCH has no boundary")
    total, i, paths = int(body[i].value), i + 1, []

    def take(code):
        nonlocal i
        if i < len(body) and body[i].code == code:
            i += 1
            return body[i - 1]
        return None

    def need(code):
        p = take(code)
        if p is None:
            raise EditError(f"a HATCH's boundary can't be read: code {code} is missing")
        return p
    for _ in range(total):
        flag, parts = int(need(92).value), []
        if flag & 2:
            bent, closed = need(72), need(73)
            pts, bulges = [], []
            for _ in range(int(need(93).value)):
                pts.append((need(10), need(20)))
                b = take(42)
                bulges.append(float(b.value) if b else 0.0)
            parts.append({"kind": "polyline", "at": pts, "bulges": bulges, "closed": int(closed.value), "bent": int(bent.value)})
        else:
            for _ in range(int(need(93).value)):
                kind = int(need(72).value)
                if kind == 1:
                    parts.append({"kind": "line", "at": [(need(10), need(20)), (need(11), need(21))]})
                elif kind == 2:
                    parts.append({"kind": "arc", "at": [(need(10), need(20))], "radius": need(40), "angles": (need(50), need(51)), "ccw": need(73)})
                elif kind == 3:
                    parts.append({"kind": "ellipse", "at": [(need(10), need(20))], "along": [(need(11), need(21))], "ratio": need(40), "angles": (need(50), need(51)), "ccw": need(73)})
                elif kind == 4:
                    need(94), need(73), need(74)
                    knots, n = int(need(95).value), int(need(96).value)
                    for _ in range(knots):
                        need(40)
                    pts = []
                    for _ in range(n):
                        pts.append((need(10), need(20)))
                        take(42)
                    fits, along = take(97) if record_fits(body, i) else None, []
                    for _ in range(int(fits.value) if fits else 0):
                        pts.append((need(11), need(21)))
                    for code in (12, 13):
                        if i < len(body) and body[i].code == code:
                            along.append((need(code), need(code + 10)))
                    parts.append({"kind": "spline", "at": pts, "along": along})
                else:
                    raise EditError(f"a HATCH has an edge of an unknown kind {kind}")
        count = take(97)
        sources = [need(330) for _ in range(int(count.value) if count else 0)]
        paths.append({"flag": flag, "parts": parts, "count": count, "sources": sources})
    return paths, body[i:]


def record_fits(body, i):
    """Is the 97 here a spline's number of fit points? The path's own count of sources, or another edge, comes after it then."""
    if body[i].code != 97:
        return False
    n = int(body[i].value)
    after = body[i + 1].code if i + 1 < len(body) else None
    return after == 11 if n else after in (72, 97, 12, 13)


def _part_spots(part):
    at = [(float(x.value), float(y.value)) for x, y in part["at"]]
    if part["kind"] == "polyline":
        return _bulged(at, part["bulges"], part["closed"])
    if part["kind"] == "arc":
        a, b = (math.radians(float(v.value)) for v in part["angles"])
        a, b = (a, b) if int(part["ccw"].value) else (-b, -a)
        return _arc(*at[0], float(part["radius"].value), a, b)
    if part["kind"] == "ellipse":
        (ax, ay), k = (float(v.value) for v in part["along"][0]), float(part["ratio"].value)
        return [(at[0][0] + s * math.hypot(ax, ay * k), at[0][1] + t * math.hypot(ay, ax * k)) for s, t in ((1, 0), (0, 1), (-1, 0), (0, -1))]
    return at


def choose(d, select):
    """The things of a drawing that fit everything a choice says."""
    many = lambda v: v if isinstance(v, list) else [v]  # noqa: E731
    out = []
    for t in d.drawn(select.get("space", "model")):
        r = t[0]
        if r.kind == "VIEWPORT":
            continue
        if "layer" in select and d.layer_of(r).lower() not in [n.lower() for n in many(select["layer"])]:
            continue
        if "type" in select and r.kind not in many(select["type"]):
            continue
        if "handle" in select and not ((h := r.find(5)) and int(h.value, 16) in [int(v, 16) for v in many(select["handle"])]):
            continue
        if "block" in select and not (r.kind == "INSERT" and (b := r.find(2)) and d.say(b).strip().lower() == select["block"].lower()):
            continue
        if "text" in select and not (r.kind in ("TEXT", "MTEXT") and _fits(select["text"], _plain(d.say(r.find(1))) if r.kind == "TEXT" else _shown(_long(d, r)))):
            continue
        if "window" in select:
            x0, y0, x1, y1 = select["window"]
            spots, e = _spots(d, t), 1e-9 * max(map(abs, select["window"]))
            if not spots or not all(x0 - e <= x <= x1 + e and y0 - e <= y <= y1 + e for x, y in spots):
                continue
        out.append(t)
    return out


def _long(d, r):
    """The text of an MTEXT, which is cut into pieces of 250."""
    return "".join(d.say(p) for p in r.body() if p.code in (1, 3))


# ---- changing

def _place(d, r, turn, points=(), vectors=(), angles=(), missing=None):
    """Turns and moves the pairs of a record. missing: the angle to add when there is none."""
    for codes, way in ((points, turn.point), (vectors, turn.vector)):
        for x, y in _coords(r, codes):
            _put_xy(d, x, y, *way(float(x.value), float(y.value)))
    if turn.angle:
        for p in [p for p in r.body() if p.code in angles]:
            d.put(p, (float(p.value) + turn.angle) % 360)
        if missing and not r.find(missing):
            after = max(i for i, p in enumerate(r) if p in list(r.body()) and p.code in (30, 20, 40, 1, 43))
            r.insert(after + 1, d.new(missing, turn.angle % 360))


def _put_xy(d, x, y, a, b):
    for p, v in ((x, a), (y, b)):
        if float(p.value) != v:
            d.put(p, float(v))


def _extended(d, r, turn):
    """Places and directions that other programs keep with a thing (1011: a place that goes along, 1012 and 1013: directions)."""
    for i, p in enumerate(r):
        if p.code in (1011, 1012, 1013) and i + 1 < len(r) and r[i + 1].code == p.code + 10:
            _put_xy(d, p, r[i + 1], *(turn.point if p.code == 1011 else turn.vector)(float(p.value), float(r[i + 1].value)))


def _transform(d, thing, turn):
    r, kind = thing[0], thing[0].kind
    if kind not in MOVES:
        raise EditError(f"a {kind} can't be moved or turned here")
    world = kind in ("LINE", "ELLIPSE", "POINT", "MTEXT", "LEADER", "SPLINE", "DIMENSION") or (kind == "POLYLINE" and int(r.number(70)) & 8)
    back = _back(r)
    if back is None and not world:
        raise EditError(f"a {kind} is tilted out of the drawing's plane")
    own = turn.mirrored() if back and not world else turn
    if kind == "POLYLINE":
        if int(r.number(70)) & (16 | 64):
            raise EditError("a POLYLINE is a 3D mesh")
        for v in thing[1:]:
            if v.kind == "VERTEX":
                _place(d, v, own, (10,), angles=(50,))
    elif kind == "HATCH":
        _hatch(d, r, own)
    elif kind == "DIMENSION":
        _dimension(d, r, turn)
    elif kind == "LEADER":
        if turn.angle:
            raise EditError("a LEADER can only be moved, not turned")
        _place(d, r, turn, (10,))
    elif kind == "MTEXT":
        _place(d, r, turn, (10,), (11,), missing=None if r.find(11) else None)
        if turn.angle and not r.find(11):
            _place(d, r, turn.mirrored() if back else turn, angles=(50,), missing=50)
        elif turn.angle:
            _place(d, r, turn, angles=(50,))
    else:
        points, vectors, angles, missing = {"LINE": ((10, 11), (), (), None), "POINT": ((10,), (), (), None), "CIRCLE": ((10,), (), (), None), "ARC": ((10,), (), (50, 51), None), "ELLIPSE": ((10,), (11,), (), None),
                                            "SPLINE": ((10, 11), (12, 13), (), None), "TEXT": ((10, 11), (), (50,), 50), "INSERT": ((10,), (), (50,), 50), "SOLID": ((10, 11, 12, 13), (), (), None),
                                            "TRACE": ((10, 11, 12, 13), (), (), None), "LWPOLYLINE": ((10,), (), (), None)}[kind]
        _place(d, r, own, points, vectors, angles, missing)
        for a in thing[1:]:
            if a.kind == "ATTRIB":
                side = _back(a)
                if side is None:
                    raise EditError("an attribute is tilted out of the drawing's plane")
                if any(p.code == 101 for p in a):
                    raise EditError("an attribute with several lines can't be moved here")
                _place(d, a, turn.mirrored() if side else turn, (10, 11), angles=(50,), missing=50)
    for x in thing:
        _extended(d, x, turn)


def _hatch(d, r, turn):
    paths, rest = _paths(r)
    for part in (part for path in paths for part in path["parts"]):
        for x, y in part["at"]:
            _put_xy(d, x, y, *turn.point(float(x.value), float(y.value)))
        for x, y in part.get("along", ()):
            _put_xy(d, x, y, *turn.vector(float(x.value), float(y.value)))
        if part["kind"] == "arc" and turn.angle:
            for p in part["angles"]:
                d.put(p, float(p.value) + (turn.angle if int(part["ccw"].value) else -turn.angle))
    seeds = False
    for p, q in zip(rest, rest[1:]):
        if p.code == 98:
            seeds = True
        elif seeds and (p.code, q.code) == (10, 20):
            _put_xy(d, p, q, *turn.point(float(p.value), float(q.value)))
        elif not seeds and (p.code, q.code) == (43, 44):
            _put_xy(d, p, q, *turn.point(float(p.value), float(q.value)))
        elif not seeds and (p.code, q.code) == (45, 46):
            _put_xy(d, p, q, *turn.vector(float(p.value), float(q.value)))
    if turn.angle:
        for p in rest:
            if p.code in (52, 53):
                d.put(p, (float(p.value) + turn.angle) % 360)
            elif p.code == 460:
                d.put(p, float(p.value) + math.radians(turn.angle))


def _dimension(d, r, turn):
    if turn.angle:
        raise EditError("a dimension can only be moved, not turned")
    name = r.find(2)
    block = d.block(d.say(name).strip()) if name else None
    if block:
        users = [x for x in d.records if x.kind in ("DIMENSION", "INSERT", "ARC_DIMENSION") and (p := x.find(2)) and d.say(p).strip().lower() == d.say(name).strip().lower()]
        if len(users) > 1:
            raise EditError("a dimension shares its picture with another one")
        for t in d.things(block[1:-1]):
            _transform(d, t, turn)
    back = _back(r)
    if back is None:
        raise EditError("a dimension is tilted out of the drawing's plane")
    _place(d, r, turn, (10, 13, 14, 15))
    _place(d, r, turn.mirrored() if back else turn, (11, 16))


def _bare(r):
    """A record without what ties it to other things: reactors and its extension dictionary."""
    out, inside = Record(), False
    for p in r:
        if p.code == 102:
            opening = p.value.strip()
            if opening in (b"{ACAD_REACTORS", b"{ACAD_XDICTIONARY"):
                inside = True
                continue
            if inside and opening == b"}":
                inside = False
                continue
        if not inside:
            out.append(Pair(p.code, p.value, p.raw))
    return out


def _unfollow(d, r):
    """A hatch that follows no outline any more."""
    for path in _paths(r)[0]:
        if path["count"]:
            d.put(path["count"], "0")
        gone = {id(p) for p in path["sources"]}
        r[:] = [p for p in r if id(p) not in gone]
    p = r.find(71)
    if p:
        d.put(p, "0")


def _copy(d, thing):
    if thing[0].kind == "DIMENSION":
        raise EditError("a dimension can't be copied here")
    if thing[0].kind == "LEADER" and thing[0].find(340):
        raise EditError("a LEADER with a text of its own can't be copied here")
    if thing[0].kind not in MOVES:
        raise EditError(f"a {thing[0].kind} can't be copied here")
    new = [_bare(r) for r in thing]
    if new[0].kind == "HATCH":
        _unfollow(d, new[0])
    if d.handles:
        old = {r.find(5).value.strip().upper(): d.handle() for r in new if r.find(5)}
        for r in new:
            for p in r.body():
                if p.code in (5, 330) and p.value.strip().upper() in old:
                    d.put(p, old[p.value.strip().upper()])
            for p in r:
                if p.code == -2 or p.code == 1005 and p.value.strip().upper() in old:
                    d.put(p, old[p.value.strip().upper()])
    return new


def _append(d, thing, beside=None):
    """Puts new records at the end of the drawing, or behind others."""
    if beside is None:
        start = next(i for i, r in enumerate(d.records) if r is d.sections["ENTITIES"][0])
        at = next(i for i in range(start, len(d.records)) if d.records[i].kind == "ENDSEC")
    else:
        at = next(i for i, r in enumerate(d.records) if r is beside) + 1
    d.records[at:at] = thing
    d._sections()


def _key(value):
    v = value.strip()
    return int(v, 16) if re.fullmatch(rb"[0-9A-Fa-f]{1,16}", v) else None


def _delete(d, things):
    gone = {id(r) for t in things for r in t}
    dead = {_key(p.value) for t in things for r in t if (p := r.find(5))} - {None, 0}
    objects = d.sections.get("OBJECTS", [])[1:]
    while dead:  # what belonged to them goes too: dictionaries, and links of dimensions to them
        more = [r for r in objects if id(r) not in gone and ((o := r.find(330)) is not None and r.kind != "DIMASSOC" and _key(o.value) in dead
                                                             or r.kind == "DIMASSOC" and any(p.code in (330, 331, 332) and _key(p.value) in dead for p in r))]
        if not more:
            break
        gone |= {id(r) for r in more}
        dead |= {_key(p.value) for r in more if (p := r.find(5))} - {None, 0}
    for r in d.records:
        if id(r) in gone or not dead or not any(p.code in POINTERS and _key(p.value) in dead for p in r):
            continue
        _forget(d, r, dead)
    d.records[:] = [r for r in d.records if id(r) not in gone]
    d._sections()


def _forget(d, r, dead):
    """Takes the pointers to deleted things out of a record that may do without them."""
    hit = lambda p: p.code in POINTERS and _key(p.value) in dead  # noqa: E731
    out, i = [], 0
    while i < len(r):  # {groups}: reactors and extension dictionaries
        if r[i].code == 102 and r[i].value.strip() in (b"{ACAD_REACTORS", b"{ACAD_XDICTIONARY"):
            j = next((k for k in range(i + 1, len(r)) if r[k].code == 102), len(r) - 1)
            kept = [p for p in r[i + 1:j] if not hit(p)]
            out += [r[i], *kept, r[j]] if kept else []
            i = j + 1
        else:
            out.append(r[i])
            i += 1
    r[:] = out
    if r.kind == "HATCH":
        for path in _paths(r)[0]:
            lost = {id(p) for p in path["sources"] if hit(p)}
            if lost:
                d.put(path["count"], str(int(path["count"].value) - len(lost)))
                r[:] = [p for p in r if id(p) not in lost]
                if r.find(71):
                    d.put(r.find(71), "0")
    elif r.kind == "GROUP":
        r[:] = [p for p in r if not (p.code == 340 and hit(p))]
    elif r.kind == "SORTENTSTABLE":
        lost = {k for i, p in enumerate(r) if p.code == 331 and hit(p) for k in (i, i + 1)}
        r[:] = [p for i, p in enumerate(r) if i not in lost]
    elif r.kind == "DICTIONARY":
        lost = {k for i, p in enumerate(r) if p.code in (350, 360) and hit(p) for k in (i - 1, i)}
        r[:] = [p for i, p in enumerate(r) if i not in lost]
    if any(hit(p) for p in r):
        raise EditError(f"a {r.kind} refers to what would be deleted")


def _has_field(d, r):
    """Does its text come from a field, which would write over ours?"""
    owned = {_key(p.value) for i, p in enumerate(r) if p.code == 360}
    return any(x.kind == "DICTIONARY" and (h := x.find(5)) and _key(h.value) in owned and any(p.code == 3 and p.value.strip().upper() == b"ACAD_FIELD" for p in x) for x in d.sections.get("OBJECTS", []))


def _text(d, thing, find, new):
    r = thing[0]
    if r.kind not in ("TEXT", "MTEXT"):
        raise EditError(f"a {r.kind} isn't a text; for a block's words take set_attribute")
    if _has_field(d, r):
        raise EditError("a text is a field, which works out its words by itself")
    if r.kind == "TEXT":
        p, said = r.find(1), d.say(r.find(1))
        text, n = _swap(_signs(said), find, _escaped(new))
        if not n:
            raise EditError(f"a text says {_plain(said)!r}, without {find!r} in it")
        d.put(p, text)
        return
    said = _long(d, r)
    text, n = _swap(_tokens(said), find, re.sub(r"([\\{}])", r"\\\1", new))
    if not n:
        raise EditError(f"a text says {_shown(said)!r}, without {find!r} in it")
    own = [p for p in r.body() if p.code in (1, 3)]
    pieces = [text[i:i + 250] for i in range(0, len(text), 250)] or [""]
    at = next(i for i, p in enumerate(r) if p is own[0])
    r[:] = [p for p in r if not any(p is q for q in own)]
    r[at:at] = [d.new(3, t) for t in pieces[:-1]] + [d.new(1, pieces[-1])]


def _attribute(d, thing, tag, value):
    if thing[0].kind != "INSERT":
        raise EditError(f"a {thing[0].kind} has no attributes")
    own = [a for a in thing[1:] if a.kind == "ATTRIB" and (p := a.find(2)) and d.say(p).strip().upper() == tag.upper()]
    if len(own) != 1:
        raise EditError(f"a block {d.say(thing[0].find(2)).strip()!r} here has {len(own) or 'no'} attribute{'s' if own else ''} {tag!r}")
    if any(p.code == 101 for p in own[0]):
        raise EditError(f"attribute {tag!r} has several lines")
    if _has_field(d, own[0]):
        raise EditError(f"attribute {tag!r} is a field, which works out its words by itself")
    d.put(own[0].find(1), _escaped(value))


# ---- layers

def _new_layer(d, layer):
    name = layer["name"]
    if d.layer(name):
        raise EditError(f"the file has a layer {name!r} already")
    zero = d.layer("0")
    if zero is None:
        raise EditError("the file has no layer 0 in its table")
    line = layer.get("linetype", "CONTINUOUS")
    if line != "CONTINUOUS" and not any((p := r.find(2)) and d.say(p).strip().upper() == line for r in d.table("LTYPE")):
        raise EditError(f"layer {name!r}: the file has no linetype {line}")
    r = _bare(zero)
    for code, value in ((2, name), (62, str(layer.get("color", 7))), (6, line), (70, "0")):
        p = r.find(code)
        if p:
            d.put(p, value)
        else:
            r.append(d.new(code, value))
    if (p := r.find(5)):
        d.put(p, d.handle())
    r[:] = [p for p in r if p.code not in (420, 430, 440) and p.code < 1000]
    if (p := r.find(370)):
        d.put(p, str(WEIGHT[layer["lineweight_mm"]]) if "lineweight_mm" in layer else "-3")
    elif "lineweight_mm" in layer:
        if d.version < "AC1015":
            raise EditError(f"layer {name!r}: a file as old as this one has no line weights")
        r.append(d.new(370, str(WEIGHT[layer["lineweight_mm"]])))
    _append(d, [r], beside=d.table("LAYER")[-1])


def _rename(d, old, new):
    r = d.layer(old)
    if r is None:
        raise EditError(f"the file has no layer {old!r}")
    if d.layer(new) not in (None, r):
        raise EditError(f"the file has a layer {new!r} already")
    d.put(r.find(2), new)
    for section in ("ENTITIES", "BLOCKS"):
        for x in d.sections.get(section, [])[1:]:
            p = x.find(8)
            if p and d.say(p).strip().lower() == old.lower():
                d.put(p, new)
    for x in d.records:
        for p in x:
            if p.code == 1003 and d.say(p).strip().lower() == old.lower():
                d.put(p, new)
    current = d.header.get("$CLAYER")
    if current and d.say(current).strip().lower() == old.lower():
        d.put(current, new)


# ---- adding

def _on(d, name):
    r = d.layer(name)
    if r is None:
        raise EditError(f"the file has no layer {name!r}")
    return d.say(r.find(2)).strip()


def _start(d, kind, layer, marker, owner=None):
    out = [d.new(0, kind)]
    if d.handles:
        out.append(d.new(5, d.handle()))
    if d.version >= "AC1012":
        if owner is None:
            space = next((r for r in d.table("BLOCK_RECORD") if d.say(r.find(2)).strip().upper() == "*MODEL_SPACE"), None)
            owner = space.find(5).value.strip().decode() if space and space.find(5) else None
        if owner:
            out.append(d.new(330, owner))
        out.append(d.new(100, "AcDbEntity"))
    out.append(d.new(8, layer))
    if d.version >= "AC1012" and marker:
        out.append(d.new(100, marker))
    return Record(out)


def _xy(d, code, x, y, z=True):
    return [d.new(code, float(x)), d.new(code + 10, float(y))] + ([d.new(code + 20, 0.0)] if z else [])


def _escaped(text):
    return text.replace("%%", "%%%%%%")


def _made(d, f):
    """The records of a new thing."""
    op, layer, new = f["op"], _on(d, f["layer"]), d.version >= "AC1012"
    if op == "line":
        r = _start(d, "LINE", layer, "AcDbLine")
        r += _xy(d, 10, *f["from"]) + _xy(d, 11, *f["to"])
    elif op in ("circle", "arc"):
        r = _start(d, op.upper(), layer, "AcDbCircle")
        r += _xy(d, 10, *f["center"]) + [d.new(40, float(f["radius"]))]
        if op == "arc":
            r += ([d.new(100, "AcDbArc")] if new else []) + [d.new(50, f["from_deg"] % 360.0), d.new(51, f["to_deg"] % 360.0)]
    elif op == "text":
        across, up = ALIGN[f.get("align", "left")]
        r = _start(d, "TEXT", layer, "AcDbText")
        r += _xy(d, 10, *f["at"]) + [d.new(40, float(f["height"])), d.new(1, _escaped(f["text"]))]
        if f.get("rotate_deg"):
            r.append(d.new(50, f["rotate_deg"] % 360.0))
        if across or up:
            r += [d.new(72, str(across)), *_xy(d, 11, *f["at"])]
        r += ([d.new(100, "AcDbText")] if new else []) + ([d.new(73, str(up))] if up else [])
    elif op == "polyline" and d.version >= "AC1014":
        r = _start(d, "LWPOLYLINE", layer, "AcDbPolyline")
        r += [d.new(90, str(len(f["points"]))), d.new(70, str(int(f.get("closed", False))))]
        for x, y, *b in f["points"]:
            r += _xy(d, 10, x, y, z=False) + ([d.new(42, float(b[0]))] if b and b[0] else [])
    elif op == "polyline":
        r = _start(d, "POLYLINE", layer, "AcDb2dPolyline")
        r += [d.new(66, "1"), *_xy(d, 10, 0, 0), d.new(70, str(int(f.get("closed", False))))]
        out = [r]
        for x, y, *b in f["points"]:
            v = _start(d, "VERTEX", layer, "AcDbVertex")
            v += ([d.new(100, "AcDb2dVertex")] if new else []) + _xy(d, 10, x, y) + ([d.new(42, float(b[0]))] if b and b[0] else [])
            out.append(v)
        return [*out, _start(d, "SEQEND", layer, None)]
    elif op == "hatch":
        if d.version < "AC1014":
            raise EditError("a file as old as this one has no filled areas")
        r = _start(d, "HATCH", layer, "AcDbHatch")
        r += [*_xy(d, 10, 0, 0), d.new(210, 0.0), d.new(220, 0.0), d.new(230, 1.0), d.new(2, "SOLID"), d.new(70, "1"), d.new(71, "0"), d.new(91, "1"), d.new(92, "3"), d.new(72, "0"), d.new(73, "1"), d.new(93, str(len(f["points"])))]
        for x, y in f["points"]:
            r += _xy(d, 10, x, y, z=False)
        r += [d.new(97, "0"), d.new(75, "1"), d.new(76, "1"), d.new(98, "1"), *_xy(d, 10, 0, 0, z=False)]
    elif op == "insert":
        return _insert(d, f, layer)
    else:
        raise EditError(f"{op} can't be added to a file")
    return [r]


def _halves(record):
    """An attribute's definition: its pairs as a text, and those as an attribute, where some codes mean something else."""
    body = list(record.body())
    k = next((i for i, p in enumerate(body) if p.code == 100 and p.value.strip() == b"AcDbAttributeDefinition"), None)
    return (Record(body), Record(body)) if k is None else (Record(body[:k]), Record(body[k:]))


def _insert(d, f, layer):
    block = d.block(f["block"])
    if block is None or f["block"].startswith("*"):
        raise EditError(f"the file has no block {f['block']!r}")
    given = {k.upper(): v for k, v in f.get("attributes", {}).items()}
    defs = [r for r in block if r.kind == "ATTDEF" and not int(r.number(70)) & 2]
    tags = [d.say(r.find(2)).strip().upper() for r in defs]
    if set(given) - set(tags):
        raise EditError(f"block {f['block']!r} has no attribute " + ", ".join(sorted(set(given) - set(tags))))
    size, angle = float(f.get("scale", 1)), f.get("rotate_deg", 0) % 360
    base, turn = (block[0].number(10), block[0].number(20)), Turn(f["at"], (0, 0), angle)
    r = _start(d, "INSERT", layer, "AcDbBlockReference")
    r += ([d.new(66, "1")] if defs else []) + [d.new(2, d.say(block[0].find(2)).strip()), *_xy(d, 10, *f["at"])]
    r += [d.new(c, size) for c in (41, 42, 43)] if size != 1 else []
    r += [d.new(50, float(angle))] if angle else []
    out = [r]
    if not defs:
        return out
    owner = r.find(5).value.decode() if d.handles else None
    for x, tag in zip(defs, tags):
        if _back(x) is not False:
            raise EditError(f"attribute {tag!r} of block {f['block']!r} isn't drawn in the plane of the drawing")
        text, more = _halves(x)
        if text is not more and more.number(71) in (2, 4):
            raise EditError(f"attribute {tag!r} of block {f['block']!r} has several lines")
        spot = lambda code: turn.point((text.number(code) - base[0]) * size, (text.number(code + 10) - base[1]) * size)  # noqa: E731
        own = d.layer_of(x)
        a = _start(d, "ATTRIB", layer if own == "0" else own, "AcDbText", owner)
        said = given.get(tag)
        a += [*_xy(d, 10, *spot(10)), d.new(40, text.number(40, 1.0) * size), d.new(1, _escaped(said) if said is not None else d.say(text.find(1)) if text.find(1) else "")]
        if (text.number(50) + angle) % 360:
            a.append(d.new(50, (text.number(50) + angle) % 360))
        a += [Pair(p.code, p.value, p.raw) for p in text if p.code in (41, 51, 7, 71, 72)]
        if text.find(11) and (text.number(72) or more.number(74)):
            a += _xy(d, 11, *spot(11))
        a += ([d.new(100, "AcDbAttribute")] if d.version >= "AC1012" else []) + [d.new(2, d.say(more.find(2)).strip()), d.new(70, str(int(more.number(70))))]
        a += [Pair(p.code, p.value, p.raw) for p in more if p.code == 74]
        out.append(a)
    return [*out, _start(d, "SEQEND", layer, None, owner)]


# ---- a job

def _one(d, f):
    op = f["op"]
    if op == "rename_layer":
        return _rename(d, f["from"], f["to"])
    if "select" not in f:
        return _append(d, _made(d, f))
    found = choose(d, f["select"])
    if len(found) != f["expect"]:
        some = ", ".join(f"{t[0].kind} {t[0].find(5).value.strip().decode() if t[0].find(5) else ''}".strip() for t in found[:8])
        raise EditError(f"{op}: the choice finds {len(found)} thing{'s' * (len(found) != 1)}, not the {f['expect']} expected" + (f" ({some}{', ...' if len(found) > 8 else ''})" if found else ""))
    if op == "delete":
        return _delete(d, found)
    if op == "change_layer":
        name = _on(d, f["layer"])
        for r in (r for t in found for r in t if r.kind != "ATTRIB"):
            p = r.find(8)
            if p:
                d.put(p, name)
        return None
    if op == "copy":
        new = [[_copy(d, t) for t in found] for _ in range(f["times"] if "times" in f else 1)]
        for k, things in enumerate(new, 1):
            for old, t in zip(found, things):
                _transform(d, t, Turn((f["by"][0] * k, f["by"][1] * k)))
        if f["select"].get("space", "model") == "model":
            return _append(d, [r for things in new for t in things for r in t])
        for old, copies in zip(found, zip(*new)):  # those on a layout stay in its list
            _append(d, [r for t in copies for r in t], old[-1])
        return None
    for t in found:
        if op == "move":
            _transform(d, t, Turn(f["by"]))
        elif op == "rotate":
            _transform(d, t, Turn((0, 0), f["about"], f["angle_deg"] % 360))
        elif op == "replace_text":
            _text(d, t, f["find"], f["replace"])
        elif op == "set_attribute":
            _attribute(d, t, f["tag"], f["value"])
    return None


def apply(data, job):
    """The file's bytes after a job's changes, made in the order they are written, and what was done: [{"id", "op"}]. Raises EditError with nothing changed."""
    d = Drawing(data)
    for layer in job.get("layers", []):
        _new_layer(d, layer)
    done = []
    for f in job["features"]:
        try:
            _one(d, f)
        except EditError as exc:
            raise EditError(f"{f['id']}: {exc}") from None
        done.append({"id": f["id"], "op": f["op"]})
    return d.bytes(), done
