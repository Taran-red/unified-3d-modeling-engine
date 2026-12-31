"""Pictures of a DXF drawing: an SVG page for the model space and for every layout that has something on it, and, for a changed drawing, pages that show what is
different: red for what was there, green for what is there now, grey for the rest. Also the list of those differences."""
import colorsys
import csv
import html
import re

from ezdxf.addons.drawing import Frontend, RenderContext, layout, svg
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration, LineweightPolicy
from ezdxf.addons.drawing.properties import LayoutProperties
from ezdxf.lldxf.tagwriter import TagCollector

LONG, SHORT, EDGE, TOP = 420, 297, 10, 16  # mm: a page is A3, lying or standing
GREY, FILL, RED, GREEN = "#b4b4b4", "#e8e8e8", "#d11d1d", "#0b8a2f"
MOST = 12  # pages of one kind
TIES = {5, 105, 330, 340, 350, 360, 102, 100}


def _tags(e, renamed):
    """What a thing is, without its ties to others."""
    out = []
    for x in [e, *getattr(e, "attribs", []), *(getattr(e, "vertices", []) if e.dxftype() == "POLYLINE" else [])]:
        for tag in TagCollector.dxftags(x, "AC1032"):
            if tag[0] not in TIES:
                out.append((tag[0], renamed.get(str(tag[1]).lower(), str(tag[1]).lower()) if tag[0] == 8 else repr(tag[1])))
    return tuple(out)


def _things(doc):
    return [(where.name, e) for where in doc.layouts for e in where if e.dxftype() != "VIEWPORT"]


def differences(was, now, named, renamed=()):
    """[(what, layout, before, after)]: what is "added", "changed" or "deleted"; named: do the files' things have handles of their own; renamed: {old layer name: new}."""
    names = {k.lower(): v.lower() for k, v in dict(renamed).items()}
    a, b = _things(was), _things(now)
    if named:
        old, new = {e.dxf.handle: (w, e) for w, e in a}, {e.dxf.handle: (w, e) for w, e in b}
        out = [("deleted", w, e, None) for h, (w, e) in old.items() if h not in new]
        for h, (w, e) in new.items():
            if h not in old:
                out.append(("added", w, None, e))
            elif _tags(old[h][1], names) != _tags(e, {}):
                out.append(("changed", w, old[h][1], e))
        return out
    left = {}
    for w, e in a:
        left.setdefault((w, _tags(e, names)), []).append(e)
    out = []
    for w, e in b:
        same = left.get((w, _tags(e, {})))
        if same:
            same.pop()
        else:
            out.append(("added", w, None, e))
    return out + [("deleted", w, e, None) for (w, _), es in left.items() for e in es]


def _dark(colour):
    """A colour that shows on white paper: yellow lines on a black screen are fine, on paper nobody sees them."""
    m = re.fullmatch(r"#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?", colour)
    if not m:
        return colour
    r, g, b = (int(m[1][i:i + 2], 16) / 255 for i in (0, 2, 4))
    bright = 0.299 * r + 0.587 * g + 0.114 * b
    if bright <= 0.5 or min(r, g, b) > 0.97:  # white is left: it hides what is under it
        return colour
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return "#" + "".join(f"{round(255 * c):02x}" for c in colorsys.hsv_to_rgb(h, s, v * 0.5 / bright)) + (m[2] or "")


def _page(draws, title, marks):
    """The SVG of one page; draws: [(doc, name of a layout, which things or None, colour or None)]."""
    backend = svg.SVGBackend()
    for doc, name, keep, colour in draws:
        space, ctx = doc.modelspace() if name == "Model" else doc.layout(name), RenderContext(doc)
        look = LayoutProperties.modelspace()
        look.set_colors("#ffffff")
        front = Frontend(ctx, backend, config=Configuration(background_policy=BackgroundPolicy.WHITE, lineweight_policy=LineweightPolicy.ABSOLUTE, min_lineweight=3))  # 1/300 inch

        def paint(e, properties, colour=colour):
            area = e.dxftype() in ("HATCH", "MPOLYGON") and e.dxf.get("solid_fill", 0)
            properties.color = (FILL if area and colour == GREY else colour) or (properties.color if area else _dark(properties.color))
        front.push_property_override_function(paint)
        front.draw_layout(space, finalize=False, filter_func=keep, layout_properties=look)
    backend.finalize()
    box = backend.player().bbox()
    if not box.has_data:
        return None
    wide = box.size.x >= box.size.y
    page = layout.Page(*((LONG, SHORT) if wide else (SHORT, LONG)), layout.Units.mm, layout.Margins(TOP, EDGE, EDGE, EDGE))
    text = backend.get_string(page, settings=layout.Settings(fit_page=True), xml_declaration=False)
    view = float(re.search(r'viewBox="0 0 ([\d.]+)', text)[1]) / page.width
    o, x = (backend.transformation_matrix.transform(p) for p in ((0, 0, 0), (1, 0, 0)))
    place = f"{(x.x - o.x) / view:.12g} {o.x / view:.9g} {o.y / view:.9g}"  # mm of paper for 1 of the drawing, and where its (0, 0) is
    words = [(EDGE, title, "#000000"), *marks]
    legend = "".join(f'<text x="{x * view:.0f}" y="{9 * view:.0f}" font-size="{4 * view:.0f}" font-family="Arial, Helvetica, sans-serif" fill="{c}">{html.escape(w)}</text>' for x, w, c in words)
    return text.replace("<svg ", f'<svg data-place="{place}" ', 1).replace("</svg>", legend + "</svg>")


def _file(name, taken):
    base = "drawing-" + (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "layout")
    k = next(k for k in range(1, 9999) if (base if k == 1 else f"{base}-{k}") not in taken)
    taken.add(base if k == 1 else f"{base}-{k}")
    return (base if k == 1 else f"{base}-{k}") + ".svg"


def draw(folder, now, was=None, found=()):
    """Writes the pages of the drawing `now`; with `was` and what differences() found, those of the changes come first. Returns [{"name", "file", "kind", "layout"}]."""
    views, taken = [], set()
    named = [w.name for w in now.layouts if any(e.dxftype() != "VIEWPORT" for e in w)]

    def put(name, kind, where, text):
        if text:
            views.append({"name": name, "file": _file(name, taken), "kind": kind, "layout": where})
            (folder / views[-1]["file"]).write_text(text, encoding="utf-8")
    where = list(dict.fromkeys(w for _, w, _, _ in found))
    for name in sorted(where, key=lambda n: n != "Model")[:MOST]:
        gone, new = {id(b) for _, w, b, _ in found if w == name and b is not None}, {id(a) for _, w, _, a in found if w == name and a is not None}
        title = f"Changes: {'model space' if name == 'Model' else name}"
        put(f"Changes {'' if name == 'Model' else name}".strip(), "changes", name, _page(
            [(now, name, lambda e, new=new: id(e) not in new, GREY), (was, name, lambda e, gone=gone: id(e) in gone, RED), (now, name, lambda e, new=new: id(e) in new, GREEN)],
            title, [(150, "red: as it was", RED), (195, "green: as it is now", GREEN), (245, "grey: not changed", "#808080")]))
    for name in named[:MOST]:
        put("Model" if name == "Model" else f"Layout {name}", "drawing", name, _page([(now, name, None, None)], "Model space" if name == "Model" else f"Layout {name}", []))
    return views


def says(e):
    """The words of a text, or of a block's attributes."""
    if e.dxftype() == "MTEXT":
        return " ".join(e.plain_text(fast=False).split())
    if e.dxftype() == "TEXT":
        return e.plain_text()
    return "; ".join(f"{a.dxf.tag}={a.plain_text()}" for a in e.attribs) if e.dxftype() == "INSERT" else ""


def write_list(path, found):
    """changes.csv: one row for everything that is different."""
    rows = []
    for what, where, a, b in found:
        e = b or a
        rows.append([what, e.dxftype(), e.dxf.layer, e.dxf.handle, "Model space" if where == "Model" else where, says(a) if a is not None else "", says(b) if b is not None else "", ])
    order = {"deleted": 0, "changed": 1, "added": 2}
    rows.sort(key=lambda r: (order[r[0]], int(r[3], 16)))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Change", "Type", "Layer", "Handle", "Space", "Said before", "Says now"])
        w.writerows(rows)
