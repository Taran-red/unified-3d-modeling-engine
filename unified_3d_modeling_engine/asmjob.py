"""Assembly jobs (document_type "assembly"): the JSON schema, parameters worked out to numbers, standard parts given their sizes, parts drawn here checked as part jobs,
and the rules a schema can't say. What leaves prepare() has numbers only.
"""
import json
from functools import lru_cache

from jsonschema import Draft202012Validator

from . import partjob, standardparts
from .state import ROOT

MOST_ITEMS = 2000


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "assembly.schema.json").read_text(encoding="utf-8")))


def names_of(step):
    """The items a step adds."""
    if step["op"] != "bolt":
        return [step["name"]]
    n = int(step["holes"]["count"])
    more = [""] + ([" washer"] if "washer" in step else []) + ([" nut"] if "nut" in step else []) + ([" nut washer"] if "washer" in step.get("nut", {}) else [])
    return [f"{step['name']}{kind} {i + 1}" for i in range(n) for kind in more]


def _faces(step):
    for m in step.get("mates", []):
        for ref in (m, m.get("against", {}), m.get("level_with", {})):
            if "face" in ref:
                yield ref["face"]
    if step["op"] == "bolt":
        yield step["head_on"]["face"]
        if "nut" in step:
            yield step["nut"]["face"]


def _others(step):
    """The items a step leans on."""
    if step["op"] == "mate":
        return [m[k]["item"] for m in step["mates"] for k in ("against", "level_with", "in_line_with", "same_way_as") if k in m]
    if step["op"] == "bolt":
        return [step["holes"]["item"], step["head_on"]["item"]] + ([step["nut"]["item"]] if "nut" in step else [])
    return []


def _bolt(step, parts):
    what, out, thread = step["name"], [], None
    for kind, name in (("screw", step["screw"]), ("washer", step.get("washer")), ("nut", step.get("nut", {}).get("part")), ("washer", step.get("nut", {}).get("washer"))):
        if name is None:
            continue
        p = parts.get(name)
        if p is None:
            out.append(f"{what}: there is no part {name!r}")
        elif p.get("kind") != kind:
            out.append(f"{what}: {name} is {'a ' + p['kind'] if 'kind' in p else 'not a standard part'}, not a {kind}")
        elif kind == "screw":
            thread = p["thread"]
        elif thread and p["thread"] != thread:
            out.append(f"{what}: a {p['thread']} {kind} doesn't go on a {thread} screw")
    return out


def _parts(job, problems):
    out = {}
    for name, p in job["parts"].items():
        if "standard" in p:
            try:
                out[name] = {**p, **standardparts.sizes(p)}
            except ValueError as exc:
                problems.append(f"{name}: {exc}")
        elif "from" in p:
            if p["from"] not in job.get("dependencies", {}):
                problems.append(f"{name}: there is no dependency {p['from']!r}")
            out[name] = p
        else:
            alone = {"schema_version": 1, "job_id": job["job_id"], "document_type": "part", "units": "mm", "description": name, "parameters": job["parameters"],
                     "part": {"name": name, **({"material": p["material"]} if "material" in p else {})}, "features": p["features"], "outputs": {"model": "part.step"}}
            made, wrong = partjob.prepare(alone)
            problems += [f"parts/{name}/{w}" for w in wrong]
            out[name] = {**p, "features": made["features"]} if made else p
    return out


def prepare(job):
    """(the job in plain numbers, problems). Only a job without problems may be made."""
    problems = [w for err in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in partjob._said(err)]
    if problems:
        return None, problems
    env = {}
    for name, value in job.get("parameters", {}).items():
        env[name] = partjob._numbers(value, env, f"parameters/{name}", problems)
    out = {**json.loads(json.dumps(job)), "parameters": env}
    drawn = {n: p["features"] for n, p in out["parts"].items() if "features" in p}  # a part job works its own numbers out
    for key in ("parts", "steps", "outputs", "validation"):
        if key in out:
            out[key] = partjob._numbers(out[key], env, key, problems if key != "parts" else [])
    for n, features in drawn.items():
        out["parts"][n]["features"] = features
    if problems:
        return out, problems
    out["parts"] = _parts(out, problems)
    if out["steps"][0]["op"] != "place":
        problems.append(f"{out['steps'][0]['name']}: the first step must place an item, for the others to lean on")
    there, used = [], set()
    for step in out["steps"]:
        for of in [step["of"]] if "of" in step else []:
            used.add(of)
            if of not in out["parts"]:
                problems.append(f"{step['name']}: there is no part {of!r}")
        problems += [f"{step['name']}: there is no item {o!r} before it" for o in dict.fromkeys(_others(step)) if o not in there]
        problems += [f"{step['name']}: face: give one of x, y and z" for f in _faces(step) if len(set(f) & set("xyz")) != 1]
        if step["op"] == "bolt":
            used |= {step["screw"], step.get("washer"), step.get("nut", {}).get("part"), step.get("nut", {}).get("washer")}
            problems += _bolt(step, out["parts"])
        new = names_of(step)
        problems += [f"two items are called {n!r}" for n in new if n in there]
        there += new
    if len(there) > MOST_ITEMS:
        problems.append(f"{len(there)} items: {MOST_ITEMS} at most")
    problems += [f"{n}: no step uses it" for n in out["parts"] if n not in used]
    want = out.get("validation", {})
    pairs = want.get("may_clash", []) + [g["between"] for g in want.get("gaps", [])]
    problems += [f"validation: there is no item {n!r}" for n in dict.fromkeys(n for p in pairs for n in p) if n not in there]
    problems += [f"validation: there is no part {n!r}" for n in want.get("count", {}) if n not in out["parts"]]
    problems += [f"validation: {' and '.join(g['between'])}: give mm or at_least_mm" for g in want.get("gaps", []) if ("mm" in g) == ("at_least_mm" in g)]
    asked = out["outputs"].get("drawing")
    cuts = asked.get("sections", []) if isinstance(asked, dict) else []
    problems += [f"outputs/drawing/sections/{c['name']}: there is no item {n!r}" for c in cuts for n in c.get("whole", []) if n not in there]
    problems += [f"outputs/drawing/sections: two are called {n}" for n in dict.fromkeys(c["name"] for c in cuts) if sum(c["name"] == n for c in cuts) > 1]
    return out, problems
