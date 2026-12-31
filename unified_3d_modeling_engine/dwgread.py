"""Reads a DWG file of AutoCAD 2000 (AC1015) back into a plain DXF for the verifier. It shares no code with what writes the files (engine/src/dwg.rs), and
trusts nothing in them: every check sum, every reference and the length of every object has to be right, or it raises ValueError."""
import math
import struct
from pathlib import Path

TABLE = []
for n in range(256):
    for _ in range(8):
        n = (n >> 1) ^ 0xA001 if n & 1 else n >> 1
    TABLE.append(n)
KINDS = {1: "TEXT", 3: "ATTDEF", 7: "INSERT", 8: "INSERT", 15: "POLYLINE", 17: "ARC", 18: "CIRCLE", 19: "LINE", **dict.fromkeys(range(20, 27), "DIMENSION"), 27: "POINT", 31: "SOLID",
         32: "TRACE", 34: "VIEWPORT", 35: "ELLIPSE", 36: "SPLINE", 44: "MTEXT", 45: "LEADER", 77: "LWPOLYLINE", 78: "HATCH"}
PARTS = {2: "ATTRIB", 6: "SEQEND", 10: "VERTEX"}  # these stand only inside others
LAYER, STYLE, LTYPE, BLOCK, SIZES, BEGIN, END = 51, 53, 57, 49, 69, 4, 5
WEIGHTS = (0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211)
OTHER_WEIGHTS = {29: -1, 30: -2, 31: -3}  # as the layer, as the block, as usual
# a dimension style, in the order of the file: its DXF codes, and what each is (text, real, yes or no, short)
STYLE_OF_SIZES = (*((c, "t") for c in (3, 4)), *((c, "r") for c in range(40, 49)), *((c, "y") for c in range(71, 77)), *((c, "s") for c in (77, 78, 79)),
                  *((c, "r") for c in range(140, 149)), (170, "y"), (171, "s"), *((c, "y") for c in range(172, 176)), *((c, "s") for c in range(176, 180)),
                  *((c, "s") for c in range(271, 281)), (281, "y"), (282, "y"), *((c, "s") for c in range(283, 287)), (288, "y"), (289, "s"), (371, "s"), (372, "s"))
MARKS = {"header": "CF7B1F23FDDE38A95F7C68B84E6D335F", "classes": "8DA1C4B8C4A9F8C5C0DCF45FE7CFB68A"}


def crc(data, start=0xC0C1):
    for b in data:
        start = start >> 8 ^ TABLE[(start ^ b) & 0xFF]
    return start


def need(right, what):
    if not right:
        raise ValueError(f"the DWG is wrong: {what}")


class Bits:
    """A stream of bits, the highest of each byte first."""

    def __init__(self, data):
        self.all, self.size, self.at = int.from_bytes(data, "big"), len(data) * 8, 0

    def take(self, n):
        need(self.at + n <= self.size, "something ends too early")
        self.at += n
        return self.all >> (self.size - self.at) & ((1 << n) - 1)

    def raw(self, n):
        return self.take(8 * n).to_bytes(n, "big")

    def double(self):
        v = struct.unpack("<d", self.raw(8))[0]
        need(math.isfinite(v), "a number that is none")
        return v

    def doubles(self, n):
        return [self.double() for _ in range(n)]

    def short(self):
        k = self.take(2)
        return struct.unpack("<h", self.raw(2))[0] if k == 0 else self.take(8) if k == 1 else 0 if k == 2 else 256

    def long(self):
        k = self.take(2)
        need(k != 3, "a whole number in no known form")
        return struct.unpack("<I", self.raw(4))[0] if k == 0 else self.take(8) if k == 1 else 0

    def real(self):
        k = self.take(2)
        need(k != 3, "a number in no known form")
        return self.double() if k == 0 else 1.0 if k == 1 else 0.0

    def reals(self, n):
        return [self.real() for _ in range(n)]

    def near(self, usual):
        """A number written as what differs from another."""
        k = self.take(2)
        if k == 0:
            return usual
        if k == 3:
            return self.double()
        old = struct.pack("<d", usual)
        if k == 1:
            return struct.unpack("<d", self.raw(4) + old[4:])[0]
        new = self.raw(6)
        return struct.unpack("<d", new[2:] + new[:2] + old[6:])[0]

    def text(self):
        said = self.raw(self.short()).decode("cp1252")
        parts = said.split("\\U+")
        units = parts[0].encode("utf-16-le")
        for p in parts[1:]:
            units += struct.pack("<H", int(p[:4], 16)) + p[4:].encode("utf-16-le")
        return units.decode("utf-16-le")

    def handle(self, own=0):
        code, n = self.take(4), self.take(4)
        v = int.from_bytes(self.raw(n), "big")
        return {6: own + 1, 8: own - 1, 10: own + v, 12: own - v}.get(code, v)

    def thickness(self):
        v = 0.0 if self.take(1) else self.real()
        return [(39, v)] if v else []

    def plane(self):
        """The way out of the plane something is drawn in, where it isn't straight up."""
        return _way((0, 0, 1) if self.take(1) else self.reals(3))


def _way(v):
    need(math.hypot(*v) > 0, "a plane without a direction")
    return [] if tuple(v) == (0, 0, 1) else [(210, v[0]), (220, v[1]), (230, v[2])]


def _mark(handle):
    """A handle as the DXF gets it, far from those that a program gives to what comes without one."""
    return f"{handle + (1 << 24):X}"


def _at(code, *v):
    return [(code + 10 * k, x) for k, x in enumerate(v)]


def _section(data, at, size, mark, name):
    mark = bytes.fromhex(mark)
    need(data[at:at + 16] == mark and data[at + size - 16:at + size] == bytes(255 - b for b in mark), f"the marks around its {name}")
    inner = data[at + 16:at + size - 16]
    need(struct.unpack("<I", inner[:4])[0] == len(inner) - 6 and crc(inner[:-2]) == struct.unpack("<H", inner[-2:])[0], f"the check sum of its {name}")
    return Bits(inner[4:-2])


def _places(data, at, size):
    """{handle: where the object starts}"""
    out, end = {}, at + size
    while True:
        n = struct.unpack(">H", data[at:at + 2])[0]
        need(2 <= n <= 2034 and at + n + 2 <= end, "the size of a piece of its map")
        need(crc(data[at:at + n]) == struct.unpack(">H", data[at + n:at + n + 2])[0], "the check sum of its map")
        piece, handle, place, i = data[at + 2:at + n], 0, 0, 0
        while i < len(piece):
            v = shift = 0
            while True:
                b = piece[i]
                i += 1
                v |= (b & 0x7F) << shift
                shift += 7
                if b < 128:
                    break
            handle += v
            v = shift = 0
            while piece[i] >= 128:
                v |= (piece[i] & 0x7F) << shift
                shift += 7
                i += 1
            v |= (piece[i] & 0x3F) << shift
            place += -v if piece[i] & 0x40 else v
            i += 1
            need(handle not in out, "an object that is there twice")
            out[handle] = place
        at += n + 2
        if n == 2:
            need(at == end, "the end of its map")
            return out


def _object(data, handle, at):
    """(kind, its bits after its handle, where its references start)"""
    n = struct.unpack("<H", data[at:at + 2])[0]
    size, start = n & 0x7FFF, at + 2
    if n & 0x8000:
        size |= struct.unpack("<H", data[at + 2:at + 4])[0] << 15
        start += 2
    end = start + size
    need(end + 2 <= len(data) and crc(data[at:end]) == struct.unpack("<H", data[end:end + 2])[0], f"the check sum of object {handle:X}")
    b = Bits(data[start:end])
    kind = b.short()
    refs = struct.unpack("<I", b.raw(4))[0]
    need(b.handle() == handle, f"object {handle:X} has another handle")
    need(b.short() == 0, "data of a program that isn't known here")
    return kind, b, refs


def _end(b, refs, handle):
    need(b.at == refs, f"object {handle:X} is longer or shorter than it says")


def _entry(b):
    need(b.long() == 0, "something watches an entry of a table")
    name = b.text()
    b.take(1)
    b.short()
    b.take(1)
    return name


def _words(kind, b):
    skip = b.take(8)
    z = 0.0 if skip & 1 else b.double()
    x, y = b.doubles(2)
    ax, ay = (x, y) if skip & 2 else (b.near(x), b.near(y))
    out = b.plane() + b.thickness()
    lean = 0.0 if skip & 4 else b.double()
    turn = 0.0 if skip & 8 else b.double()
    high = b.double()
    wide = 1.0 if skip & 16 else b.double()
    said = b.text()
    made, along, up = (0 if skip & k else b.short() for k in (32, 64, 128))
    need(high > 0 and wide > 0, "words without a size")
    out += [*_at(10, x, y, z), (40, high), (1, said), (50, math.degrees(turn)), (41, wide), (51, math.degrees(lean)), (71, made), (72, along), *_at(11, ax, ay, z)]
    if kind == "TEXT":
        return [*out, (73, up)]
    tag, room, flags = b.text(), b.short(), b.take(8)
    need(tag, "an attribute without a name")
    out += [(74, up), (2, tag), (73, room), (70, flags)]
    return out if kind == "ATTRIB" else [*out, (3, b.text())]


def _hatch(b):
    high, way = b.real(), _way(b.reals(3))
    name, full = b.text(), b.take(1)
    b.take(1)
    n, sampled = b.long(), False
    need(n > 0, "an area without an outline")
    out = [*_at(10, 0.0, 0.0, high), *way, (2, name), (70, full), (71, 0), (91, n)]
    for _ in range(n):
        how = b.long()
        sampled = sampled or how & 4
        if how & 2:
            bent, closed, count = b.take(1), b.take(1), b.long()
            out += [(92, how), (72, bent), (73, closed), (93, count)]
            for _ in range(count):
                out += [*_at(10, *b.doubles(2)), *([(42, b.real())] if bent else [])]
        else:
            count = b.long()
            out += [(92, how), (93, count)]
            for _ in range(count):
                edge = b.take(8)
                need(edge in (1, 2, 3, 4), "an area with an edge of an unknown kind")
                if edge == 4:
                    degree, rational, again = b.long(), b.take(1), b.take(1)
                    knots, points = b.long(), b.long()
                    need(points > degree > 0 and knots == points + degree + 1, "the points of an edge")
                    out += [(72, 4), (94, degree), (73, rational), (74, again), (95, knots), (96, points), *((40, v) for v in b.reals(knots))]
                    for _ in range(points):
                        out += [*_at(10, *b.doubles(2)), *([(42, b.real())] if rational else [])]
                    out.append((97, 0))
                    continue
                out += [(72, edge), *_at(10, *b.doubles(2)), *(_at(11, *b.doubles(2)) if edge != 2 else [])]
                if edge != 1:
                    size, start, stop = b.reals(3)
                    need(size > 0, "an edge without a size")
                    out += [(40, size), (50, math.degrees(start)), (51, math.degrees(stop)), (73, b.take(1))]
        need(b.long() == 0, "a filled area that belongs to other things")
        out.append((97, 0))
    out += [(75, b.short()), (76, b.short())]
    if not full:
        turn, scale = b.reals(2)
        twice, lines = b.take(1), b.short()
        need(lines > 0 and scale > 0, "a pattern without lines")
        out += [(52, math.degrees(turn)), (41, scale), (77, twice), (78, lines)]
        for _ in range(lines):
            angle, *rest = b.reals(5)
            dashes = b.reals(b.short())
            out += [(53, math.degrees(angle)), *zip((43, 44, 45, 46), rest), (79, len(dashes)), *((49, v) for v in dashes)]
    if sampled:
        out.append((47, b.real()))
    for _ in range(b.long()):
        b.doubles(2)
    return [*out, (98, 0)]


def _dimension(kind, b):
    way = _way(b.reals(3))
    x, y = b.doubles(2)
    z, flags, said = b.real(), b.take(8), b.text()
    turn, level = b.reals(2)
    need(b.reals(4) == [1, 1, 1, 0], "a dimension whose picture is turned or scaled")
    held, spaced = b.short(), b.short()
    apart, length = b.reals(2)
    b.doubles(2)
    point = lambda code: _at(code, *b.reals(3))  # noqa: E731
    also = 0
    if kind in (21, 22):
        one, two, line = point(13), point(14), point(10)
        rest = [*one, *two, (52, math.degrees(b.real())), *([(50, math.degrees(b.real()))] if kind == 21 else [])]
    elif kind == 20:
        line, one, two = point(10), point(13), point(14)
        rest, also = [*one, *two], 64 if b.take(8) & 1 else 0
    elif kind == 23:
        line, rest = point(10), [*point(13), *point(14), *point(15)]
    elif kind == 24:
        arc = _at(16, *b.doubles(2), 0.0)
        rest = [*point(13), *point(14), *point(15), *arc]
        line = point(10)
    elif kind == 25:
        line = point(10)
        rest = [*point(15), (40, b.real())]
    else:
        rest, line = point(15), point(10)
        rest.append((40, b.real()))
    return [*way, *_at(11, x, y, z), (70, {21: 0, 22: 1, 24: 2, 26: 3, 25: 4, 23: 5, 20: 6}[kind] | also | (32 if flags & 2 else 0) | (0 if flags & 1 else 128)), (1, said), (53, math.degrees(turn)), (51, math.degrees(level)),
           (71, held), (72, spaced), (41, apart), (42, length), *line, *rest]


def _leader(b):
    b.take(1)
    need(b.short() == 3, "a leader tied to something")
    curved, n = b.short(), b.long()
    need(n > 1, "a leader without its points")
    out = [(73, 3), (72, curved), (76, n)]
    for k in range(n):
        out += _at(10, *(at := b.reals(3)))
        first = at if not k else first
    need(b.reals(3) == first, "where a leader starts")
    out += _way(b.reals(3))
    out += [*_at(211, *b.reals(3)), *_at(212, *b.reals(3)), *_at(213, *b.reals(3))]
    out += [(40, b.real()), (41, b.real()), (74, b.take(1)), (71, b.take(1))]
    b.short()
    b.take(2)
    return out


def _spline(b):
    need(b.long() == 1, "a curve given by what it goes through")
    degree, rational, closed, again = b.long(), b.take(1), b.take(1), b.take(1)
    near = b.reals(2)
    knots, points = b.long(), b.long()
    need(b.take(1) == rational and points > degree > 0 and knots == points + degree + 1, "the points of a curve")
    out = [(70, closed | again << 1 | rational << 2), (71, degree), (72, knots), (73, points), (74, 0), (42, near[0]), (43, near[1]), *((40, v) for v in b.reals(knots))]
    all_ = [(b.reals(3), b.real() if rational else 1.0) for _ in range(points)]
    return out + ([(41, w) for _, w in all_] if rational else []) + [c for p, _ in all_ for c in _at(10, *p)]


def _entity(number, b):
    """The DXF codes of an entity, after those that all have."""
    kind = KINDS.get(number) or PARTS[number]
    if kind == "LWPOLYLINE":
        flags = b.short()
        wide, high, thick = (b.real() if flags & k else 0.0 for k in (4, 8, 2))
        way = _way(b.reals(3)) if flags & 1 else []
        n = b.long()
        bent = b.long() if flags & 16 else 0
        wider = b.long() if flags & 32 else 0
        need(n > 0 and bent in (0, n) and wider in (0, n), "the points of a polyline")
        at = [tuple(b.doubles(2))]
        for _ in range(n - 1):
            at.append((b.near(at[-1][0]), b.near(at[-1][1])))
        bends = b.reals(bent) or [0.0] * n
        widths = [b.reals(2) for _ in range(wider)] or [(0.0, 0.0)] * n
        out = [(90, n), (70, (1 if flags & 512 else 0) | (128 if flags & 256 else 0)), (43, wide), *([(38, high)] if high else []), *([(39, thick)] if thick else []), *way]
        for (x, y), k, (s, e) in zip(at, bends, widths):
            out += [(10, x), (20, y), *([(40, s), (41, e)] if s or e else []), *([(42, k)] if k else [])]
        return out
    if kind in ("CIRCLE", "ARC"):
        x, y, z, r = b.reals(4)
        need(r > 0, "a circle without a size")
        out = [*_at(10, x, y, z), (40, r), *b.thickness(), *b.plane()]
        return out if kind == "CIRCLE" else out + [(c, math.degrees(b.real())) for c in (50, 51)]
    if kind == "LINE":
        level, ends = b.take(1), []
        for _ in range(2 if level else 3):
            v = b.double()
            ends.append((v, b.near(v)))
        ends += [(0.0, 0.0)] * level
        return [*_at(10, *(p for p, _ in ends)), *_at(11, *(q for _, q in ends)), *b.thickness(), *b.plane()]
    if kind == "POINT":
        return [*_at(10, *b.reals(3)), *b.thickness(), *b.plane(), (50, math.degrees(b.real()))]
    if kind in ("SOLID", "TRACE"):
        thick, z = b.thickness(), b.real()
        return [*thick, *(c for k in range(4) for c in _at(10 + k, *b.doubles(2), z)), *b.plane()]
    if kind == "ELLIPSE":
        out = [*_at(10, *b.reals(3)), *_at(11, *b.reals(3)), *_way(b.reals(3))]
        ratio, start, stop = b.reals(3)
        need(0 < ratio <= 1, "an ellipse without a size")
        return [*out, (40, ratio), (41, start), (42, stop)]
    if kind == "SPLINE":
        return _spline(b)
    if kind == "POLYLINE":
        flags, curve = b.short(), b.short()
        need(not flags & (8 | 16 | 64), "a polyline in space")
        start, stop = b.reals(2)
        thick, z = b.thickness(), b.real()
        return [(66, 1), *_at(10, 0.0, 0.0, z), (70, flags), (75, curve), (40, start), (41, stop), *thick, *b.plane()]
    if kind == "VERTEX":
        flags, at, start = b.take(8), b.reals(3), b.real()
        stop = b.real() if start >= 0 else -start
        return [*_at(10, *at), (70, flags), (40, abs(start)), (41, stop), (42, b.real()), (50, math.degrees(b.real()))]
    if kind == "SEQEND":
        return []
    if kind == "INSERT":
        at, how = b.reals(3), b.take(2)
        if how == 3:
            sx = sy = sz = 1.0
        elif how == 2:
            sx = sy = sz = b.double()
        else:
            sx = 1.0 if how == 1 else b.double()
            sy, sz = b.near(sx), b.near(sx)
        turn, way, more = b.real(), _way(b.reals(3)), b.take(1)
        out = [*_at(10, *at), (41, sx), (42, sy), (43, sz), (50, math.degrees(turn)), *way, *([(66, 1)] if more else [])]
        if number == 8:
            out += [(70, b.short()), (71, b.short()), (44, b.real()), (45, b.real())]
        return out
    if kind == "DIMENSION":
        return _dimension(number, b)
    if kind == "LEADER":
        return _leader(b)
    if kind in ("TEXT", "ATTRIB", "ATTDEF"):
        return _words(kind, b)
    if kind == "MTEXT":
        at, way = b.reals(3), _way(b.reals(3))
        dx, dy, dz = b.reals(3)
        wide, high = b.reals(2)
        held, runs = b.short(), b.short()
        b.reals(2)
        said = b.text()
        spaced, apart = b.short(), b.real()
        b.take(1)
        need(high > 0 and math.hypot(dx, dy) > 0, "words without a size")
        turn = [(50, math.degrees(math.atan2(dy, dx)))] if not way else _at(11, dx, dy, dz)
        return [*_at(10, *at), (40, high), (41, wide), (71, held), (72, runs), (1, said), *way, *turn, (73, spaced), (44, apart)]
    if kind == "HATCH":
        return _hatch(b)
    x, y, z, wide, high = b.reals(5)
    target, way = b.reals(3), b.reals(3)
    turn, view_high = b.reals(2)
    b.reals(4)
    cx, cy = b.doubles(2)
    b.doubles(6)
    b.short()
    frozen, flags = b.long(), b.long()
    need(frozen == 0 and target == [0, 0, 0] and way == [0, 0, 1] and turn == 0, "a view that isn't from straight above")
    b.text()
    b.take(8)
    b.take(2)
    b.reals(10)
    b.short()
    return [(10, x), (20, y), (30, z), (40, wide), (41, high), (12, cx), (22, cy), (45, view_high), (90, flags)]


def read(path):
    """{"units", "linetypes": {name: dashes}, "layers", "styles", "sizes" (of dimensions): {name: DXF codes}, "entities": [(kind, on the layout, its DXF codes)],
    "blocks": {name: (its DXF codes, its things as in "entities")}}; what belongs to a thing (attributes, points, their end) comes right after it."""
    data = Path(path).read_bytes()
    need(data[:6] == b"AC1015", "it isn't of AutoCAD 2000")
    n = struct.unpack("<I", data[0x15:0x19])[0]
    need(3 <= n <= 6, "how many parts it has")
    end = 0x19 + 9 * n
    need(crc(data[:end], 0) ^ {3: 0xA598, 4: 0x8101, 5: 0x3CC4, 6: 0x8461}[n] == struct.unpack("<H", data[end:end + 2])[0], "the check sum of its start")
    parts = {k: (a, s) for k, a, s in struct.iter_unpack("<BII", data[0x19:end])}
    need(all(a + s <= len(data) for a, s in parts.values()), "a part that lies beyond its end")
    _section(data, *parts[1], MARKS["classes"], "classes")
    head = _section(data, *parts[0], MARKS["header"], "settings")
    objects = {h: _object(data, h, at) for h, at in _places(data, *parts[2]).items()}
    units = _units(head, objects)

    names, tables, blocks, drawn_as = {}, {LAYER: {}, STYLE: {}, LTYPE: {}, SIZES: {}}, {}, []
    for h, (kind, b, refs) in objects.items():
        if kind == LTYPE:
            name = _entry(b)
            b.text()
            b.real()
            need(b.take(8) == ord("A"), "how a line type is laid out")
            dashes = []
            for _ in range(b.take(8)):
                dashes.append(b.real())
                need(b.short() == 0 and b.doubles(2) == [0, 0], "a line type with shapes in it")
                b.reals(2)
                b.short()
            b.raw(256)
            tables[LTYPE][name], names[h] = dashes, (LTYPE, name)
        elif kind == STYLE:
            name = _entry(b)
            shapes, stacked = b.take(1), b.take(1)
            high, wide, lean = b.reals(3)
            made, last = b.take(8), b.real()
            tables[STYLE][name] = [(5, _mark(h)), (70, shapes | stacked << 2), (40, high), (41, wide), (50, math.degrees(lean)), (71, made), (42, last), (3, b.text()), (4, b.text())]
            names[h] = STYLE, name
        elif kind == LAYER:
            name = _entry(b)
            how, colour = b.short(), b.short()
            weight = how >> 5 & 31
            need(weight < len(WEIGHTS) or weight in OTHER_WEIGHTS, "how thick a layer is")
            tables[LAYER][name] = [(70, how & 1 | how >> 1 & 2 | how >> 1 & 4), (62, -colour if how & 2 else colour), (290, how >> 4 & 1),
                                   (370, WEIGHTS[weight] if weight < len(WEIGHTS) else OTHER_WEIGHTS[weight])]
            names[h] = LAYER, name
            _end(b, refs, h)
            drawn_as.append((name, [b.handle(h) for _ in range(5)][4]))
            continue
        elif kind == SIZES:
            name = _entry(b)
            tables[SIZES][name] = [(105, _mark(h)), *((c, {"t": b.text, "r": b.real, "y": lambda: b.take(1), "s": b.short}[k]()) for c, k in STYLE_OF_SIZES)]
            b.take(1)
            names[h] = SIZES, name
            _end(b, refs, h)
            style, *ends = [b.handle(h) for _ in range(8)][3:]
            tables[SIZES][name] += [(340, _mark(style))]
            need(objects.get(style, (0,))[0] == STYLE and all(objects.get(v, (0,))[0] == BLOCK for v in ends if v), "what a dimension style is drawn with")
            continue
        elif kind == BLOCK:
            name = _entry(b)
            nameless, asks, *other = (b.take(1) for _ in range(5))
            need(not any(other), "a block that is another file")
            base = b.reals(3)
            b.text()
            stands = 0
            while b.take(8):
                stands += 1
            about = b.text()
            b.raw(b.long())
            _end(b, refs, h)
            _, _, _, begin, first, last, stop, *where = (b.handle(h) for _ in range(8 + stands))
            need(name.upper() not in {n.upper() for n in blocks}, "a block that is there twice")
            blocks[name] = {"handle": h, "ends": (begin, first, last, stop), "inserts": where[:-1], "asks": asks, "codes": [(70, nameless | asks << 1), *_at(10, *base), (4, about)]}
            names[h] = BLOCK, name
            continue
        else:
            continue
        need(b.at == refs, f"object {h:X} is longer or shorter than it says")
    need({"*Model_Space", "*Paper_Space"} <= set(blocks), "the two spaces it has to have")
    for name, h in drawn_as:
        need(names.get(h, (0,))[0] == LTYPE, f"the line type of the layer {name}")
        tables[LAYER][name].append((6, names[h][1]))

    seen, stands = set(), {}

    def named(kind, h, what):
        of = names.get(h, (0, ""))
        need(of[0] == kind, what)
        return of[1]

    def common(now, home, mode):
        """An entity's number, its bits, and a function for the references that all have; with what comes before and after it if that isn't beside it."""
        need(now in objects and now not in seen, f"the row of its things breaks at {now:X}")
        seen.add(now)
        number, b, refs = objects[now]
        need(b.take(1) == 0 and b.take(2) == mode and b.long() == 0, f"where {now:X} belongs")
        beside, colour, scale, line, plot = b.take(1), b.short(), b.real(), b.take(2), b.take(2)
        hidden, weight = b.short(), b.take(8)
        need(plot == 0 and hidden in (0, 1) and scale > 0 and (weight < len(WEIGHTS) or weight in OTHER_WEIGHTS), f"{now:X} is drawn in an unknown way")

        def references():
            _end(b, refs, now)
            need(mode or b.handle(now) == home, f"what {now:X} belongs to")
            b.handle(now)
            back, on = (now - 1, now + 1) if beside else (b.handle(now), b.handle(now))
            layer = named(LAYER, b.handle(now), f"the layer of {now:X}")
            linetype = named(LTYPE, b.handle(now), f"the line type of {now:X}") if line == 3 else ("ByLayer", "ByBlock", "Continuous")[line]
            thick = WEIGHTS[weight] if weight < len(WEIGHTS) else OTHER_WEIGHTS[weight]
            return back, on, [(8, layer), (6, linetype), (62, colour), *([(370, thick)] if thick != -1 else []), *([(48, scale)] if scale != 1 else []), *([(60, 1)] if hidden else [])]
        return number, b, references

    def row(first, last, home, mode, known):
        """The things from the first to the last, each followed by what belongs to it."""
        out, now, before = [], first, 0
        while now:
            number, b, references = common(now, home, mode)
            need(number in known, f"an object of kind {number} where none belongs")
            kind, codes, more = known[number], _entity(number, b), []
            back, on, own = references()
            need(back == before, f"what comes before {now:X}")
            if kind in ("TEXT", "ATTRIB", "ATTDEF", "MTEXT"):
                codes = [*codes, (7, named(STYLE, b.handle(now), f"the text style of {now:X}"))]
            elif kind == "INSERT":
                block = b.handle(now)
                codes = [(2, named(BLOCK, block, f"the block of {now:X}")), *codes]
                stands.setdefault(block, []).append(now)
            elif kind == "DIMENSION":
                codes = [(3, named(SIZES, b.handle(now), f"the dimension style of {now:X}")), (2, named(BLOCK, b.handle(now), f"the picture of {now:X}")), *codes]
            elif kind == "LEADER":
                need(b.handle(now) == 0, f"what {now:X} points at")
                codes = [(3, named(SIZES, b.handle(now), f"the dimension style of {now:X}")), *codes]
            elif kind == "VIEWPORT":
                codes = [*codes, (69, 1 + sum(k == "VIEWPORT" for k, _ in out))]
                [b.handle(now) for _ in range(4)]
            if (66, 1) in codes:
                one, end, stop = (b.handle(now) for _ in range(3))
                more = row(one, end, now, 0, {2: "ATTRIB"} if kind == "INSERT" else {10: "VERTEX"})
                need(more, f"{kind} {now:X} without what belongs to it")
                number, c, references = common(stop, now, 0)
                need(number == 6, f"the end of {now:X}")
                more.append(("SEQEND", references()[2]))
                need(c.size - c.at < 8, f"{stop:X} has more in it than it should")
            need(b.size - b.at < 8, f"{kind} {now:X} has more in it than it should")
            out += [(kind, own + codes), *more]
            before = now
            if now == last:
                break
            now = on
        need(before == last, "the end of a row of things")
        return out

    entities, own_blocks = [], {}
    for name, block in blocks.items():
        begin, first, last, stop = block["ends"]
        paper, mode = name == "*Paper_Space", {"*Model_Space": 2, "*Paper_Space": 1}.get(name, 0)
        for h, kind in ((begin, BEGIN), (stop, END)):
            number, b, references = common(h, block["handle"], mode)
            need(number == kind and (kind == END or b.text() == name), f"the start or end of the block {name}")
            references()
        things = row(first, last, block["handle"], mode, KINDS)
        need(block["asks"] == any(k == "ATTDEF" for k, _ in things), f"whether the block {name} has attributes")
        if mode:
            entities += [(k, paper, own) for k, own in things]
        else:
            own_blocks[name] = block["codes"], things
    for name, block in blocks.items():
        need(sorted(block["inserts"]) == sorted(stands.get(block["handle"], [])), f"where the block {name} stands")
    things = {h for h, (kind, _, _) in objects.items() if kind in KINDS or kind in PARTS}
    need(things <= seen, f"{len(things - seen)} things that belong to no space")
    return {"units": units, "linetypes": tables[LTYPE], "layers": tables[LAYER], "styles": tables[STYLE], "sizes": tables[SIZES], "blocks": own_blocks, "entities": entities}


def _units(b, objects):
    """$INSUNITS, which comes after nearly everything else in the settings; every table on the way there has to exist."""
    b.reals(4)
    [b.text() for _ in range(4)]
    b.long()
    b.long()
    b.handle()
    b.take(20)
    [b.short() for _ in range(27)]
    b.reals(21)
    b.text()
    [b.long() for _ in range(8)]
    b.short()
    b.handle()
    need(all(b.handle() in objects for _ in range(5)), "the layer, style and line type in use")
    b.real()
    for _ in range(2):
        b.reals(9)
        b.doubles(4)
        b.reals(10)
        b.handle()
        b.handle()
        b.short()
        b.handle()
        b.reals(18)
    b.text()
    b.text()
    b.reals(9)
    b.take(6)
    [b.short() for _ in range(3)]
    b.reals(9)
    b.take(1)
    b.short()
    b.take(4)
    [b.short() for _ in range(14)]
    b.take(2)
    [b.short() for _ in range(4)]
    b.take(1)
    b.short()
    [b.handle() for _ in range(5)]
    b.short()
    b.short()
    for kind in (48, 50, 52, 56, 60, 62, 64, 66, 68, 70):
        need(objects.get(b.handle(), (0,))[0] == kind, f"its table of kind {kind}")
    need(all(b.handle() in objects for _ in range(3)), "its lists of names")
    b.short()
    b.short()
    b.text()
    b.text()
    need(all(b.handle() in objects for _ in range(3)), "its lists of layouts and plot styles")
    b.long()
    units = b.short()
    b.short()
    b.text()
    b.text()
    need([objects.get(b.handle(), (0,))[0] for _ in range(5)] == [BLOCK, BLOCK, LTYPE, LTYPE, LTYPE], "its two spaces and three line types")
    return units


MADE = "what the DWG says, read by this project's own reader"
ALL = {8, 6, 62, 370, 48, 60}  # the codes every entity has
CLASSES = {"TEXT": "Text", "ATTRIB": "Text", "ATTDEF": "Text", "INSERT": "BlockReference", "POLYLINE": "2dPolyline", "VERTEX": "Vertex", "ARC": "Circle", "SOLID": "Trace",
           "LWPOLYLINE": "Polyline", "MTEXT": "MText", "SEQEND": None}
THEN = {"TEXT": (73, "Text"), "ATTRIB": (74, "Attribute"), "ATTDEF": (74, "AttributeDefinition"), "VERTEX": (10, "2dVertex"), "ARC": (50, "Arc")}
SIZED = {0: (13, "AlignedDimension"), 1: (13, "AlignedDimension"), 2: (13, "2LineAngularDimension"), 3: (15, "DiametricDimension"), 4: (15, "RadialDimension"),
         5: (13, "3PointAngularDimension"), 6: (13, "OrdinateDimension")}


def _classed(kind, own, *first):
    """An entity's codes with the names of its classes between them, which some readers insist on."""
    out = [(0, kind), (100, "AcDbEntity"), *first, *(c for c in own if c[0] in ALL)]
    if (name := CLASSES.get(kind, kind.capitalize())):
        out.append((100, "AcDb" + name))
    after, name = SIZED[dict(own)[70] & 7] if kind == "DIMENSION" else THEN.get(kind, (None, None))
    for c in own:
        if c[0] == after:
            out.append((100, "AcDb" + name))
            after = None
        if c[0] not in ALL:
            out.append(c)
    return out


def _record(name):
    return (100, "AcDbSymbolTableRecord"), (100, f"AcDb{name}TableRecord")


def to_dxf(source, out):
    """Writes what read() finds as a plain DXF."""
    d, codes = read(source), []

    def add(*pairs):
        codes.extend(pairs)
    add((0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, "AC1024"), (9, "$DWGCODEPAGE"), (3, "ANSI_1252"), (9, "$INSUNITS"), (70, d["units"]), (0, "ENDSEC"), (0, "SECTION"), (2, "TABLES"))
    add((0, "TABLE"), (2, "LTYPE"))
    for name, dashes in d["linetypes"].items():
        add((0, "LTYPE"), *_record("Linetype"), (2, name), (70, 0), (3, ""), (72, 65), (73, len(dashes)), (40, sum(map(abs, dashes))), *((49, v) for v in dashes))
    add((0, "ENDTAB"), (0, "TABLE"), (2, "LAYER"))
    for name, own in d["layers"].items():
        add((0, "LAYER"), *_record("Layer"), (2, name), *own)
    add((0, "ENDTAB"), (0, "TABLE"), (2, "STYLE"))
    for name, own in d["styles"].items():
        add((0, "STYLE"), own[0], *_record("TextStyle"), (2, name), *own[1:])
    add((0, "ENDTAB"), (0, "TABLE"), (2, "DIMSTYLE"))
    for name, own in d["sizes"].items():
        add((0, "DIMSTYLE"), own[0], *_record("DimStyle"), (2, name), (70, 0), *own[1:])
    add((0, "ENDTAB"), (0, "ENDSEC"), (0, "SECTION"), (2, "BLOCKS"))
    for name, (own, things) in d["blocks"].items():
        add((0, "BLOCK"), (100, "AcDbEntity"), (8, "0"), (100, "AcDbBlockBegin"), (2, name), (3, name), *own)
        for kind, mine in things:
            add(*_classed(kind, mine))
        add((0, "ENDBLK"), (100, "AcDbEntity"), (8, "0"), (100, "AcDbBlockEnd"))
    add((0, "ENDSEC"), (0, "SECTION"), (2, "ENTITIES"))
    for kind, paper, own in d["entities"]:
        add(*_classed(kind, own, *([(67, 1)] if paper else [])))
    add((0, "ENDSEC"), (999, MADE), (0, "EOF"))
    Path(out).write_text("".join(f"{c}\n{v!r}\n" if isinstance(v, float) else f"{c}\n{v}\n" for c, v in codes), encoding="utf-8")
