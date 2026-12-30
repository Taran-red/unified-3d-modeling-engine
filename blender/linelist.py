"""What a line of pipe carries besides its shape: service, number, spec, design data and insulation, the tag made of them, and the rows of
lines.csv and valves.csv. Pure: check_job uses it too. The verifier reads the lists back with linelistcheck.py, which shares no code with this."""
import csv
import re

LINE_HEAD = ["Line", "Tag", "Size", "Service", "Number", "Spec", "Fluid", "From", "To", "Design_bar", "Design_C", "Operating_bar", "Operating_C", "Insulation", "Pipe_m", "Valves"]
INSTRUMENT_HEAD = ["Instrument", "Kind", "Line", "Line_tag", "Case_mm", "X_mm", "Y_mm", "Z_mm"]
VALVE_HEAD = ["Valve", "Kind", "Size", "Flange", "Length_mm", "Line", "Line_tag", "X_mm", "Y_mm", "Z_mm"]
FORMAT, FIRST = "{size}-{service}-{number}-{spec}-{insulation}", 101
PARTS = ("name", "size", "service", "number", "spec", "insulation")
TOKEN = re.compile(r"\{(\w+)(?::0?(\d))?\}")


def wanted(job):
    """Does this job get lines.csv and valves.csv? When it asks for them, even with nothing to add, or a pipe has data or gauges for them."""
    return "lists" in job["outputs"] or any("data" in f or f.get("gauges") for f in job["features"] if f["op"] == "pipe")


def _plain(v):
    return "" if v is None else f"{v:g}"


def tag(fmt, line):
    """The format with a line's own data in it; a part the line doesn't have goes, together with what separates it."""
    d = line["data"]
    ins = d.get("insulation")
    has = {"name": line["name"], "size": line["size"].upper(), "service": d.get("service"), "spec": d.get("spec"), "number": d.get("number"),
           "insulation": f"{ins['kind']}{_plain(ins.get('thickness_mm'))}" if ins else None}
    out, at = "", 0
    for m in TOKEN.finditer(fmt):
        between, v, at = fmt[at:m.start()], has[m[1]], m.end()
        if v is not None:
            out += (between if out or not m.start() or not re.fullmatch(r"[\W_]*", between) else "") + (f"{v:0{m[2]}d}" if m[2] and isinstance(v, int) else str(v))
    return out + fmt[at:]


def numbered(lines, first=FIRST):
    """{line's name: its number}: the job's own, or the next free one of its service."""
    taken = {(ln["data"]["service"], ln["data"]["number"]) for ln in lines if "service" in ln["data"] and "number" in ln["data"]}
    out = {}
    for ln in lines:
        service = ln["data"].get("service")
        if service is None:
            continue
        n = ln["data"].get("number")
        if n is None:
            n = first
            while (service, n) in taken:
                n += 1
            taken.add((service, n))
        out[ln["name"]] = n
    return out


def tags(lines, fmt=FORMAT, first=FIRST):
    """{line's name: (tag, number)} of every line with a service."""
    numbers = numbered(lines, first)
    return {ln["name"]: (tag(fmt, {**ln, "data": {**ln["data"], "number": numbers[ln["name"]]}}), numbers[ln["name"]]) for ln in lines if ln["name"] in numbers}


def problem(lines, fmt=FORMAT, first=FIRST):
    """Why these lines can't be numbered and tagged like that, or None."""
    unknown = [m[1] for m in TOKEN.finditer(fmt) if m[1] not in PARTS]
    if unknown or re.search(r"[{}]", TOKEN.sub("", fmt)):
        return f"line_tag {fmt!r}: {unknown[0] + ' is unknown' if unknown else 'its braces do not match'}; it can hold {', '.join('{' + p + '}' for p in PARTS)}, and {{number:4}} for four digits"
    seen = {}
    for ln in lines:
        key = (ln["data"].get("service"), ln["data"].get("number"))
        if None not in key and seen.setdefault(key, ln["name"]) != ln["name"]:
            return f"{seen[key]} and {ln['name']} are both line {key[0]} {key[1]}"
    seen = {}
    for name, (said, _) in tags(lines, fmt, first).items():
        if seen.setdefault(said, name) != name:
            return f"{seen[said]} and {name} would both be {said}: put {{number}} or {{name}} in line_tag"
    return None


def row(line, said, number, ends, length_mm, valves):
    d, ins = line["data"], line["data"].get("insulation")
    return dict(zip(LINE_HEAD, [line["name"], said or "", line["size"].upper(), d.get("service", ""), _plain(number), d.get("spec", ""), d.get("fluid", ""), *ends,
                                *(_plain(d.get(k)) for k in ("design_bar", "design_c", "operating_bar", "operating_c")),
                                " ".join([ins["kind"], *([f"{_plain(ins['thickness_mm'])} mm"] if "thickness_mm" in ins else [])]) if ins else "",
                                f"{length_mm / 1000:.3f}", "; ".join(valves)]))


def write(path, head, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, head)
        w.writeheader()
        w.writerows(rows)
