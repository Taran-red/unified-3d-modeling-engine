"""The verifier's own reading of lines.csv and valves.csv: every cell against the job and against what was measured in the finished model. Shares no code
with linelist.py."""
import csv


def read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _short(v):
    return "" if v is None else str(int(v)) if float(v) == int(v) else str(round(float(v), 6))


def numbers(lines, first):
    """Each line's number: given ones stand, the others fill the gaps of their service in the job's order."""
    out, used = {}, {}
    for ln in lines:
        d = ln["data"]
        if "service" in d and "number" in d:
            used.setdefault(d["service"], set()).add(d["number"])
            out[ln["name"]] = d["number"]
    for ln in lines:
        if ln["name"] in out or "service" not in ln["data"]:
            continue
        mine = used.setdefault(ln["data"]["service"], set())
        out[ln["name"]] = next(n for n in range(first, first + len(lines) + len(mine) + 1) if n not in mine)
        mine.add(out[ln["name"]])
    return out


def _cells(ln, number):
    d, ins = ln["data"], ln["data"].get("insulation") or {}
    return {"Size": ln["size"].upper(), "Service": d.get("service", ""), "Number": _short(number), "Spec": d.get("spec", ""), "Fluid": d.get("fluid", ""),
            "Design_bar": _short(d.get("design_bar")), "Design_C": _short(d.get("design_c")), "Operating_bar": _short(d.get("operating_bar")), "Operating_C": _short(d.get("operating_c")),
            "Insulation": (ins["kind"] + (f" {_short(ins['thickness_mm'])} mm" if "thickness_mm" in ins else "")) if ins else "",
            "Valves": "; ".join(v["name"] for v in ln["valves"])}


def problems(job, lines, valves, seen, found, first=101):
    """job: [{"name", "size", "data", "valves"}] as asked; lines, valves: the rows of both lists; seen: {line: {"pipe_mm", "ends", "tag" (in the model)}} and
    found: {valve: {"at" (x, y, above the floor), "long", "flange"}} as measured."""
    out = []
    for what, rows, key, names in (("lines.csv", lines, "Line", [ln["name"] for ln in job]), ("valves.csv", valves, "Valve", [v["name"] for ln in job for v in ln["valves"]])):
        has = [r[key] for r in rows]
        out += [f"{what} leaves out {n}" for n in names if n not in has] + [f"{what} lists {n}, which the job doesn't have" for n in dict.fromkeys(has) if n not in names]
        out += [f"{what} lists {n} twice" for n in dict.fromkeys(has) if has.count(n) > 1]
    wrong = lambda what, name, cell, said, want: out.append(f"{what}: {cell} of {name} says {said or 'nothing'}, expected {want or 'nothing'}")  # noqa: E731
    number, tags = numbers(job, first), {}
    for ln in job:
        row = next((r for r in lines if r["Line"] == ln["name"]), None)
        is_ = seen.get(ln["name"])
        if row is None or is_ is None:
            continue
        tags[ln["name"]] = is_["tag"] or ""
        want = {**_cells(ln, number.get(ln["name"])), "From": is_["ends"][0], "To": is_["ends"][1]}
        for cell, v in want.items():
            if row[cell] != v:
                wrong("lines.csv", ln["name"], cell, row[cell], v)
        if abs(float(row["Pipe_m"]) * 1000 - is_["pipe_mm"]) > 2:
            wrong("lines.csv", ln["name"], "Pipe_m", row["Pipe_m"], f"{is_['pipe_mm'] / 1000:.3f}")
        if row["Tag"] != tags[ln["name"]]:
            wrong("lines.csv", ln["name"], "Tag", row["Tag"], f"{tags[ln['name']] or 'nothing'} as in the model")
        elif ln["name"] in number and row["Tag"] and str(number[ln["name"]]) not in row["Tag"] and ln["name"] not in row["Tag"]:
            wrong("lines.csv", ln["name"], "Tag", row["Tag"], f"one with its number {number[ln['name']]}")
    given = [t for t in tags.values() if t]
    out += [f"two lines have the tag {t}" for t in dict.fromkeys(given) if given.count(t) > 1]
    for ln in job:
        for v in ln["valves"]:
            row, is_ = next((r for r in valves if r["Valve"] == v["name"]), None), found.get(v["name"])
            if row is None or is_ is None:
                continue
            for cell, w in {"Kind": v["kind"], "Size": ln["size"].upper(), "Flange": is_["flange"], "Line": ln["name"], "Line_tag": tags.get(ln["name"], "")}.items():
                if row[cell] != w:
                    wrong("valves.csv", v["name"], cell, row[cell], w)
            for cell, w in zip(("X_mm", "Y_mm", "Z_mm", "Length_mm"), (*is_["at"], is_["long"])):
                if abs(float(row[cell]) - w) > 2:
                    wrong("valves.csv", v["name"], cell, row[cell], f"{w:.0f}")
    return out


CALLED = {"pressure_gauge": "pressure gauge", "thermometer": "thermometer", "pressure_transmitter": "pressure transmitter", "temperature_transmitter": "temperature transmitter"}


def instrument_problems(asked, rows, found, tags):
    """instruments.csv against the job's gauges ([{"name", "kind", "line", "case"}]), where they are in the model ({name: middle of the case, above the floor}) and the lines' tags there."""
    has, out = [r["Instrument"] for r in rows], []
    out += [f"instruments.csv leaves out {g['name']}" for g in asked if g["name"] not in has]
    out += [f"instruments.csv lists {n}, which the job doesn't have" for n in dict.fromkeys(has) if n not in [g["name"] for g in asked]]
    out += [f"instruments.csv lists {n} twice" for n in dict.fromkeys(has) if has.count(n) > 1]
    for g in asked:
        r = next((r for r in rows if r["Instrument"] == g["name"]), None)
        if r is None:
            continue
        for cell, w in (("Kind", CALLED[g["kind"]]), ("Line", g["line"]), ("Line_tag", tags.get(g["line"]) or ""), ("Case_mm", f"{g['case']:g}")):
            if r[cell] != w:
                out.append(f"instruments.csv: {cell} of {g['name']} says {r[cell] or 'nothing'}, expected {w or 'nothing'}")
        for cell, w in zip(("X_mm", "Y_mm", "Z_mm"), found.get(g["name"], ())):
            if abs(float(r[cell]) - w) > 2:
                out.append(f"instruments.csv: {cell} of {g['name']} says {r[cell]}, expected {w:.0f}")
    return out


def sheet_problems(roots, lines, valves, instruments=()):
    """What the printed lists say against both CSV files."""
    said = {"lines": [], "valves": [], "instruments": []}
    for root in roots:
        for g in root.getElementsByTagName("g"):
            if g.getAttribute("data-list") in said:
                said[g.getAttribute("data-list")].append((g.getAttribute("data-item"), {t.getAttribute("data-col"): "".join(c.data for c in t.childNodes) for t in g.getElementsByTagName("text")}))
    out = []
    both = lambda bar, c: " ".join(x for x in (f"{bar} bar" if bar else "", f"{c} °C" if c else "") if x)  # noqa: E731
    for kind, rows, key in (("lines", lines, "Line"), ("valves", valves, "Valve"), ("instruments", instruments, "Instrument")):
        names = [n for n, _ in said[kind]]
        want = [r[key] for r in rows]
        out += [f"the {kind[:-1]} list on the sheet leaves out {n}" for n in want if n not in names] + [f"the {kind[:-1]} list on the sheet has {n}, {kind}.csv doesn't" for n in names if n not in want]
        for n, cells in said[kind]:
            r = next((r for r in rows if r[key] == n), None)
            if r is None:
                continue
            line = r["Line"] + (f", {r['Line_tag']}" if r.get("Line_tag") else "")
            full = {"name": n, "kind": r["Kind"], "case": r["Case_mm"], "line": line, "place": f"{r['X_mm']} {r['Y_mm']} {r['Z_mm']}"} if kind == "instruments" else {"name": n, "tag": r["Tag"] or r["Size"], "from": r["From"], "to": r["To"], "design": both(r["Design_bar"], r["Design_C"]), "operating": both(r["Operating_bar"], r["Operating_C"]),
                    "insulation": r["Insulation"]} if kind == "lines" else {"name": n, "kind": r["Kind"], "size": r["Size"], "flange": r["Flange"], "line": r["Line"] + (f", {r['Line_tag']}" if r["Line_tag"] else ""),
                                                                           "place": f"{r['X_mm']} {r['Y_mm']} {r['Z_mm']}"}
            for cell, w in full.items():
                has = cells.get(cell, "").replace(",", "") if cell in ("design", "operating", "place") else cells.get(cell, "")
                if has != (w or "-") and not (has.endswith("…") and len(has) > 2 and w.startswith(has[:-1].rstrip())):
                    out.append(f"the {kind[:-1]} list on the sheet says {has!r} for {cell} of {n}, {kind}.csv {w!r}")
    return out
