"""Writes the DXF file of a new 2D drawing from a drafting job."""
import io

import ezdxf
import ezdxf.bbox
from ezdxf.enums import TextEntityAlignment as Align
from ezdxf.math import Vec2

UNITS = {"in": 1, "ft": 2, "mm": 4, "cm": 5, "m": 6}
ALIGN = {"left": Align.LEFT, "center": Align.CENTER, "right": Align.RIGHT, "middle_left": Align.MIDDLE_LEFT, "middle_center": Align.MIDDLE_CENTER, "middle_right": Align.MIDDLE_RIGHT}


def _said(text):
    """A text the way a TEXT holds it: %% starts a sign there."""
    return text.replace("%%", "%%%%%%")


def _size(doc, high, decimals):
    """The style of dimensions with numbers of one height."""
    name = f"Size {high:g} {decimals}".replace(".", "_")
    if name not in doc.dimstyles:
        doc.dimstyles.new(name, dxfattribs={"dimtxt": high, "dimdec": decimals, "dimasz": 0.8 * high, "dimexe": 0.4 * high, "dimexo": 0.4 * high, "dimgap": 0.35 * high,
                                            "dimtad": 1, "dimtih": 0, "dimtoh": 0, "dimtofl": 1, "dimdsep": 46, "dimzin": 0, "dimlunit": 2, "dimtxsty": "Standard"})
    return name


def _dimension(doc, space, f, on):
    a, b, at, way = Vec2(f["from"]), Vec2(f["to"]), Vec2(f["line_at"]), f["direction"]
    if way == "horizontal" and a.x > b.x or way == "vertical" and a.y > b.y or way == "aligned" and (a.x > b.x or a.x == b.x and a.y > b.y):
        a, b = b, a  # from left to right or upwards: the other way round the arrows and the number come out wrong
    style = _size(doc, f["text_height"], f.get("decimals", 0))
    if way == "aligned":
        d = space.add_aligned_dim(a, b, (b - a).normalize().orthogonal().dot(at - a), dimstyle=style, dxfattribs=on)
    else:
        d = space.add_linear_dim(at, a, b, angle=0 if way == "horizontal" else 90, dimstyle=style, dxfattribs=on)
    d.render()
    for e in d.dimension.get_geometry_block():
        if e.dxf.layer == "0":  # some programs draw these in layer 0's own colour
            e.dxf.layer = f["layer"]
    d.dimension.dxf.actual_measurement = abs((b - a).x) if way == "horizontal" else abs((b - a).y) if way == "vertical" else (b - a).magnitude


def _draw(doc, space, f, blocks):
    op, on = f["op"], {"layer": f["layer"]}
    if op == "line":
        space.add_line(f["from"], f["to"], on)
    elif op == "circle":
        space.add_circle(f["center"], f["radius"], on)
    elif op == "arc":
        space.add_arc(f["center"], f["radius"], f["from_deg"] % 360, f["to_deg"] % 360, dxfattribs=on)
    elif op == "polyline":
        space.add_lwpolyline([(p[0], p[1], p[2] if len(p) > 2 else 0) for p in f["points"]], format="xyb", close=f.get("closed", False), dxfattribs=on)
    elif op == "text":
        space.add_text(_said(f["text"]), height=f["height"], rotation=f.get("rotate_deg", 0), dxfattribs=on).set_placement(f["at"], align=ALIGN[f.get("align", "left")])
    elif op == "hatch":
        h = space.add_hatch(color=256, dxfattribs=on)
        if f.get("pattern", "SOLID") != "SOLID":
            h.set_pattern_fill(f["pattern"], color=256, scale=f.get("scale", 1))
        h.paths.add_polyline_path(f["points"], is_closed=True)
    elif op == "dimension":
        _dimension(doc, space, f, on)
    elif op == "insert":
        block, size = blocks[f["block"].lower()], f.get("scale", 1)
        i = space.add_blockref(block["name"], f["at"], {**on, "rotation": f.get("rotate_deg", 0), "xscale": size, "yscale": size, "zscale": size})
        i.add_auto_attribs({a["tag"]: _said(f.get("attributes", {}).get(a["tag"], a.get("text", ""))) for a in block.get("attributes", [])})
        for a in i.attribs:
            if a.dxf.layer == "0":  # what a block has on layer 0 goes on the layer of its insert, but some programs forget that for attributes
                a.dxf.layer = f["layer"]


def write(job):
    """The bytes of the DXF file."""
    doc = ezdxf.new("R2010", setup=["linetypes"])
    doc.units = UNITS[job["units"]]
    doc.header["$MEASUREMENT"] = int(job["units"] in ("mm", "cm", "m"))
    for x in job.get("layers", []):
        doc.layers.add(x["name"], color=x.get("color", 7), linetype=x.get("linetype", "Continuous"), lineweight=round(x["lineweight_mm"] * 100) if "lineweight_mm" in x else -3)
    blocks = {b["name"].lower(): b for b in job.get("blocks", [])}
    made = {b["name"]: doc.blocks.new(b["name"]) for b in job.get("blocks", [])}
    for b in job.get("blocks", []):  # before anything is drawn: a block may stand in one that comes before it
        for a in b.get("attributes", []):
            made[b["name"]].add_attdef(a["tag"], a["at"], _said(a.get("text", "")), height=a["height"], dxfattribs={"layer": a.get("layer", "0")})
    for b in job.get("blocks", []):
        for f in b["features"]:
            _draw(doc, made[b["name"]], f, blocks)
    for f in job["features"]:
        _draw(doc, doc.modelspace(), f, blocks)
    m = doc.modelspace()
    box = ezdxf.bbox.extents(m, fast=True)
    if box.has_data:
        doc.set_modelspace_vport(height=max(box.size.y, box.size.x / 1.6) * 1.05, center=(box.center.x, box.center.y))  # it opens with everything in sight
        doc.header["$LTSCALE"] = 4 * max(box.size.x / 400, box.size.y / 277)  # dashes that show when the drawing is on an A3 sheet
        m.dxf.extmin, m.dxf.extmax = box.extmin, box.extmax
    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode("utf-8", errors="surrogateescape")
