"""What a P&ID of this job's lines shows: read off the pipe runs as they were made, with what the job adds to it. pid.py draws it."""


def wanted(spec):
    """Does outputs.drawings ask for a P&ID? {} does: one with nothing added."""
    return spec.get("pid") not in (None, False)


def netlist(runs, asked, name_of, kind_of):
    """{"equipment", "lines", "instruments", "signals"} as pid.sheet() takes it. runs: [{"name", "tag", "meets": what both ends meet (an element, a tee's
    element, or None), "sides": which side of an exchanger they meet ("tube", "shell") where it is known, "pieces": [{"kind", "el", ...}] in order}]; name_of, kind_of: an element's name, and what a P&ID draws it as (None: a box)."""
    asked = asked if isinstance(asked, dict) else {}
    tees = {p["el"]: r["name"] for r in runs for p in r["pieces"] if p["kind"] == "tee"}
    branch = {el: {"kind": "tee", "line": r["name"], **({"end": end} if len({tees.get(m) for m in r["meets"]}) == 1 else {})}  # both ends on one line: a bypass
              for r in runs for el, end in zip(r["meets"], ("from", "to")) if el in tees}
    looks = {t: {"kind": v} if isinstance(v, str) else v for t, v in asked.get("equipment", {}).items()}
    control, equipment, lines = set(asked.get("control_valves", [])), {}, []
    gauges = []  # instruments that are in the model, on their pipes
    for r in runs:
        ends = []
        for el, side in zip(r["meets"], r.get("sides", (None, None))):
            if el is None:
                ends.append({"sheet": asked.get("open_ends", {}).get(r["name"], "Open end")})
            elif el in tees:
                ends.append({"line": tees[el]})
            else:
                tag = name_of(el)
                if equipment.setdefault(tag, el) != el:
                    raise ValueError(f"P&ID: two pieces of equipment are called {tag}: give each its own name")
                ends.append({"equipment": tag, **({"side": side} if side else {})})
        parts = []
        for p in r["pieces"]:
            if p["kind"] == "valve":
                parts.append({"kind": "control" if p["name"] in control else p["valve"], "tag": p["name"]})
            elif p["kind"] == "tee" and p["el"] in branch:
                parts.append(dict(branch[p["el"]]))
            elif p["kind"] == "gauge":
                parts.append({"kind": "tap", "tag": p["name"]})
                gauges.append({"tag": p["name"], "place": "field"})
            elif p["kind"] == "reducer":
                parts.append({"kind": "reducer", "tag": " x ".join(s["name"] for s in sorted(p["sizes"], key=lambda s: -s["dn"]))})
        lines.append({"name": r["name"], "tag": r["tag"] or "", "from": ends[0], "to": ends[1], "parts": parts})
    for t in [*looks, *(i["on"] for i in asked.get("instruments", []) if "on" in i)]:
        if t not in equipment:
            raise ValueError(f"P&ID: no line of this job meets equipment called {t}; the lines meet {', '.join(equipment) or 'none'}")
    if twice := {g["tag"] for g in gauges} & {i["tag"] for i in asked.get("instruments", [])}:
        raise ValueError(f"P&ID: {', '.join(sorted(twice))} sits on its pipe in the model and is shown from there: leave it out of instruments")
    of = {ln["name"]: ln for ln in lines}
    put = {}  # how many instruments already follow the same thing
    for i in asked.get("instruments", []):
        if "line" in i:
            parts, after = of[i["line"]]["parts"], i.get("after")
            at = next((k + 1 for k, p in enumerate(parts) if after in (p.get("tag"), p.get("line"))), None) if after else 0
            if at is None:
                raise ValueError(f"P&ID: {i['tag']} comes after {after}, which isn't on {i['line']}")
            n = put.get((i["line"], after), 0)
            parts.insert(at + n, {"kind": "tap", "tag": i["tag"]})
            put[(i["line"], after)] = n + 1
    return {"equipment": [{"tag": t, "kind": looks.get(t, {}).get("kind") or kind_of(el) or "box", "name": looks.get(t, {}).get("name", "")} for t, el in equipment.items()],
            "lines": lines,
            "instruments": gauges + [{"tag": i["tag"], "place": i.get("place", "field"), **({"on": i["on"]} if "on" in i else {})} for i in asked.get("instruments", [])],
            "signals": [{"from": s["from"], "to": s["to"], "kind": s.get("kind", "electric")} for s in asked.get("signals", [])]}
