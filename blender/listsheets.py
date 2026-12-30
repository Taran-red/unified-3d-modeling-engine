"""The line list and the valve list as tables on their own sheets, from the rows of lines.csv and valves.csv (linelist.py)."""
import schedule
from equipnames import pages, tall  # noqa: F401  the same rows, the same height

KINDS = {"lines": ("Line list", (("name", "Line", 20), ("tag", "Line number", 44), ("from", "From", 22), ("to", "To", 22), ("design", "Design", 24), ("operating", "Operating", 24), ("insulation", "Insulation", 20))),
         "valves": ("Valve list", (("name", "Valve", 24), ("kind", "Kind", 20), ("size", "Size", 16), ("flange", "Flange", 20), ("line", "In line", 54), ("place", "x, y, height", 42))),
         "instruments": ("Instrument list", (("name", "Instrument", 28), ("kind", "Kind", 36), ("case", "Case", 16), ("line", "On line", 54), ("place", "x, y, height", 42)))}
KEY = {"lines": "Line", "valves": "Valve", "instruments": "Instrument"}
NOTE = {"lines": "Design and operating data as given for the project; nothing was calculated from them.",
        "valves": "Middle of each valve in mm: x and y of the model, height above its floor.",
        "instruments": "Middle of each case in mm: x and y of the model, height above its floor. Ranges and data as given for the project elsewhere."}


def _state(bar, c):
    return ", ".join([f"{bar} bar"] * bool(bar) + [f"{c} °C"] * bool(c)) or "-"


def _shown(kind, r):
    if kind == "lines":
        return {"name": r["Line"], "tag": r["Tag"] or r["Size"], "from": r["From"], "to": r["To"], "design": _state(r["Design_bar"], r["Design_C"]), "operating": _state(r["Operating_bar"], r["Operating_C"]),
                "insulation": r["Insulation"] or "-"}
    if kind == "instruments":
        return {"name": r["Instrument"], "kind": r["Kind"], "case": r["Case_mm"], "line": ", ".join(x for x in (r["Line"], r["Line_tag"]) if x), "place": f"{r['X_mm']}, {r['Y_mm']}, {r['Z_mm']}"}
    return {"name": r["Valve"], "kind": r["Kind"], "size": r["Size"], "flange": r["Flange"], "line": ", ".join(x for x in (r["Line"], r["Line_tag"]) if x), "place": f"{r['X_mm']}, {r['Y_mm']}, {r['Z_mm']}"}


def table(doc, kind, page, x0, y0):
    """One page of a list, its top left corner at (x0, y0)."""
    heading, columns = KINDS[kind]
    g, y = schedule._el(doc, "g", cls="blender-mcp-schedule"), y0 + schedule.HEIGHT["heading"]
    g.appendChild(schedule._words(doc, x0, y - 2.2, heading, cls="heading"))
    for r in [None, *page]:
        y += schedule.HEIGHT["row" if r else "head"]
        of = {"data_list": kind, "data_item": r[KEY[kind]]} if r else {}
        one, x, words = schedule._el(doc, "g", cls="blender-mcp-row" if r else "blender-mcp-head", **of), x0, _shown(kind, r) if r else None
        for key, title, wide in columns:
            said = words[key] if r else title
            one.appendChild(schedule._words(doc, x + 1, y - 1.8, schedule.fit(said, 2.5 if r else 2.0, wide - 1.5), data_col=key, **({} if r else {"cls": "head"})))
            x += wide
        one.appendChild(schedule._el(doc, "path", d=f"M{x0:.3f},{y:.3f} L{x:.3f},{y:.3f}", **({} if r else {"cls": "head"})))
        g.appendChild(one)
    return g
