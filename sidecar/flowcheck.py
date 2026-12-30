"""The check's own reading of a flow diagram's sheet: which stream each line is by the diamond on it, what its ends touch, what the table says about it, and
whether what the table says adds up at every piece of equipment. Shares no code with flowsheet.py or pid.py."""
import math
import re
import sys
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).resolve().parent.parent / "blender"))
import pidcheck  # noqa: E402  the verifier's reading of symbols and lines

NEAR = pidcheck.NEAR
FRAME = 10.0  # mm: from the paper's edge to the frame
EDGE = 0.4  # mm of paper round a word that is looked at with it: a word on something black shows by its edge


def _said(t):
    return "".join(c.data for c in t.childNodes)


def _group(root, name):
    return [g for g in root.getElementsByTagName("g") if name in g.getAttribute("class").split()]


def _hit(p, q, room=0.0):
    return min(p[2], q[2]) - max(p[0], q[0]) > room and min(p[3], q[3]) - max(p[1], q[1]) > room


def _figure(words):
    """(the number, half of its last figure's worth), or None."""
    if not re.fullmatch(r"-?\d+(\.\d+)?", words or ""):
        return None
    return float(words), 0.5 * 10.0 ** -len(words.partition(".")[2])


def flow(s):
    return sum(s["components_kg_h"].values()) if "components_kg_h" in s else s.get("flow_kg_h")


def diagram(root, job):
    """What the drawing above the table says otherwise than the job."""
    s, out, blocks = pidcheck.Sheet(root), [], job["diagram"]["kind"] == "block"
    asked = {e["tag"]: e for e in job["equipment"]}

    # equipment: a block is named inside, a symbol by the bold word right below it, and that one's name stands below the tag
    for w in (w for w in s.words if w["kind"] == "tag"):
        ends = [(x, w["at"][1]) for x in (w["box"][0], w["at"][0], w["box"][2])]
        near = min(s.equipment, key=lambda e: min(map(e.off, ends)), default=None)
        far = min(map(near.off, ends)) if near else math.inf
        if far > (0 if blocks else 5):
            out.append(f"{w['said']} stands {'in no box' if blocks else 'beside no equipment'}")
        elif near.tag:
            out.append(f"{near.tag} and {w['said']} name the same equipment")
        else:
            near.tag, near.word = w["said"], w
    drawn = {e.tag: e for e in s.equipment}
    out += [f"{t} isn't on the sheet" for t in asked if t not in drawn]
    out += [f"the sheet has {t or 'equipment without a name'}, which wasn't asked for" for t in drawn if t not in asked]
    small, used = [w for w in s.words if w["kind"] == "small"], []
    for t, e in asked.items():
        if t not in drawn:
            continue
        kind = pidcheck.equipment_kind(drawn[t])
        if kind != ("box" if blocks else e["kind"]):
            out.append(f"{t} is drawn as {kind or 'something unknown'}, not {'a block' if blocks else e['kind']}")
        w = drawn[t].word
        below = [q for q in small if 0 < q["at"][1] - w["at"][1] < 6 and q["box"][0] < w["box"][2] and q["box"][2] > w["box"][0]]
        used += below
        if [q["said"] for q in below] != ([e["name"]] if e.get("name") else []):
            out.append(f"{t} is called {', '.join(q['said'] for q in below) or 'nothing'}, not {e.get('name') or 'nothing'}")
    out += [f"{w['said']!r} stands below no equipment" for w in small if w not in used]

    # streams: each line by the diamond that it runs through
    runs, given = {}, {}
    for d in s.streams:
        on = [n for n, r in enumerate(s.runs) if pidcheck._along(r, d.mid)[1] < NEAR]
        pts = d.lines[0][0] if len(d.lines) == 1 else []
        if len(pts) != 4 or not d.lines[0][1] or any(min(abs(p[0] - d.mid[0]), abs(p[1] - d.mid[1])) > NEAR for p in pts):
            out.append(f"stream {d.tag}'s number isn't in a diamond")
        if len(on) != 1:
            out.append(f"the diamond of stream {d.tag} is on {len(on)} lines")
        elif d.tag in runs:
            out.append(f"stream {d.tag} is on the sheet twice")
        elif on[0] in given:
            out.append(f"streams {given[on[0]]} and {d.tag} are on the same line")
        else:
            runs[d.tag], given[on[0]] = on[0], d.tag
    out += ["a line has no diamond" for n in range(len(s.runs)) if n not in given]
    wanted = {q["number"]: q for q in job["streams"]}
    out += [f"stream {n} isn't on the sheet" for n in wanted if n not in runs] + [f"the sheet has stream {n}, which wasn't asked for" for n in runs if n not in wanted]

    def meets(p):
        e = next((e for e in s.equipment if e.rim(p) < NEAR), None)
        if e:
            return ("equipment", e.tag), e
        f = next((f for f in s.flags if f.off(p) < NEAR), None)
        return ("sheet", " ".join(w["said"] for w in s.words if f.off(w["at"]) == 0) if f else None), None
    flagged = []
    for n, q in wanted.items():
        if n not in runs:
            continue
        r = s.runs[runs[n]]
        for way, p, verb in (("from", r[0], "starts at"), ("to", r[-1], "ends at")):
            (kind, name), e = meets(p)
            should = ("equipment", q[way]["equipment"]) if "equipment" in q[way] else ("sheet", q[way]["sheet"])
            if (kind, name) != should:
                out.append(f"stream {n} {verb} {name or 'nothing'}, not {should[1]}")
            elif q[way].get("side"):
                cx, cy = e.rings[0][0]
                if ("tube" if abs(p[0] - cx) > abs(p[1] - cy) else "shell") != q[way]["side"]:  # its zigzag, across it, is its tubes
                    out.append(f"stream {n} meets the wrong side of {name}: it should be its {q[way]['side']} side")
            elif q[way].get("at") and abs(p[1] - e.box[1 if q[way]["at"] == "top" else 3]) > NEAR:
                out.append(f"stream {n} doesn't meet {name} at its {q[way]['at']}")
            if kind == "sheet":
                flagged.append(p)
        (ax, ay), (bx, by) = r[-2], r[-1]
        long = math.dist(r[-2], r[-1]) or 1
        good = [a for a in s.arrows if math.dist(a[0], r[-1]) < 0.5 and ((a[0][0] - (a[1][0] + a[2][0]) / 2) * (bx - ax) + (a[0][1] - (a[1][1] + a[2][1]) / 2) * (by - ay)) / long > 2]
        if len(good) != 1:
            out.append(f"stream {n} has {'no' if not good else 'more than one'} arrow at its end")
        if (runs[n] in s.thin) != bool(q.get("utility")):
            out.append(f"stream {n} is drawn {'thin, as a utility' if runs[n] in s.thin else 'thick, but is a utility'}")
    if len(s.arrows) != len(s.runs):
        out.append(f"{len(s.arrows)} arrows on {len(s.runs)} lines")
    out += ["a flag has no line, or more than one" for f in s.flags if sum(f.off(p) < NEAR for p in flagged) != 1]

    # can it be read
    pieces = [(given.get(n, "?"), n, a, b) for n, r in enumerate(s.runs) for a, b in zip(r, r[1:])]
    solids = [(e.tag or "equipment", e.box) for e in s.equipment] + [("a flag", f.box) for f in s.flags] + [(f"diamond {d.tag}", d.box) for d in s.streams]
    for i, (n, k, a, b) in enumerate(pieces):
        if min(abs(a[0] - b[0]), abs(a[1] - b[1])) > NEAR:
            out.append(f"stream {n} runs at a slant")
        box = (min(a[0], b[0]) - 0.35, min(a[1], b[1]) - 0.35, max(a[0], b[0]) + 0.35, max(a[1], b[1]) + 0.35)
        for m, k2, c, d in pieces[i + 1:]:
            other = (min(c[0], d[0]), min(c[1], d[1]), max(c[0], d[0]), max(c[1], d[1]))
            along = [abs(a[u] - b[u]) < NEAR and abs(c[u] - d[u]) < NEAR for u in (0, 1)]
            if k != k2 and any(along) and _hit((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1), other, -1e-6) and min(box[2 + along.index(False)] if False in along else 0, other[2 + (0 if along[1] else 1)]) - max(
                    box[0 if along[1] else 1], other[0 if along[1] else 1]) > 0.8:
                out.append(f"streams {n} and {m} lie on each other")
        steps = max(2, int(math.dist(a, b)))
        on = [(a[0] + (b[0] - a[0]) * j / steps, a[1] + (b[1] - a[1]) * j / steps) for j in range(steps + 1)]
        out += [f"stream {n} runs through {e.tag}" for e in s.equipment if any(e.off(p) == 0 and e.inside(p) and e.rim(p) > 0.3 for p in on)]
        out += [f"stream {n} runs through a flag" for f in s.flags if _hit(box, tuple(v + d for v, d in zip(f.box, (0.5, 0.5, -0.5, -0.5))))]
        out += [f"stream {n} runs through the diamond of stream {d.tag}" for d in s.streams if d.tag != n and _hit(box, d.box)]
        out += [f"stream {n} runs over the words {w['said']!r}" for w in s.words if _hit(box, w["box"])]
    for i, (t, box) in enumerate(solids):
        out += [f"{t} is drawn over {u}" for u, other in solids[i + 1:] if _hit(box, other, 0.1)]
    flags = [f.box for f in s.flags]
    for i, w in enumerate(s.words):
        out += [f"{w['said']!r} is written over {v['said']!r}" for v in s.words[i + 1:] if _hit(w["box"], v["box"])]
        out += [f"{w['said']!r} is written over {t}" for t, box in solids if box not in flags and not (blocks and w["said"] == t) and _hit(w["box"], box)]
    for t, box in [*((w["said"], w["box"]) for w in s.words), *solids]:
        if box[0] < FRAME or box[1] < FRAME or box[2] > _size(root)[0] - FRAME:
            out.append(f"{t} runs out of the frame")
    low = max([box[3] for _, box in solids] + [w["box"][3] for w in s.words] + [p[1] for r in s.runs for p in r])
    lines = [y for g in _group(root, "blender-mcp-stream-table") for p in g.getElementsByTagName("path") for y in map(float, re.findall(r",(-?[\d.]+)", p.getAttribute("d")))]
    if lines and low > min(lines):
        out.append("the diagram runs into the table of streams")
    return list(dict.fromkeys(out))


def _size(root):
    return [float(v) for v in root.getAttribute("viewBox").split()][2:]


def table(root):
    """({stream's number: {what a row says: the word in its cell}}, problems), read by where words stand between the ruled lines."""
    out, wrong, rows, columns, words = {}, [], set(), [], []
    for g in _group(root, "blender-mcp-stream-table"):
        for p in g.getElementsByTagName("path"):
            (ax, ay), (bx, by) = [tuple(map(float, q)) for q in re.findall(r"(-?[\d.]+),(-?[\d.]+)", p.getAttribute("d"))]
            if abs(ay - by) < 1e-6:
                rows.add((round(ay, 3), min(ax, bx), max(ax, bx)))
            else:
                columns.append((round(ax, 3), min(ay, by), max(ay, by)))
        for t in g.getElementsByTagName("text"):
            if "note" not in t.getAttribute("class").split():
                left = "label" in t.getAttribute("class").split()
                words.append((_said(t), float(t.getAttribute("x")) + (0.1 if left else 0), float(t.getAttribute("y")) - 0.9, left))
    cells = {}
    for said, x, y, left in words:
        cols = sorted(c for c, lo, hi in columns if lo - 1e-3 < y < hi + 1e-3)
        lines = sorted(r for r, lo, hi in rows if lo - 1e-3 < x < hi + 1e-3)
        a, b = max((c for c in cols if c < x), default=None), min((c for c in cols if c > x), default=None)
        up, down = max((r for r in lines if r < y), default=None), min((r for r in lines if r > y), default=None)
        if None in (a, b, up, down):
            wrong.append(f"{said!r} stands in no cell of the table")
            continue
        wide = 0.5 * 2.5 * len(said)
        if (x + wide > b) if left else (x - wide / 2 < a or x + wide / 2 > b):
            wrong.append(f"{said!r} is wider than its cell in the table")
        if (a, up) in cells:
            wrong.append(f"{said!r} is written over {cells[a, up]!r} in the table")
        cells[a, up] = said
        if down - up < 3:
            wrong.append(f"the table's row of {said!r} is too low to read")
    first = min((a for a, _ in cells), default=None)
    heads, label = {}, {up: said for (a, up), said in cells.items() if a == first}
    for (a, up), said in sorted(cells.items(), key=lambda c: c[0][1]):
        if a == first:
            continue
        if label.get(up) == "Stream":
            if said in out:
                wrong.append(f"stream {said} is in the table twice")
            heads[a], out[said] = said, {}
        elif a not in heads:
            wrong.append(f"{said!r} stands below no stream in the table")
        elif up not in label:
            wrong.append(f"{said!r} stands in a row of the table without a name")
        elif label[up] in out[heads[a]]:
            wrong.append(f"the table has two rows {label[up]}")
        else:
            out[heads[a]][label[up]] = said
    return out, wrong


ROWS = {"name": "Name", "phase": "Phase", "temperature_c": "Temperature, °C", "pressure_barg": "Pressure, bar(g)"}


def _agrees(words, value):
    """Does a cell say this number, right to four figures?"""
    f = _figure(words)
    return f is not None and abs(f[0] - value) <= max(abs(value) * 5e-4, 5e-7) * (1 + 1e-6)


def table_problems(said, job):
    """What the table says otherwise than the job."""
    out, components = [], list(dict.fromkeys(c for s in job["streams"] for c in s.get("components_kg_h", {})))
    out += [f"stream {n} is in the table, but wasn't asked for" for n in said if n not in {s["number"] for s in job["streams"]}]
    for s in job["streams"]:
        n, has = s["number"], dict(said.get(s["number"], {}))
        if not has:
            out.append(f"stream {n} isn't in the table")
            continue
        for key, row in ROWS.items():
            if not any(key in q for q in job["streams"]):
                continue
            words = has.pop(row, None)
            if key not in s:
                good = words == "-"
            else:
                good = _agrees(words, s[key]) if isinstance(s[key], (int, float)) else words == s[key]
            if not good:
                out.append(f"the table gives stream {n} {row} {words}, not {s.get(key, '-')}")
        for row, value in [("Flow, kg/h", flow(s))] + [(f"{c}, kg/h", s["components_kg_h"].get(c, 0) if "components_kg_h" in s else None) for c in components]:
            words = has.pop(row, None)
            if words != "-" if value is None else not _agrees(words, value):
                out.append(f"the table gives stream {n} {row} {words}, not {'-' if value is None else format(value, 'g')}")
        out += [f"the table has a row {row}, which wasn't asked for" for row in has]
    return list(dict.fromkeys(out))


def balance(said, job):
    """(problems, [what was added up]): in and out of every piece of equipment, by the figures in the table."""
    out, done = [], []
    share = job.get("validation", {}).get("balance_pct", 0.5) / 100
    sums = {}
    for s in job["streams"]:
        for way, sign in (("to", 1), ("from", -1)):
            if "equipment" in s[way]:
                sums.setdefault((s[way]["equipment"], s[way].get("side", "")), []).append((sign, s["number"]))
    what = {e["tag"]: e for e in job["equipment"]}
    for (tag, side), ends in sums.items():
        if what[tag].get("storage"):
            continue
        name = f"{tag} {side}".strip()
        whole = [(sign, _figure(said.get(n, {}).get("Flow, kg/h"))) for sign, n in ends]
        if any(f is None for _, f in whole):
            continue
        through = max(sum(f[0] for sign, f in whole if sign == way) for way in (1, -1))
        rows = ["Flow, kg/h"]
        if not what[tag].get("reaction"):
            rows += [r for r in dict.fromkeys(r for _, n in ends for r in said[n]) if r.endswith(", kg/h") and r != "Flow, kg/h" and all(_figure(said[n].get(r)) for _, n in ends)]
        for r in rows:
            these = [(sign, _figure(said[n][r])) for sign, n in ends]
            left = sum(sign * f[0] for sign, f in these)
            if abs(left) > share * through + sum(f[1] for _, f in these) + 1e-9:
                out.append(f"{name}: by the table, {abs(left):g} kg/h {'more comes in than goes out' if left > 0 else 'more goes out than comes in'} ({r.removesuffix(', kg/h')})")
        done.append(name)
    return out, done


def left_open(said, job):
    """Which equipment can't be added up, because the table has no flow for a stream that meets it."""
    out = {}
    storage = {e["tag"] for e in job["equipment"] if e.get("storage")}
    for s in job["streams"]:
        for way in ("from", "to"):
            t = s[way].get("equipment")
            if t and t not in storage and _figure(said.get(s["number"], {}).get("Flow, kg/h")) is None:
                out.setdefault(f"{t} {s[way].get('side', '')}".strip(), []).append(s["number"])
    return [f"{t} wasn't added up: stream {', '.join(ns)} has no flow" for t, ns in out.items()]


def on_paper(root):
    """The words and the lines that must show on the sheet's picture: [(words, (middle, half their length, half their height, their way))], points."""
    s, words, lines = pidcheck.Sheet(root), [], []
    flat = np.array([1.0, 0.0])
    for w in s.words:
        x0, y0, x1, y1 = w["box"]
        words.append((w["said"], (np.array([(x0 + x1) / 2, (y0 + y1) / 2]), (x1 - x0) / 2, (y1 - y0) / 2, flat)))
    for d in s.streams:
        words.append((d.tag, (np.array(d.mid), 0.7 * len(d.tag) + EDGE, 0.9 + EDGE, flat)))
    for g in _group(root, "blender-mcp-stream-table"):
        for t in g.getElementsByTagName("text"):
            size = 2.0 if "note" in t.getAttribute("class").split() else 2.5
            wide, x, y = 0.5 * size * len(_said(t)), float(t.getAttribute("x")), float(t.getAttribute("y")) - 0.36 * size
            if _said(t) != "-":  # a dash is too little ink to measure
                words.append((_said(t), (np.array([x + (wide / 2 if "label" in t.getAttribute("class").split() else 0), y]), wide / 2 + EDGE, 0.36 * size + EDGE, flat)))
        lines += [[tuple(map(float, q)) for q in re.findall(r"(-?[\d.]+),(-?[\d.]+)", p.getAttribute("d"))] for p in g.getElementsByTagName("path")]
    points = [q for r in lines for q in _along(r)] + [q for r in s.runs for q in _along(r) if all(d.off(q) > 0 for d in s.streams)]
    for e in s.equipment + s.flags + s.streams:
        points += [q for pts, closed, *_ in e.lines for q in _along([*pts, pts[0]] if closed else pts)]
        points += [(c[0] + r * math.cos(k / 5), c[1] + r * math.sin(k / 5)) for c, r, *_ in e.rings for k in range(31)]
    return words, np.array(points)


def _along(pts):
    out = []
    for a, b in zip(pts, pts[1:]):
        n = max(2, int(math.dist(a, b)))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n)]
    return out


def title(root, job):
    asked = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    has = {t.getAttribute("data-field"): _said(t) for g in _group(root, "blender-mcp-title") for t in g.getElementsByTagName("text") if t.getAttribute("data-field")}
    return [f"the title block says {k} {has.get(k) or 'nothing'}, not {v}" for k, v in {"title": job["diagram"]["name"], **asked.get("title_block", {})}.items() if has.get(k) != v]


def problems(root, job):
    """{what was checked: [problems]}."""
    said, unread = table(root)
    return {"diagram": diagram(root, job), "stream_table": unread + table_problems(said, job), "balance": balance(said, job)[0], "title_block": title(root, job)}
