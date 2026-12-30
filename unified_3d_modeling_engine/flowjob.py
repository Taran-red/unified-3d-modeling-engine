"""Flow diagram jobs (document_type "flow_diagram"): the JSON schema, and the rules a schema can't say. Above all: what flows into each piece of equipment flows
out of it, in total and component by component."""
import json
from functools import lru_cache

from jsonschema import Draft202012Validator

from . import partjob
from .state import ROOT


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "flow.schema.json").read_text(encoding="utf-8")))


def flow(stream):
    """A stream's kg/h; None where the job doesn't say."""
    return sum(stream["components_kg_h"].values()) if "components_kg_h" in stream else stream.get("flow_kg_h")


def _groups(job):
    """What has to add up: [(equipment, its side or None, streams in, streams out)]; an exchanger's sides each on their own."""
    out = []
    for e in job["equipment"]:
        sides = {}
        for s in job["streams"]:
            for way, k in (("to", 0), ("from", 1)):
                if s[way].get("equipment") == e["tag"]:
                    sides.setdefault(s[way].get("side"), ([], []))[k].append(s)
        out += [(e, side, *ends) for side, ends in sides.items()]
    return out


def _called(e, side):
    return e["tag"] + (f", {side} side" if side else "")


def balance(job):
    """(problems, [what can't be worked out and why])."""
    out, open_ = [], []
    share = job.get("validation", {}).get("balance_pct", 0.5) / 100
    for e, side, into, off in _groups(job):
        if e.get("storage"):
            continue
        name = _called(e, side)
        if not into or not off:
            out.append(f"{name}: nothing {'leaves' if into else 'comes into'} it; draw the missing stream, or say storage true if it fills up or runs empty")
            continue
        unsaid = [s["number"] for s in into + off if flow(s) is None]
        if unsaid:
            open_.append(f"{name}: stream {', '.join(unsaid)} has no flow")
            continue
        a, b = sum(map(flow, into)), sum(map(flow, off))
        most = share * max(a, b)
        if abs(a - b) > most:
            out.append(f"{name}: {a:g} kg/h comes in (stream {', '.join(s['number'] for s in into)}) and {b:g} kg/h goes out (stream {', '.join(s['number'] for s in off)}): "
                       "correct the flows, or add the stream that is missing")
            continue
        if e.get("reaction"):
            continue
        if not all("components_kg_h" in s for s in into + off):
            if any("components_kg_h" in s for s in into + off):
                open_.append(f"{name}: only its total, stream {', '.join(s['number'] for s in into + off if 'components_kg_h' not in s)} has no components")
            continue
        for c in dict.fromkeys(c for s in into + off for c in s["components_kg_h"]):
            p, q = (sum(s["components_kg_h"].get(c, 0) for s in v) for v in (into, off))
            if abs(p - q) > most:
                out.append(f"{name}: {p:g} kg/h of {c} comes in and {q:g} kg/h goes out: correct the flows, or say reaction true if it is made or used up there")
    return out, open_


def prepare(job):
    """(the job, problems). Only a job without problems may be drawn."""
    problems = [w for err in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in partjob._said(err)]
    if problems:
        return None, problems
    out, blocks = json.loads(json.dumps(job)), job["diagram"]["kind"] == "block"
    kinds = {}
    for e in out["equipment"]:
        if e["tag"] in kinds:
            problems.append(f"{e['tag']} is there twice")
        kinds[e["tag"]] = e.get("kind")
        if blocks and ("kind" in e or "name" in e):
            problems.append(f"{e['tag']}: a block diagram draws named boxes: leave out kind and name, the tag is what the box says")
        if not blocks and "kind" not in e:
            problems.append(f"{e['tag']}: say its kind: which symbol a process diagram draws it with")
    numbers, met = set(), set()
    for s in out["streams"]:
        what = f"stream {s['number']}"
        if s["number"] in numbers:
            problems.append(f"{what} is there twice")
        numbers.add(s["number"])
        if "components_kg_h" in s and "flow_kg_h" in s:
            problems.append(f"{what}: give flow_kg_h or components_kg_h, not both: the components add up to its flow")
        if "sheet" in s["from"] and "sheet" in s["to"]:
            problems.append(f"{what} meets no equipment of this diagram")
        if "equipment" in s["from"] and s["from"]["equipment"] == s["to"].get("equipment"):
            problems.append(f"{what} leaves {s['from']['equipment']} and comes back into it")
        for way in ("from", "to"):
            t = s[way].get("equipment")
            if t is None:
                continue
            met.add(t)
            if t not in kinds:
                problems.append(f"{what}: there is no equipment {t}")
            elif "side" in s[way] and kinds[t] != "exchanger":
                problems.append(f"{what}: {t} is no exchanger, so it has no {s[way]['side']} side")
    problems += [f"no stream meets {t}" for t in kinds if t not in met]
    for t, kind in kinds.items():
        for at in ("top", "bottom"):
            there = [s["number"] for s in out["streams"] for w in ("from", "to") if s[w].get("equipment") == t and s[w].get("at") == at]
            if there and kind in ("pump", "compressor", "exchanger"):
                problems.append(f"stream {there[0]}: {t} is drawn round, as {kind}s are: leave out at" + (" and say side" if kind == "exchanger" else ""))
            elif len(there) > 1:
                problems.append(f"streams {', '.join(there)} all meet {t} at the {at}: one at most")
        ends = [s[w] for s in out["streams"] for w in ("from", "to") if s[w].get("equipment") == t]
        if kind == "exchanger" and 0 < sum("side" in e for e in ends) < len(ends):
            problems.append(f"{t}: say side (tube or shell) on every stream that meets it, or on none")
    return out, problems or balance(out)[0]
