"""The drawing of a bent sheet metal part as SVG (1 unit = 1 mm of paper): the flat pattern with its sizes and numbered bend lines, a table of the bends, and views of
the bent part with its overall sizes. All views have one scale."""
import math
from datetime import date
from xml.sax.saxutils import escape

import numpy as np
import shapely

import partsheet as ps
import partviews

COLUMNS = (("n", "Bend", 11), ("panel", "Panel", 36), ("turn", "Turn", 14), ("angle", "Angle, °", 17), ("radius", "Inside radius", 21), ("long", "Length", 21),
           ("wall", "Wall, outside", 23), ("takes", "Allowance", 21), ("less", "Deduction", 21))
LIST_W, ROW_H, HEAD_H = sum(c[2] for c in COLUMNS), 5.0, 6.0
CSS = ps.CSS + """
.u3d-flat-cut path { stroke-width: 0.5; }
.u3d-bend-up path { stroke-width: 0.25; stroke-dasharray: 7 1.2 1 1.2; stroke-linecap: butt; }
.u3d-bend-down path { stroke-width: 0.25; stroke-dasharray: 2.4 1.1; stroke-linecap: butt; }
.u3d-bend-number text { text-anchor: middle; }
.u3d-bend-list path { stroke-width: 0.2; }
.u3d-bend-list path.frame { stroke-width: 0.5; }
.u3d-bend-list text { font-size: 2.8px; }
.u3d-bend-list .label { font-size: 1.8px; fill: #555; }
"""


def said(v):
    return f"{round(v, 2):g}"


class Flat(partviews.View):
    """The flat pattern as a view. loops: closed lines of points; bends: [(from, to, panel)] in the order of the list."""

    def __init__(self, loops, bends):
        super().__init__("flat", "Flat pattern", (0, 0, 1), (1, 0, 0), (0, 1, 0))
        self.shown, self.bends = loops, bends


def _part(view, k):
    p = ps.Part(view, k)
    p.cut_ends, p.back = [], [p.put(q) for q in view.hidden]
    p.strokes += [shapely.LineString(q) for q in p.back if len(q) > 1 and np.ptp(q, 0).max() > 1e-6]
    return p


def _over(part):
    """A view's name, over everything drawn of it."""
    x, y = (part.box[0] + part.box[2]) / 2, part.all()[1] - 4
    half = ps.wide(part.view.title, 5) / 2 + 1
    part.names.append(f'<text x="{x:.3f}" y="{y:.3f}">{escape(part.view.title)}</text>')
    part.taken.append((x - half, y - 4, x + half, y + 1))


def _bent(view, k, box):
    part, items = _part(view, k), []
    for i in range(3):
        across = view.axis(i)
        if across is not None and (view.name in ("front", "back") or view.name in ("top", "bottom") and i == 1):
            items.append({"i": i, "a": box[0][i], "b": box[1][i], "said": [said(box[1][i] - box[0][i])], "side": 1 if across == 0 else -1})
    ps.dimension(part, items)
    _over(part)
    return part


def _number(part, n, a, b, p):
    """Write a bend's number, way and angle beside its line, clear of everything else and nearer to it than to any other bend."""
    own, others = shapely.LineString([part.put(a), part.put(b)]), [shapely.LineString(q[:2]) for m, q in enumerate(part.bends, 1) if m != n]
    a, b, words = part.put(a), part.put(b), f"{n} {p['turn']} {p['angle_deg']:g}°"
    long = np.linalg.norm(b - a)
    way = (b - a) / long
    side = np.array([-way[1], way[0]])
    for text in (words, str(n)):
        half, high, upright = ps.wide(text) / 2 + 0.6, 0.58 * ps.WORDS + 0.3, abs(way[0]) < 1e-6  # a "p" hangs below its line
        w, h = (high, half) if upright else (half, high)
        off = abs(side[0]) * w + abs(side[1]) * h + 0.5
        spots = [a + way * long * f + side * s * off for f in (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9) for s in (1, -1)]
        spots += [e + way * s * (abs(way[0]) * w + abs(way[1]) * h + 1.2) for e, s in ((b, 1), (a, -1))]
        for x, y in spots:
            box = shapely.box(x - w, y - h, x + w, y + h)
            middle = shapely.Point(x, y)
            if any(q.distance(middle) < own.distance(middle) + 0.5 for q in others) or any(s.intersects(box) for s in part.strokes) or any(shapely.box(*t).intersects(box) for t in part.taken):
                continue
            part.taken.append((x - w, y - h, x + w, y + h))
            low = 0.36 * ps.WORDS
            at = f'x="{x + low:.3f}" y="{y:.3f}" transform="rotate(-90 {x + low:.3f} {y:.3f})"' if upright else f'x="{x:.3f}" y="{y + low:.3f}"'
            return f'<g class="u3d-bend-number" data-bend="{n}"><text {at}>{text}</text></g>'
    raise RuntimeError(f"no room for the number of bend {n}")


def _flat(view, k):
    part, lo, hi = _part(view, k), *view.box()
    part.bends = [(part.put(a), part.put(b), p) for a, b, p in view.bends]
    part.strokes += [shapely.LineString([a, b]) for a, b, _ in part.bends]
    items = []
    for i in (0, 1):
        straight = {round((a[i] - lo[i]), 2) for a, b, _ in view.bends if abs(a[i] - b[i]) < 1e-6}
        items += [{"i": i, "a": lo[i], "b": lo[i] + v, "said": [said(v)], "side": 1 if i == 0 else -1} for v in sorted(straight | {round(hi[i] - lo[i], 2)})]
        for item in items:
            exact = [a[i] for a, b, _ in view.bends if abs(a[i] - b[i]) < 1e-6] + [hi[i]]
            if item["i"] == i:
                item["b"] = min(exact, key=lambda v: abs(v - item["b"]))
    ps.dimension(part, items)
    part.numbers = [_number(part, n, a, b, p) for n, (a, b, p) in enumerate(view.bends, 1)]
    _over(part)
    return part


def table(bends, left, bottom, rule):
    """The list of the bends, growing up from the frame's lower edge."""
    right, top = left + LIST_W, bottom - HEAD_H - ROW_H * (len(bends) + 1)
    line = lambda pts, cls="": f'<path{cls} d="{ps.d(pts)}"/>'  # noqa: E731
    low = bottom - ROW_H  # the last line names the rule
    out = [line([(left, top), (right, top), (right, bottom)], ' class="frame"'), line([(left, low), (right, low)]), line([(left, low - HEAD_H), (right, low - HEAD_H)], ' class="frame"')]
    if left > ps.BORDER + 1e-6:
        out.append(line([(left, top), (left, bottom)], ' class="frame"'))
    x, cells = left, [[] for _ in bends]
    for key, label, w in COLUMNS:
        if x > left:
            out.append(line([(x, top), (x, low)]))
        out.append(f'<text class="label" x="{x + 1.5:.2f}" y="{low - 2.2:.2f}">{label}</text>')
        for n, p in enumerate(bends):
            value = {"n": str(n + 1), "panel": p["name"], "turn": p["turn"], "angle": f"{p['angle_deg']:g}", "radius": f"{p['bend_mm']:g}", "long": said(p["to_mm"] - p["from_mm"]),
                     "wall": said(p["length_mm"]), "takes": said(p["allowance_mm"]), "less": said(2 * p["setback_mm"] - p["allowance_mm"])}[key]
            size = min(2.8, (w - 3) / max(ps.EACH * len(value), 1e-9))
            cells[n].append(f'<text data-col="{key}" style="font-size: {size:.2f}px" x="{x + 1.5:.2f}" y="{low - HEAD_H - ROW_H * n - 1.4:.2f}">{escape(value)}</text>')
        x += w
    out += [line([(left, low - HEAD_H - ROW_H * n), (right, low - HEAD_H - ROW_H * n)]) for n in range(1, len(bends))]
    out += [f'<g class="u3d-bend-row">{"".join(c)}</g>' for c in cells]
    out.append(f'<text data-col="rule" style="font-size: {min(2.4, (LIST_W - 3) / (ps.EACH * len(rule))):.2f}px" x="{left + 1.5:.2f}" y="{bottom - 1.5:.2f}">{escape(rule)}</text>')
    return f'<g class="u3d-bend-list">{"".join(out)}</g>'


def _lay(flat, bent, first_angle, look):
    """Places for the views: the flat pattern to the left of the bent part or above it. Yields (spots, width, height, the picture's scale)."""
    spots, w, h, small = ps._fit(bent, first_angle, look)
    box = flat.all()
    fw, fh = box[2] - box[0], box[3] - box[1]
    gap = 1.5 * ps.GAP
    yield {**{n: (x + fw + gap, y + max(0, (fh - h) / 2)) for n, (x, y) in spots.items()}, "flat": (-box[0], -box[1] + max(0, (h - fh) / 2))}, fw + gap + w, max(fh, h), small
    yield {**{n: (x + max(0, (fw - w) / 2), y + fh + gap) for n, (x, y) in spots.items()}, "flat": (-box[0] + max(0, (w - fw) / 2), -box[1])}, max(fw, w), fh + gap + h, small


def sheet(solid, job, loops, bends, file, mass=None):
    """(the sheet as SVG text, {"scale", "paper"}). Raises ValueError with what the job must change."""
    spec = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    first_angle = spec.get("projection", "first") == "first"
    views, plan = [partviews.view(solid, n) for n in ("front", "top", "right")], Flat(loops, bends)
    look, bb = partviews.picture(solid, first_angle), solid.bounding_box()
    box = np.array([tuple(bb.min), tuple(bb.max)])
    k_own = job["sheet"].get("k_factor")
    rule = "Bend allowance " + ("by DIN 6935" if k_own is None else f"with K = {k_own:g}") + f"; prove it with a trial bend. Cut from {file}. Upper side shown; bend lines: dash-dot up, dashed down."
    longest, cramped = max(np.ptp(np.concatenate(v.shown), axis=0).max() for v in (plan, *views)), None
    sizes = [spec["paper"]] if spec.get("paper") in ps.PAPER else [p for p in ps.PAPER if p != "A4"]
    scales = [(lambda a, b: a / b)(*map(float, spec["scale"].split(":")))] if spec.get("scale") else ps.SCALES
    made = {}
    for paper in sizes:
        pw, ph = ps.PAPER[paper]
        inner = pw - 2 * ps.BORDER
        beside = inner >= ps.TITLE_W + LIST_W
        tall = HEAD_H + ROW_H * (len(bends) + 1) if bends else 0
        room = inner - 2 * ps.PAD, ph - 2 * (ps.BORDER + ps.PAD) - (max(ps.TITLE_H, tall) if beside else ps.TITLE_H + tall)
        for k in scales:
            if k * longest > max(room) or (not spec.get("scale") and k * longest < ps.SMALLEST and paper != sizes[-1]):
                continue
            if k not in made:
                try:
                    made[k] = _flat(plan, k), {v.name: _bent(v, k, box) for v in views}
                except RuntimeError as exc:
                    made[k], cramped = None, str(exc)
            for lay in _lay(*made[k], first_angle, look) if made[k] else ():
                if lay[1] <= room[0] and lay[2] <= room[1]:
                    at = (ps.BORDER, ph - ps.BORDER) if beside else (pw - ps.BORDER - LIST_W, ph - ps.BORDER - ps.TITLE_H)
                    return _svg(job, spec, made[k], lay, k, paper, room, look, table([b[2] for b in bends], *at, rule) if bends else "", mass, first_angle), {"scale": ps.said_scale(k), "paper": paper}
    raise ValueError("the drawing doesn't fit " + (sizes[0] if len(sizes) == 1 else "A0") + (f" at {spec['scale']}" if spec.get("scale") else "") + (f" ({cramped})" if cramped else "")
                     + ": use larger paper or another scale")


def _svg(job, spec, made, lay, k, paper, room, look, bends, mass, first_angle):
    (flat, bent), (spots, w, h, small) = made, lay
    pw, ph = ps.PAPER[paper]
    dx, dy = ps.BORDER + ps.PAD + (room[0] - w) / 2, ps.BORDER + ps.PAD + (room[1] - h) / 2
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns" width="{pw:.3f}mm" height="{ph:.3f}mm" viewBox="0 0 {pw} {ph}"><style><![CDATA[{CSS}]]></style>'
           f'<rect x="0" y="0" width="{pw}" height="{ph}" fill="#fff"/>'
           f'<g class="projection" ifc:plane="[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]" ifc:matrix3="[[{1000 * k},0,0],[0,{1000 * k},{ph}],[0,0,1]]">']
    paths = lambda those: "".join(f'<path d="{ps.d(q)}"/>' for q in those)  # noqa: E731
    for name, p in {"flat": flat, **bent}.items():
        x, y = spots[name][0] + dx, spots[name][1] + dy
        out.append(f'<g class="u3d-part-view" data-view="{name}" data-at="{x:.4f} {y:.4f}">')
        if name == "flat":
            out += [f'<g class="u3d-flat-cut">{ps._moved(paths([q]), x, y)}</g>' for q in p.lines]
            out += [f'<g class="u3d-bend-{b["turn"]}">{ps._moved(paths([[s, e]]), x, y)}</g>' for s, e, b in p.bends]
            out += [ps._moved(q, x, y) for q in p.numbers]
        for cls, inner in (("hidden", paths(p.back)), ("lines", paths(p.lines) if name != "flat" else ""), ("dims", "".join(p.dims)), ("names", "".join(p.names))):
            if inner:
                out.append(f'<g class="u3d-part-{cls}">{ps._moved(inner, x, y)}</g>')
        out.append("</g>")
    x, y = spots["picture"][0] + dx, spots["picture"][1] + dy
    m = sum(look.box()) / 2
    out.append('<g class="u3d-part-picture u3d-part-lines">' + "".join(f'<path style="stroke-width:0.3" d="{ps.d((q - m) * [small, -small] + [x, y])}"/>' for q in look.shown) + "</g></g>")
    out.append(bends)
    part = job["part"]
    fields = {"part": part["name"], "number": part.get("number", ""), "material": (part.get("material") or {}).get("name", ""), "mass": f"{mass:.3g} kg" if mass else "",
              "general_tolerance": spec.get("general_tolerance", ""), "finish": spec.get("finish", ""), "edges": spec.get("edges", ""), "scale": ps.said_scale(k), "sheet": "1 of 1", "date": date.today().isoformat(),
              **(spec.get("title_block") or {})}
    out.append(f'<g class="u3d-title">{ps._title(ps.BORDER, ps.BORDER, pw - ps.BORDER, ph - ps.BORDER, fields, first_angle)}</g>')
    return "".join(out) + "</svg>"
