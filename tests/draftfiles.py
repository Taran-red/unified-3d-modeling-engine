"""DXF files to change in the tests: written by ezdxf, then roughened to look like other programs' (padded codes, CRLF, comments)."""
import io
import random
import re

import ezdxf

VERSIONS = ("R12", "R2000", "R2007", "R2018")


def base(version="R2010", rough=False):
    """A small plan with one of everything the changes work on. Returns (bytes, {name: handle})."""
    doc = ezdxf.new(version, setup=True)
    r12 = version == "R12"
    for name, colour in (("Walls", 7), ("Doors", 3), ("Text", 2), ("Fill", 8), ("Sizes", 4), ("Räume", 5)):
        doc.layers.add(name, color=colour)
    b = doc.blocks.new("Door 900", base_point=(0, 0))
    b.add_line((0, 0), (0, 900), dxfattribs={"layer": "0"})
    b.add_arc((0, 0), 900, 0, 90, dxfattribs={"layer": "Doors"})
    b.add_attdef("NUMBER", (300, 300), "D?", height=150, dxfattribs={"layer": "Text"})
    t = doc.blocks.new("Title")
    t.add_line((0, 0), (180, 0))
    t.add_attdef("REV", (10, 5), "A", height=3)
    t.add_attdef("DATE", (60, 5), "", height=3)
    m, h = doc.modelspace(), {}

    def on(layer, **more):
        return {"layer": layer, **more}
    h["wall"] = m.add_line((0, 0), (6000, 0), on("Walls")).dxf.handle
    h["column"] = m.add_circle((3000, 2000), 200, on("Walls")).dxf.handle
    h["bend"] = m.add_arc((6000, 2000), 1000, 270, 90, dxfattribs=on("Walls")).dxf.handle
    h["name"] = m.add_text("Workshop %%c40", height=250, dxfattribs=on("Text")).set_placement((3000, 3000), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER).dxf.handle
    h["old"] = m.add_polyline2d([(0, 5000, 0.5), (1000, 5000, 0), (1000, 6000, 0)], format="xyb", dxfattribs=on("Walls")).dxf.handle
    ins = m.add_blockref("Door 900", (1000, 0), on("Doors", rotation=90))
    ins.add_auto_attribs({"NUMBER": "D1"})
    h["door"] = ins.dxf.handle
    ins = m.add_blockref("Door 900", (4000, 0), on("Doors"))
    ins.add_auto_attribs({"NUMBER": "D2"})
    h["door2"] = ins.dxf.handle
    h["patch"] = m.add_solid([(0, 0), (100, 0), (0, 100), (100, 100)], on("Fill")).dxf.handle
    h["dot"] = m.add_point((50, 50), on("Fill")).dxf.handle
    p = doc.layout("Layout1") if not r12 else doc.layout("Layout1")
    ins = p.add_blockref("Title", (10, 10), on("0"))
    ins.add_auto_attribs({"REV": "A", "DATE": "2026-01-01"})
    h["title"] = ins.dxf.handle
    dim = m.add_linear_dim(base=(0, -800), p1=(0, 0), p2=(6000, 0), dimstyle="EZDXF" if "EZDXF" in doc.dimstyles else "Standard", override={"dimtxt": 200}, dxfattribs=on("Sizes"))
    dim.render()
    h["size"] = dim.dimension.dxf.handle
    if not r12:
        room = m.add_lwpolyline([(0, 0, 0), (6000, 0, 0), (6000, 1000, 1), (6000, 3000, 0), (6000, 4000, 0), (0, 4000, 0)], format="xyb", close=True, dxfattribs=on("Walls"))
        h["room"] = room.dxf.handle
        h["mirrored"] = m.add_lwpolyline([(-7000, 0), (-8000, 0), (-8000, 500)], dxfattribs=on("Walls", extrusion=(0, 0, -1))).dxf.handle
        hatch = m.add_hatch(color=8, dxfattribs=on("Fill"))
        hatch.set_pattern_fill("ANSI31", scale=20)
        path = hatch.paths.add_polyline_path([(2000, 500), (2600, 500, 0.3), (2600, 900), (2000, 900)], is_closed=True)
        outline = m.add_lwpolyline([(2000, 500), (2600, 500, 0, 0, 0.3), (2600, 900), (2000, 900)], close=True, dxfattribs=on("Fill"))
        hatch.associate(path, [outline])
        h["hatch"], h["outline"] = hatch.dxf.handle, outline.dxf.handle
        edges = m.add_hatch(color=1, dxfattribs=on("Fill"))
        e = edges.paths.add_edge_path()
        e.add_line((0, 8000), (1000, 8000))
        e.add_arc((1000, 8500), 500, 270, 90, ccw=True)
        e.add_line((1000, 9000), (0, 9000))
        e.add_arc((0, 8500), 500, 270, 90, ccw=False)
        h["edges"] = edges.dxf.handle
        h["note"] = m.add_mtext(r"{\fArial|b0|i0;Paint \C1;shop}\PLevel 2 of the\~north \S1/2; hall", on("Text", char_height=200, insert=(500, 3500), width=3000)).dxf.handle
        h["oval"] = m.add_ellipse((8000, 0), major_axis=(500, 100), ratio=0.4, start_param=0, end_param=4, dxfattribs=on("Walls")).dxf.handle
        h["curve"] = m.add_open_spline([(9000, 0), (9500, 400), (10000, -400), (10500, 0)], dxfattribs=on("Räume")).dxf.handle
        h["arrow"] = m.add_leader([(100, 100), (300, 300), (500, 300)], dxfattribs=on("Text")).dxf.handle
        doc.groups.new("walls").extend([m.query("LINE").first, m.query("CIRCLE").first])
        doc.appids.add("OTHER_CAD")
        doc.entitydb[h["column"]].set_xdata("OTHER_CAD", [(1000, "steel"), (1011, (3000.0, 2000.0, 0.0)), (1010, (1.0, 2.0, 0.0))])
    s = io.StringIO()
    doc.write(s)
    data = s.getvalue().encode("utf-8" if doc.dxfversion >= "AC1021" else "cp1252", errors="dxfreplace")
    return (roughen(data) if rough else data), h


def roughen(data):
    """The same drawing as another program would write it."""
    lines = data.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    out = [b"999", b"made by another program"]
    for code, value in zip(lines[::2], lines[1::2]):
        value = re.sub(rb"^(-?\d+\.\d+?)0*$", rb"\1", value) if 10 <= int(code) < 60 else value
        out += [code.strip().rjust(3), value]
    return b"\r\n".join(out) + b"\r\n"


def load(data):
    from ezdxf import recover
    doc, auditor = recover.read(io.BytesIO(data))
    assert not auditor.errors, [e.message for e in auditor.errors][:5]
    return doc


def records(data):
    """Everything between one code 0 and the next, as bytes."""
    lines, out = data.split(b"\n"), []
    for code, value in zip(lines[::2], lines[1::2]):
        if code.strip() == b"0":
            out.append([])
        if out:
            out[-1].append(code + b"\n" + value)
    return [b"\n".join(r) for r in out]


def random_job(seed):
    """A new drawing with a random number of everything a job can draw, in blocks too."""
    import math
    import random
    r = random.Random(seed)
    near = lambda: [round(r.uniform(-5000, 5000), r.choice((0, 1, 4))) for _ in "xy"]  # noqa: E731
    size = lambda a, b: round(r.uniform(a, b), 2)  # noqa: E731
    layers = [{"name": n, "color": r.randrange(1, 256), **({"linetype": r.choice(("CENTER", "DASHED", "HIDDEN", "PHANTOM", "DOT", "CONTINUOUS"))} if r.random() < 0.5 else {}),
               **({"lineweight_mm": r.choice((0.13, 0.25, 0.5, 1.4))} if r.random() < 0.5 else {})} for n in r.sample(["Walls", "Doors", "Räume", "Axes", "Notes", "Fill 2"], 4)]
    on = lambda: r.choice(layers)["name"]  # noqa: E731
    said = lambda: r.choice(("Workshop", "Ø 40 ±0.1", "100 %% full", "%%c", "Größe 5", "a\\P{b}", "20°"))  # noqa: E731

    def shape(op):
        f = {"op": op, "layer": on()}
        if op == "line":
            f |= {"from": near(), "to": near()}
        elif op == "circle":
            f |= {"center": near(), "radius": size(5, 900)}
        elif op == "arc":
            a = size(-400, 400)
            f |= {"center": near(), "radius": size(5, 900), "from_deg": a, "to_deg": a + size(5, 350)}
        elif op == "polyline":
            f |= {"points": [near() + ([size(-1, 1)] if r.random() < 0.4 else []) for _ in range(r.randrange(3, 8))], "closed": r.random() < 0.5}
        elif op == "text":
            f |= {"at": near(), "text": said(), "height": size(20, 300), "align": r.choice(("left", "center", "right", "middle_left", "middle_center", "middle_right")), "rotate_deg": r.choice((0, 90, 33.3))}
        elif op == "hatch":
            (x, y), w, n = near(), size(100, 900), r.randrange(3, 7)
            f |= {"points": [[round(x + w * math.cos(2 * math.pi * k / n), 3), round(y + w * math.sin(2 * math.pi * k / n), 3)] for k in range(n)]}
            f |= r.choice(({}, {"pattern": "SOLID"}, {"pattern": r.choice(("ANSI31", "ANSI32", "ANSI37", "AR-CONC", "EARTH", "NET", "BRICK")), "scale": size(20, 60)}))
        elif op == "dimension":
            a, b = near(), near()
            f |= {"from": a, "to": b, "line_at": near(), "direction": r.choice(("horizontal", "vertical", "aligned")), "text_height": size(20, 300), "decimals": r.randrange(5)}
        return f
    simple = ["line", "circle", "arc", "polyline", "text", "hatch"]
    door = {"name": "Door 900", "features": [shape(op) for op in r.sample(simple, 3)], "attributes": [{"tag": "NUMBER", "at": near(), "height": size(20, 200), "text": "D?"}, {"tag": "FIRE", "at": near(), "height": 50, "layer": on()}]}
    pair = {"name": "Räder", "features": [shape("circle"), {"op": "insert", "layer": on(), "block": "door 900", "at": near(), "rotate_deg": 90, "scale": 0.5, "attributes": {"NUMBER": "D7"}}]}
    inserts = [{"op": "insert", "layer": on(), "block": b, "at": near(), **({"rotate_deg": size(-300, 300), "scale": size(0.2, 3)} if r.random() < 0.7 else {}),
                **({"attributes": {"NUMBER": said()}} if b == "Door 900" and r.random() < 0.7 else {})} for b in ("Door 900", "Door 900", "RÄDER")]
    things = [shape(op) for op in (*simple, "dimension", "dimension", *r.choices((*simple, "dimension"), k=6))] + inserts
    r.shuffle(things)
    return {"schema_version": 1, "job_id": f"t-draft-{seed}", "document_type": "drafting", "description": "A random drawing", "units": r.choice(("mm", "cm", "m", "in", "ft")), "layers": layers, "blocks": [pair, door],
            "features": [{"id": f"f{i}", **f} for i, f in enumerate(things)], "outputs": {"model": "random.dxf"}}


def random_edits(seed, version="R2010", rough=False, most=9):
    """(file, job, the file with the job's changes): random changes to the small plan, later ones often to things that earlier ones made."""
    import dxfedit
    rng = random.Random(seed)
    data, h = base(version, rough)
    layers, fs, now = [{"name": "New", "color": 1}], [], data
    spot = lambda far=9000: [round(rng.uniform(-far, far), rng.choice((0, 1, 3))) for _ in "xy"]  # noqa: E731

    def select():
        way = rng.randrange(6)
        if way == 0:
            return {"layer": rng.choice(["Walls", "Doors", "Text", "Fill", "New", ["Walls", "New"]])}
        if way == 1:
            return {"type": rng.choice(["LINE", "CIRCLE", "ARC", "TEXT", "INSERT", "POINT", ["LINE", "INSERT"]])}
        if way == 2:
            return {"block": "Door 900"}
        if way == 3:
            return {"handle": rng.choice([h["wall"], h["column"], h["bend"], h["door"], h["door2"], h["name"]])}
        x, y = spot()
        return {"window": [x, y, x + rng.choice((3000, 9000, 20000)), y + rng.choice((3000, 9000, 20000))]}
    for k in range(60):
        op, i = rng.choice(["move", "copy", "copy", "rotate", "delete", "change_layer", "replace_text", "set_attribute", "set_attribute", "insert", "text", "line"]), {"id": f"f{k}"}
        f = {"move": lambda: {"select": select(), "by": spot()}, "copy": lambda: {"select": select(), "by": spot(), "times": rng.choice((1, 1, 2, 3))},
             "rotate": lambda: {"select": select(), "about": spot(), "angle_deg": rng.choice((90, -90, 180, 33.5, -7))}, "delete": lambda: {"select": select()},
             "change_layer": lambda: {"select": select(), "layer": rng.choice(["New", "Walls", "Text"])},
             "replace_text": lambda: {"select": {"text": rng.choice(["Work*", "*shop*", "Note*"])}, "find": rng.choice(["shop", "Work", "o"]), "replace": rng.choice(["hall", "Größe ", "5 %"])},
             "set_attribute": lambda: {"select": rng.choice([{"block": "Door 900"}, {**select(), "block": "Door 900"}]), "tag": "NUMBER", "value": rng.choice(["D7", "Ä 1", "D-08 EI30"])},
             "insert": lambda: {"layer": rng.choice(["Doors", "New"]), "block": "Door 900", "at": spot(), "rotate_deg": rng.choice((0, 90, 41)), "attributes": {"NUMBER": f"N{k}"}},
             "text": lambda: {"layer": "New", "at": spot(), "text": f"Note {k} shop", "height": rng.choice((100, 250))}, "line": lambda: {"layer": "New", "from": spot(), "to": spot()}}[op]()
        new = [*fs, {**i, "op": op, **f}]
        try:
            if "select" in f:
                f["expect"] = new[-1]["expect"] = len(dxfedit.choose(dxfedit.Drawing(now), f["select"]))
                if not f["expect"]:
                    continue
            now, fs = dxfedit.apply(data, {"layers": layers, "features": new})[0], new
        except dxfedit.EditError:  # nothing fits, or it is a kind that can't be changed so
            continue
        if len(fs) == most:
            break
    return data, {"layers": layers, "features": fs}, now
