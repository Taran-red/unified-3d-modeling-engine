"""A DWG or DXF drawing as a page to look at: zoom, layers, search and measuring (viewer_drawing.html).

A DWG of AutoCAD 2000, which the project's engine writes, is read by dwgread.py; any other goes through an installed converter. The drawing is only
read."""
import math
import struct
import tempfile
from collections import Counter
from pathlib import Path

from . import dwg, dwgread, tools

RUN = 400  # pieces of lines in one path: the page leaves out the paths that are out of sight
FRAMES = ("IMAGE", "OLE2FRAME")  # only their outline and name are drawn: a drawing can name any file, and none is opened
EMPTY = ("TEXT", "MTEXT", "ATTRIB", "ATTDEF", "INSERT", "VIEWPORT", "POINT")  # may have nothing to draw
UNITS = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m", 7: "km", 10: "yd"}
MADE_BY = {"AC1012": "R13", "AC1014": "R14", "AC1015": "2000", "AC1018": "2004", "AC1021": "2007", "AC1024": "2010", "AC1027": "2013", "AC1032": "2018"}


def _as_dxf(path: Path, tmp: Path) -> Path:
    out, why = tmp / f"{path.stem}.dxf", None
    with path.open("rb") as f:
        mark = f.read(6).decode("ascii", "replace")
    if not mark.startswith("AC"):
        raise ValueError(f"{path.name} is no DWG file")
    if mark == "AC1015":
        try:
            dwgread.to_dxf(path, out)
            return out
        except (ValueError, KeyError, IndexError, struct.error) as e:
            why = f"the project's own reader, which is made for the files of its own engine, stopped at: {e}"
    why = why or f"it was saved in the format of AutoCAD {MADE_BY.get(mark, mark)}, and the project's own reader knows that of AutoCAD 2000"
    other = dwg.installed()
    if other is None:
        raise ValueError(f"{path.name} can't be opened: {why}. A converter opens it: {tools.INSTALL} libredwg, or ODA File Converter. Or save it as DXF")
    try:
        dwg._convert([path], tmp, "DXF", other)
    except OSError as e:
        raise ValueError(f"{path.name} can't be opened: {why}; and {e}") from e
    return out


def _open(path: Path):
    from ezdxf import DXFError, recover
    with tempfile.TemporaryDirectory(prefix="unified-3d-view-") as tmp:
        source = path if path.suffix.lower() == ".dxf" else _as_dxf(path, Path(tmp))
        try:
            return recover.readfile(source)[0]
        except (DXFError, OSError) as e:
            raise ValueError(f"{path.name} can't be read: {e}") from e


def _points(kind, shape):
    """The corners and curve points of one shape, for its extent."""
    if kind == "point":
        return [shape]
    if kind == "lines":
        return [p for s in shape for p in ((s[0], s[1]), (s[2], s[3]))]
    if kind == "filled-polygon":
        return shape
    commands = shape if kind == "path" else [c for p in shape for c in p]
    return [c[i:i + 2] for c in commands for i in range(1, len(c), 2)]


def _path(kind, shape, num):
    if kind == "point":
        return f"M{num(*shape)}l0 0"
    if kind == "lines":
        return "".join(f"M{num(*s[:2])}L{num(*s[2:])}" for s in shape)
    if kind == "filled-polygon":
        return "M" + "L".join(num(*p) for p in shape) + "Z"
    commands = shape if kind == "path" else [c for p in shape for c in p]
    return "".join(c[0] + " ".join(num(*c[i:i + 2]) for i in range(1, len(c), 2)) for c in commands)


def _windows(layout):
    """Marks which windows of a sheet are on. A DWG has that in the flags only, and "status", which the drawing library goes by, is often wrong in a DXF too."""
    ports = list(layout.query("VIEWPORT"))
    itself = next((v for v in ports if v.dxf.get("id") == 1), None) or next((v for v in ports if v.dxf.get("status") == 1), None)  # the sheet's own
    for n, v in enumerate(ports, 2):
        v.dxf.status = 1 if v is itself else 0 if v.dxf.get("flags", 0) & 0x20000 else n


def _layout(doc, layout, layers, lost):
    from ezdxf.addons.drawing import Frontend, RenderContext, json as shapes
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration, ImagePolicy
    from ezdxf.disassemble import recursive_decompose

    class Front(Frontend):
        said = False

        def skip_entity(self, entity, msg):
            if msg != "invisible":
                lost[entity.dxftype()] += 1
                self.said = True

        def draw_viewport(self, vp):
            if vp.dxf.status > 0 and not vp.is_top_view:
                lost["VIEWPORT"] += 1
            super().draw_viewport(vp)

        def draw_entity(self, entity, properties):
            before, self.said = len(out.get_json_data()), False
            super().draw_entity(entity, properties)
            kind = entity.dxftype()
            if not self.said and (kind in FRAMES or kind not in EMPTY and len(out.get_json_data()) == before):
                lost[kind] += 1

    if not layout.is_modelspace:
        _windows(layout)
    out = shapes.CustomJSONBackend()
    Front(RenderContext(doc), out, config=Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR, image_policy=ImagePolicy.MISSING)).draw_layout(layout)
    found = []
    for e in out.get_json_data():
        p = _points(e["type"], e["geometry"])
        if p and all(math.isfinite(v) for q in p for v in q):
            found.append((e, min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)))
    if not found:
        return None
    x0, y0, x1, y1 = (f(b[i] for b in found) for f, i in ((min, 1), (min, 2), (max, 3), (max, 4)))
    digits = max(0, min(12, math.ceil(7 - math.log10(max(x1 - x0, y1 - y0, 1e-6)))))

    def num(x, y):
        return f"{round(x - x0, digits):.12g} {round(y - y0, digits):.12g}"

    items, last, pieces = [], None, 0
    for e, *_ in found:
        own, filled = e["properties"], e["type"].startswith("filled")
        style = [layers.setdefault(own["layer"], len(layers)), own["color"], own["stroke-width"], filled]
        path = _path(e["type"], e["geometry"], num)
        if not filled and last == style and pieces < RUN:
            items[-1][4] += path
            pieces += 1
        else:
            items.append([*style, path])
            last, pieces = style, 1
    texts = []
    for e in recursive_decompose(layout):
        if e.dxftype() in ("TEXT", "MTEXT", "ATTRIB"):
            says = e.plain_text() if e.dxftype() != "ATTRIB" else e.dxf.text
            at = e.dxf.insert
            if says.strip():
                texts.append([says.strip(), float(round(at.x - x0, digits)), float(round(at.y - y0, digits))])
    return {"name": layout.name, "paper": not layout.is_modelspace, "origin": [x0, y0], "size": [x1 - x0, y1 - y0], "items": items, "texts": texts}


def build(path) -> dict:
    """What the page needs of a drawing: {"name", "units", "layers": [{"name", "on"}], "layouts": [{"name", "paper", "origin", "size",
    "items": [[layer, colour, line width in mm, filled, SVG path]], "texts": [[words, x, y]]}], "not_shown": {kind: how many}}, places from "origin"."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"there is no file {path}")
    doc = _open(path)
    state = {}
    for n in doc.layers:
        state[n.dxf.name.lower()] = (n.is_on() and not n.is_frozen(), n)
        n.on()
        n.thaw()
    layers, lost = {}, Counter()
    pages = [p for p in (_layout(doc, doc.layout(n), layers, lost) for n in doc.layout_names_in_taborder()) if p]
    if not pages:
        raise ValueError(f"{path.name} holds nothing to show" + (f", only {', '.join(sorted(lost))}" if lost else ""))
    return {"name": path.name, "units": UNITS.get(doc.header.get("$INSUNITS", 0), ""),
            "layers": [{"name": state[n.lower()][1].dxf.name if n.lower() in state else n, "on": state.get(n.lower(), (True,))[0]} for n in layers],
            "layouts": pages, "not_shown": dict(lost)}
