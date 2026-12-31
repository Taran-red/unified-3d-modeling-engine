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
KINDS = {1: "TEXT", 18: "CIRCLE", 34: "VIEWPORT", 44: "MTEXT", 77: "LWPOLYLINE", 78: "HATCH"}
LAYER, STYLE, LTYPE, BLOCK, BEGIN, END = 51, 53, 57, 49, 4, 5
WEIGHTS = (0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211)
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

    def flat(self):
        """An extrusion or thickness that is what it usually is."""
        need(self.take(1) == 1, "something that doesn't lie flat")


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


def _entity(kind, b):
    """The DXF codes of an entity, after those that all have; and whether it names a text style."""
    if kind == "LWPOLYLINE":
        flags = b.short()
        need(not flags & (1 | 32), "a polyline out of its plane or with widths")
        wide, high, thick = (b.real() if flags & k else 0.0 for k in (4, 8, 2))
        n = b.long()
        bent = b.long() if flags & 16 else 0
        need(n > 0 and bent in (0, n) and high == thick == 0, "the points of a polyline")
        at = [tuple(b.doubles(2))]
        for _ in range(n - 1):
            at.append((b.near(at[-1][0]), b.near(at[-1][1])))
        bends = b.reals(bent) or [0.0] * n
        out = [(90, n), (70, (1 if flags & 512 else 0) | (128 if flags & 256 else 0)), (43, wide)]
        for (x, y), k in zip(at, bends):
            out += [(10, x), (20, y), *([(42, k)] if k else [])]
        return out, False
    if kind == "CIRCLE":
        x, y, z, r = b.reals(4)
        b.flat()
        b.flat()
        need(r > 0, "a circle without a size")
        return [(10, x), (20, y), (30, z), (40, r)], False
    if kind == "TEXT":
        skip = b.take(8)
        if not skip & 1:
            b.double()
        x, y = b.doubles(2)
        ax, ay = (x, y) if skip & 2 else (b.near(x), b.near(y))
        b.flat()
        b.flat()
        lean = 0.0 if skip & 4 else b.double()
        turn = 0.0 if skip & 8 else b.double()
        high = b.double()
        wide = 1.0 if skip & 16 else b.double()
        said = b.text()
        made, along, up = (0 if skip & k else b.short() for k in (32, 64, 128))
        need(high > 0 and wide > 0, "words without a size")
        return [(10, x), (20, y), (30, 0.0), (40, high), (1, said), (50, math.degrees(turn)), (41, wide), (51, math.degrees(lean)), (71, made),
                (72, along), (11, ax), (21, ay), (31, 0.0), (73, up)], True
    if kind == "MTEXT":
        x, y, z = b.reals(3)
        need(b.reals(3) == [0, 0, 1], "words out of their plane")
        dx, dy, _ = b.reals(3)
        wide, high = b.reals(2)
        held, runs = b.short(), b.short()
        b.reals(2)
        said = b.text()
        b.short()
        b.real()
        b.take(1)
        need(high > 0 and math.hypot(dx, dy) > 0, "words without a size")
        return [(10, x), (20, y), (30, z), (40, high), (41, wide), (71, held), (72, runs), (1, said), (50, math.degrees(math.atan2(dy, dx)))], True
    if kind == "HATCH":
        need(b.real() == 0 and b.reals(3) == [0, 0, 1], "a filled area out of its plane")
        name, full = b.text(), b.take(1)
        b.take(1)
        need(full, "a pattern where only full areas are known")
        n = b.long()
        out = [(2, name), (70, 1), (71, 0), (91, n)]
        for _ in range(n):
            way = b.long()
            need(way & 2, "a filled area whose outline is no polyline")
            bent, closed, count = b.take(1), b.take(1), b.long()
            out += [(92, way), (72, bent), (73, closed), (93, count)]
            for _ in range(count):
                x, y = b.doubles(2)
                out += [(10, x), (20, y), *([(42, b.real())] if bent else [])]
            need(b.long() == 0, "a filled area that belongs to other things")
            out.append((97, 0))
        out += [(75, b.short()), (76, b.short())]
        for _ in range(b.long()):
            b.doubles(2)
        return [*out, (98, 0)], False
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
    return [(10, x), (20, y), (30, z), (40, wide), (41, high), (12, cx), (22, cy), (45, view_high), (90, flags)], False


def read(path):
    """{"units", "linetypes": {name: dashes}, "layers": {name: colour}, "entities": [(kind, on the layout, its DXF codes)]}"""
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

    names, tables = {}, {LAYER: {}, STYLE: {}, LTYPE: {}}
    blocks = {}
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
            b.take(2)
            b.reals(3)
            b.take(8)
            b.real()
            tables[STYLE][name], names[h] = b.text(), (STYLE, name)
            b.text()
        elif kind == LAYER:
            name = _entry(b)
            b.short()
            tables[LAYER][name], names[h] = b.short(), (LAYER, name)
        elif kind == BLOCK:
            name = _entry(b)
            b.take(5)
            b.reals(3)
            b.text()
            need(b.take(8) == 0, "a drawing inside the drawing")
            b.text()
            b.raw(b.long())
            _end(b, refs, h)
            _, _, _, begin, first, last, stop, _ = (b.handle(h) for _ in range(8))
            blocks[name] = (begin, first, last, stop)
        else:
            continue
        need(kind == BLOCK or b.at == refs, f"object {h:X} is longer or shorter than it says")
    need(set(blocks) == {"*Model_Space", "*Paper_Space"}, "the two spaces it has to have")

    entities, seen = [], set()
    for space, (begin, first, last, stop) in blocks.items():
        need(objects.get(begin, (0,))[0] == BEGIN and objects.get(stop, (0,))[0] == END, "the start and end of a space")
        paper, now, before = space == "*Paper_Space", first, 0
        while now:
            need(now in objects and now not in seen, f"the row of its things breaks at {now:X}")
            seen.add(now)
            number, b, refs = objects[now]
            need(number in KINDS, f"an object of kind {number}, which no drawing of this project has")
            kind = KINDS[number]
            need(b.take(1) == 0 and b.take(2) == (1 if paper else 2) and b.long() == 0, f"where {kind} {now:X} belongs")
            beside, colour, scale, line, plot = b.take(1), b.short(), b.real(), b.take(2), b.take(2)
            hidden, weight = b.short(), b.take(8)
            need(plot == 0 and hidden == 0 and scale == 1, f"{kind} {now:X} is hidden or drawn in another way")
            codes, styled = _entity(kind, b)
            _end(b, refs, now)
            b.handle(now)
            back, on = (now - 1, now + 1) if beside else (b.handle(now), b.handle(now))
            need(back == before, f"what comes before {now:X}")
            layer = names.get(b.handle(now), (0, ""))
            need(layer[0] == LAYER, f"the layer of {now:X}")
            linetype = {0: "ByLayer", 1: "ByBlock", 2: "Continuous"}.get(line)
            if linetype is None:
                of = names.get(b.handle(now), (0, ""))
                need(of[0] == LTYPE, f"the line type of {now:X}")
                linetype = of[1]
            own = [(8, layer[1]), (6, linetype), (62, colour), *([(370, WEIGHTS[weight])] if weight < len(WEIGHTS) else [])]
            if styled:
                of = names.get(b.handle(now), (0, ""))
                need(of[0] == STYLE, f"the text style of {now:X}")
                codes = [*codes, (7, of[1])]
            if kind == "VIEWPORT":
                codes = [*codes, (69, 1 + sum(k == "VIEWPORT" for k, _, _ in entities))]
                [b.handle(now) for _ in range(4)]
            need(b.size - b.at < 8, f"{kind} {now:X} has more in it than it should")
            entities.append((kind, paper, own + codes))
            before = now
            if now == last:
                break
            now = on
        need(before == last, "the end of a space")
    things = {h for h, (kind, _, _) in objects.items() if kind in KINDS}
    need(things == seen, f"{len(things - seen)} things that belong to no space")
    return {"units": units, "linetypes": tables[LTYPE], "layers": tables[LAYER], "entities": entities}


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


def to_dxf(source, out):
    """Writes what read() finds as a plain DXF."""
    d, codes = read(source), []

    def add(*pairs):
        codes.extend(pairs)
    add((0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, "AC1015"), (9, "$INSUNITS"), (70, d["units"]), (0, "ENDSEC"), (0, "SECTION"), (2, "TABLES"))
    add((0, "TABLE"), (2, "LTYPE"))
    for name, dashes in d["linetypes"].items():
        add((0, "LTYPE"), (2, name), (70, 0), (3, ""), (72, 65), (73, len(dashes)), (40, sum(map(abs, dashes))), *((49, v) for v in dashes))
    add((0, "ENDTAB"), (0, "TABLE"), (2, "LAYER"))
    for name, colour in d["layers"].items():
        add((0, "LAYER"), (2, name), (70, 0), (62, colour), (6, "Continuous"))
    add((0, "ENDTAB"), (0, "ENDSEC"), (0, "SECTION"), (2, "ENTITIES"))
    for kind, paper, own in d["entities"]:
        add((0, kind), *([(67, 1)] if paper else []), *own)
    add((0, "ENDSEC"), (0, "EOF"))
    Path(out).write_text("".join(f"{c}\n{v!r}\n" if isinstance(v, float) else f"{c}\n{v}\n" for c, v in codes), encoding="utf-8")
