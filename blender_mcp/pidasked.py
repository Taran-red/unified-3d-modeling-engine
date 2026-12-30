"""outputs.drawings.pid, checked before a run: every line, valve and instrument it names is one the job has."""


def problems(asked, features):
    """What is wrong with the P&ID a job asks for: messages. features: the job's, loops and racks written out."""
    if asked is None or asked is False:  # {} is a P&ID with nothing added
        return []
    pipes = {f["name"]: f for f in features if f["op"] == "pipe"}
    if not pipes:
        return ["a P&ID shows the lines of the job's pipe features, and it has no pipe"]
    if asked is True:
        return []
    out = []
    valves = {v["name"] for f in pipes.values() for v in f.get("valves", [])}
    for n in asked.get("open_ends", {}):
        if n not in pipes:
            out.append(f"open_ends names {n}, which is no line of this job")
        elif all("on" in pipes[n].get(w, {}) for w in ("from", "to")):
            out.append(f"open_ends names {n}, but {n} has no open end")
    out += [f"control_valves names {v}, which is no valve of this job" for v in asked.get("control_valves", []) if v not in valves]
    tags = set()
    gauges = {g["name"] for f in pipes.values() for g in f.get("gauges", [])}
    for i in asked.get("instruments", []):
        t = i["tag"]
        if t in gauges:
            out.append(f"instrument {t} is a gauge on its pipe and shown from there: leave it out of instruments")
            continue
        if t in tags or t in valves or t in pipes:
            out.append(f"instrument {t}: there is another {t}")
        tags.add(t)
        if "line" in i and "on" in i:
            out.append(f"instrument {t} is both on line {i['line']} and on {i['on']}: say one")
        elif "line" in i and i["line"] not in pipes:
            out.append(f"instrument {t} is on {i['line']}, which is no line of this job")
        elif "after" in i and "line" not in i:
            out.append(f"instrument {t} comes after {i['after']}: say on which line")
        elif "after" in i and i["after"] not in {v["name"] for v in pipes[i["line"]].get("valves", [])} | set(pipes):
            out.append(f"instrument {t} comes after {i['after']}, which is no valve or branch of {i['line']}")
        elif "line" not in i and "on" not in i and not any(t in (s["from"], s["to"]) for s in asked.get("signals", [])) and i.get("place", "field") == "field":
            out.append(f"instrument {t} is on no line, on no equipment and wired to nothing")
    known = tags | gauges | set(asked.get("control_valves", [])) | {v["name"] for f in pipes.values() for v in f.get("valves", []) if v["kind"] == "control"}
    for s in asked.get("signals", []):
        out += [f"a signal goes to or from {t}, which is neither an instrument nor a control valve" for t in (s["from"], s["to"]) if t not in known]
    return out
