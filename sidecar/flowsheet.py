"""A flow diagram's sheet: equipment and numbered streams laid out from left to right as on a P&ID (pid.py), below them the table of the streams, and a title
block. flowcheck.py reads it back without this file."""
import csv
import json
import math
import sys
from datetime import date
from pathlib import Path
from xml.dom import minidom

sys.path.append(str(Path(__file__).resolve().parent.parent / "blender"))
import paper as papers  # noqa: E402
import pid  # noqa: E402

TITLE_H, BLOCK_W = 20.0, 180.0  # mm
ROW, HEAD = 4.6, 2.5  # the table's rows and its words, mm
LEFT, LEAST = 36.0, 15.0  # its first column, and how narrow the others may be
APART = 4.0  # between two tables, and above the first
CSS = pid.CSS + """
.blender-mcp-stream-table path { fill: none; stroke: #000; stroke-width: 0.18; }
.blender-mcp-stream-table path.head { stroke-width: 0.5; }
.blender-mcp-stream-table text { font-family: Arial, sans-serif; font-size: 2.5px; fill: #000; text-anchor: middle; }
.blender-mcp-stream-table text.label { text-anchor: start; }
.blender-mcp-stream-table text.number { font-weight: bold; }
.blender-mcp-title path { fill: none; stroke: #000; stroke-width: 0.2; }
.blender-mcp-title path.frame { stroke-width: 0.5; }
.blender-mcp-title text { font-family: Arial, sans-serif; font-size: 2.8px; fill: #000; }
.blender-mcp-title .label { font-size: 1.8px; fill: #555; }
"""
FIELDS = [[("project", "Project"), ("client", "Client")], [("title", "Drawing"), ("number", "Number")], [("drawn_by", "Drawn by"), ("checked_by", "Checked by"), ("date", "Date"), ("revision", "Rev."), ("sheet", "Sheet")]]
NOTE = "Not to scale. Arrows: direction of flow. Numbers in diamonds: the streams in the table. Lines that cross with a gap aren't joined."
THIN = " Thin lines: utilities."


def said(v):
    """A flow, a temperature or a pressure in words: four figures or more, no needless zeros."""
    if v is None:
        return "-"
    places = max(0, 3 - math.floor(math.log10(abs(v)))) if v else 0
    text = f"{v:.{min(places, 6)}f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text) or "0"


def total(s):
    return sum(s["components_kg_h"].values()) if "components_kg_h" in s else s.get("flow_kg_h")


def rows(job):
    """The table: [[what a row says, then a word for each stream]]."""
    streams = job["streams"]
    components = list(dict.fromkeys(c for s in streams for c in s.get("components_kg_h", {})))
    out = [["Stream", *(s["number"] for s in streams)], ["Name", *(s["name"] for s in streams)]]
    if any("phase" in s for s in streams):
        out.append(["Phase", *(s.get("phase", "-") for s in streams)])
    for key, label in (("temperature_c", "Temperature, °C"), ("pressure_barg", "Pressure, bar(g)")):
        if any(key in s for s in streams):
            out.append([label, *(said(s.get(key)) for s in streams)])
    out.append(["Flow, kg/h", *(said(total(s)) for s in streams)])
    for c in components:
        out.append([f"{c}, kg/h", *("-" if "components_kg_h" not in s else said(s["components_kg_h"].get(c, 0)) for s in streams)])
    return out


def _wide(words):
    return pid.LETTER * HEAD * len(words)


def tables(table, width):
    """The table cut into pieces that fit the width: [(first column, last column)], and how high they are together."""
    first = max(LEFT, max(_wide(r[0]) for r in table) + 3)
    each = [max(LEAST, max(_wide(r[k]) for r in table) + 3) for k in range(1, len(table[0]))]
    if first + max(each) > width:
        return None, math.inf
    pieces, k = [], 0
    while k < len(each):
        n, x = k, first
        while n < len(each) and x + each[n] <= width + 1e-6:
            x, n = x + each[n], n + 1
        pieces.append((k, n))
        k = n
    return [(first, each[a:b], a + 1) for a, b in pieces], len(pieces) * (len(table) * ROW + APART)


def _table(doc, table, pieces, x0, y0):
    g = pid._el(doc, "g", "blender-mcp-stream-table")
    y = y0
    for first, each, k in pieces:
        xs = [x0, x0 + first]
        for w in each:
            xs.append(xs[-1] + w)
        foot = y + ROW * len(table)
        for n in range(len(table) + 1):
            g.appendChild(pid._el(doc, "path", "head" if n in (0, 1, len(table)) else "row", d=pid._d([(xs[0], y + n * ROW), (xs[-1], y + n * ROW)])))
        for x in xs:
            g.appendChild(pid._el(doc, "path", "column", d=pid._d([(x, y), (x, foot)])))
        for n, row in enumerate(table):
            mid = y + (n + 0.5) * ROW
            g.appendChild(pid._text(doc, row[0], x0 + 1.5, mid, HEAD, "label"))
            for m in range(len(each)):
                g.appendChild(pid._text(doc, row[k + m], (xs[m + 1] + xs[m + 2]) / 2, mid, HEAD, "number" if n == 0 else "cell"))
        y = foot + APART
    return g


def _title(doc, x0, y0, x1, y1, fields):
    g = pid._el(doc, "g", "blender-mcp-title")
    left, top = max(x0, x1 - BLOCK_W), y1 - TITLE_H
    g.appendChild(pid._el(doc, "path", "frame", d=pid._d([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], True)))
    g.appendChild(pid._el(doc, "path", "frame", d=pid._d([(left, y1), (left, top), (x1, top)])))
    deep = TITLE_H / len(FIELDS)

    def words(x, y, text, size, **more):
        t = pid._el(doc, "text", more.pop("cls", "value"), x=float(x), y=float(y), **more)
        t.setAttribute("style", f"font-size: {size:.2f}px")
        t.appendChild(doc.createTextNode(text))
        g.appendChild(t)
    for n, line in enumerate(FIELDS):
        y, shares = top + n * deep, [0.68, 0.32] if len(line) == 2 else [0.26, 0.26, 0.2, 0.12, 0.16]
        if n:
            g.appendChild(pid._el(doc, "path", "row", d=pid._d([(left, y), (x1, y)])))
        x = left
        for m, ((key, label), share) in enumerate(zip(line, shares)):
            if m:
                g.appendChild(pid._el(doc, "path", "column", d=pid._d([(x, y), (x, y + deep)])))
            wide, value = share * (x1 - left), str(fields.get(key, ""))
            words(x + 1.5, y + 2.3, label, 1.8, cls="label")
            if value:
                words(x + 1.5, y + 5.7, value, min(2.8, (wide - 3) / (pid.LETTER * len(value))), **{"data-field": key})
            x += wide
    return g


def wanted(job):
    """The job as pid.sheet() takes it: every stream a line with its number on it."""
    blocks = job["diagram"]["kind"] == "block"
    kinds, streams = {e["tag"]: e.get("kind") for e in job["equipment"]}, json.loads(json.dumps(job["streams"]))
    met = {(s[w]["equipment"], s[w].get("at")) for s in streams for w in ("from", "to") if "equipment" in s[w]}
    for t, kind in kinds.items():  # what the job leaves open: vapour goes off at the top, a column's liquid at the bottom
        for phase, at, those in (("vapour", "top", ("column", "drum", "vessel")), ("liquid", "bottom", ("column",))):
            off = [s["from"] for s in streams if s["from"].get("equipment") == t and s.get("phase") == phase]
            if kind in those and len(off) == 1 and "at" not in off[0] and (t, at) not in met:
                off[0]["at"] = at
    return {"equipment": [{"tag": e["tag"], "kind": "block" if blocks else e["kind"], "name": e.get("name", "")} for e in job["equipment"]],
            "lines": [{"name": f"stream {s['number']}", "tag": s["number"], "from": s["from"], "to": s["to"], "thin": bool(s.get("utility")), "parts": [{"kind": "stream", "tag": s["number"]}]}
                      for s in streams],
            "instruments": [], "signals": []}


def sheet(job):
    """The sheet as SVG text."""
    asked = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    table = rows(job)
    doc = minidom.getDOMImplementation().createDocument("http://www.w3.org/2000/svg", "svg", None)
    edge = papers.BORDER + papers.PAD
    note = 5.0  # mm for the note under the table
    made = pid.sheet(doc, wanted(job), asked.get("paper", "A4"), TITLE_H, lambda width: tables(table, width)[1] + note)
    (w, h), root = made["size"], doc.documentElement
    for k, v in (("xmlns", "http://www.w3.org/2000/svg"), ("width", f"{w:.3f}mm"), ("height", f"{h:.3f}mm"), ("viewBox", f"0 0 {w} {h}")):
        root.setAttribute(k, v)
    style = doc.createElement("style")
    style.appendChild(doc.createCDATASection(CSS))
    root.appendChild(style)
    root.appendChild(pid._el(doc, "rect", "paper", x=0.0, y=0.0, width=float(w), height=float(h), fill="#fff"))
    for g in made["groups"]:
        root.appendChild(g)
    pieces, high = tables(table, w - 2 * edge)
    foot = h - edge - TITLE_H - note
    root.appendChild(_table(doc, table, pieces, edge, foot - high + APART))
    small = pid._el(doc, "g", "blender-mcp-stream-table")
    small.appendChild(pid._text(doc, NOTE + (THIN if any(s.get("utility") for s in job["streams"]) else ""), edge, h - papers.BORDER - TITLE_H - 3.5, 2.0, "label note"))
    small.lastChild.setAttribute("style", "font-size: 2px")
    root.appendChild(small)
    fields = {"title": job["diagram"]["name"], "date": date.today().isoformat(), "sheet": "1 of 1", **asked.get("title_block", {})}
    root.appendChild(_title(doc, papers.BORDER, papers.BORDER, w - papers.BORDER, h - papers.BORDER, fields))
    return root.toxml()


def write_table(job, path):
    """The same table as streams.csv: a row for each stream."""
    table = rows(job)
    with open(path, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        ends = lambda s, way: s[way].get("equipment") or s[way]["sheet"]  # noqa: E731
        out.writerow([table[0][0], "From", "To", *(r[0] for r in table[1:])])
        for k, s in enumerate(job["streams"], 1):
            out.writerow([table[0][k], ends(s, "from"), ends(s, "to"), *(r[k] for r in table[1:])])
