"""2D drafting jobs (document_type "drafting"): the JSON schema, and the rules a schema can't say: layers and blocks nobody made, shapes without a size,
changes without a drawing to change. What only the base file can tell (its layers, what a choice finds) is looked at when the job runs."""
import json
import math
from collections import Counter
from functools import lru_cache

from jsonschema import Draft202012Validator

from . import partjob
from .state import ROOT

CHANGES = ("move", "copy", "rotate", "delete", "change_layer", "replace_text", "set_attribute", "rename_layer")
FORBIDDEN = set('<>/\\":;?*|=`,') | {chr(c) for c in range(32)}


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "drafting.schema.json").read_text(encoding="utf-8")))


def _bad_name(name):
    if name != name.strip():
        return "starts or ends with a space"
    wrong = sorted(set(name) & FORBIDDEN)
    return "has " + " ".join(repr(c) for c in wrong) + ", which a DXF doesn't allow in names" if wrong else None


def _names(things, what):
    """Problems of the names given to new layers or blocks."""
    out = [f"{what} {t['name']!r} {why}" for t in things if (why := _bad_name(t["name"]))]
    return out + [f"{what} {n!r} is there twice; capitals make no difference" for n, k in Counter(t["name"].lower() for t in things).items() if k > 1]


def _shape(f):
    """What is wrong with the size of one drawn thing."""
    op = f["op"]
    if op == "line" and f["from"] == f["to"]:
        return "from and to are the same point"
    if op == "polyline":
        p, closed = f["points"], f.get("closed", False)
        if any(a[:2] == b[:2] for a, b in zip(p, p[1:] + (p[:1] if closed else []))):
            return "two points that follow each other are the same" + ("; closed joins the last to the first by itself" if closed else "")
        if closed and len(p) < 3 and not any(len(q) == 3 and q[2] for q in p):
            return "a closed outline needs three points, or a bulge"
    if op == "arc" and math.isclose((f["to_deg"] - f["from_deg"]) % 360 % 360, 0, abs_tol=1e-9):
        return "it starts where it ends; a full turn is a circle"
    if op == "hatch":
        from shapely.geometry import Polygon
        area = Polygon(f["points"])
        if not area.is_valid or area.area <= 0:
            return "its outline crosses itself or has no area"
        if "scale" in f and f.get("pattern", "SOLID") == "SOLID":
            return "a SOLID area has no scale"
    if op == "dimension":
        (x0, y0), (x1, y1), (x, y), way = f["from"], f["to"], f["line_at"], f["direction"]
        if {"horizontal": x0 == x1, "vertical": y0 == y1, "aligned": (x0, y0) == (x1, y1)}[way]:
            return f"there is no {'' if way == 'aligned' else way + ' '}distance between its points"
        long = math.hypot(x1 - x0, y1 - y0)
        if {"horizontal": y == y0 == y1, "vertical": x == x0 == x1, "aligned": abs((x1 - x0) * (y - y0) - (y1 - y0) * (x - x0)) / long < 1e-9 * max(1, long)}[way]:
            return "its line would run through the points it measures; put line_at beside them"
    return None


def _change(f):
    """What is wrong with one change."""
    op, window = f["op"], f.get("select", {}).get("window")
    if window and (window[0] >= window[2] or window[1] >= window[3]):
        return "select.window is [x0, y0, x1, y1] with x0 < x1 and y0 < y1"
    if op in ("move", "copy") and f["by"] == [0, 0]:
        return "by [0, 0] goes nowhere"
    if op == "rotate" and f["angle_deg"] % 360 == 0:
        return "a full turn or none changes nothing"
    if op == "replace_text" and f["find"] == f["replace"]:
        return "find and replace are the same"
    if op == "rename_layer":
        if f["from"].lower() == "0" or f["to"].lower() == "0":
            return "layer 0 is in every drawing and keeps its name"
        if f["from"] == f["to"]:
            return "from and to are the same name"
        if why := _bad_name(f["to"]):
            return f"{f['to']!r} {why}"
    return None


def _blocks(job):
    """Problems with inserts, in the drawing and in blocks: blocks nobody made, attributes they lack, blocks that hold themselves."""
    made, out = {b["name"].lower(): b for b in job.get("blocks", [])}, []
    places = [(f["id"], f) for f in job["features"]] + [(f"block {b['name']!r}", f) for b in job.get("blocks", []) for f in b["features"]]
    for where, f in places:
        if f["op"] != "insert":
            continue
        block = made.get(f["block"].lower())
        if block is None:
            out.append(f"{where}: there is no block {f['block']!r}")
            continue
        out += [f"{where}: block {f['block']!r} has no attribute {tag!r}" for tag in f.get("attributes", {}) if tag not in {a["tag"] for a in block.get("attributes", [])}]
    for b in job.get("blocks", []):
        out += [f"block {b['name']!r}: attribute {t!r} is there twice" for t, k in Counter(a["tag"] for a in b.get("attributes", [])).items() if k > 1]
        seen, todo = set(), [b["name"].lower()]
        while todo:
            inside = {f["block"].lower() for f in made.get(todo.pop(), {"features": []})["features"] if f["op"] == "insert"} - seen
            seen |= inside
            todo += inside
        if b["name"].lower() in seen:
            out.append(f"block {b['name']!r} holds itself")
    return out


def _new(job):
    out = [] if "units" in job else ["say the units of the drawing: what 1 stands for"]
    if job.get("dependencies"):
        out.append("dependencies are for a base file to change: name it in base")
    out += [f"{f['id']}: {f['op']} changes a drawing, and this job has no base" for f in job["features"] if f["op"] in CHANGES]
    known = {"0", *(layer["name"].lower() for layer in job.get("layers", []))}
    asked = [(f["id"], f["layer"]) for f in job["features"] if "layer" in f]
    for b in job.get("blocks", []):
        asked += [(f"block {b['name']!r}", x["layer"]) for x in (*b["features"], *b.get("attributes", [])) if "layer" in x]
    out += [f"{who}: there is no layer {name}; add it to layers" for who, name in dict.fromkeys(asked) if name.lower() not in known]
    return out + _names(job.get("blocks", []), "block") + _blocks(job)


def _onto(job):
    """A job that changes a base file."""
    out = [] if job["base"] in job.get("dependencies", {}) else [f"base: there is no dependency {job['base']!r}"]
    if "units" in job:
        out.append("leave out units: the base file keeps its own")
    if "blocks" in job:
        out.append("blocks can't be added to a base file; insert one that it has")
    out += [f"{f['id']}: a dimension can only be drawn in a new drawing, not added to a base file" for f in job["features"] if f["op"] == "dimension"]
    return out + [f"{f['id']}: only a SOLID area can be added to a base file, not {f['pattern']}" for f in job["features"] if f["op"] == "hatch" and f.get("pattern", "SOLID") != "SOLID"]


def prepare(job) -> tuple[dict | None, list[str]]:
    problems = [w for e in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in partjob._said(e)]
    if problems:
        return None, problems
    out = [f"id {i!r} is there twice" for i, k in Counter(f["id"] for f in job["features"]).items() if k > 1]
    out += _names(job.get("layers", []), "layer")
    if any(layer["name"] == "0" for layer in job.get("layers", [])):
        out.append("layer '0' is in every drawing; leave it out")
    out += _onto(job) if "base" in job else _new(job)
    drawn = [(f["id"], f) for f in job["features"]] + [(f"block {b['name']!r}, {f['op']}", f) for b in job.get("blocks", []) for f in b["features"]]
    out += [f"{who}: {why}" for who, f in drawn if (why := _change(f) if f["op"] in CHANGES else _shape(f))]
    return job, out
