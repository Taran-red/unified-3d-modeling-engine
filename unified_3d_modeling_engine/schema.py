"""Job validation: JSON Schema first, then the cross-field rules a schema can't express.

Loops (`repeat`, `grid`) are expanded into ordinary features first (unified_3d_modeling_engine.loops): the job as written is checked
against the schema, expanded, and the expanded job is checked again and is what gets hashed, built and verified.
Problems in a feature a loop made name where it came from, e.g. `features/2 (repeat, i=1, j=0) → features/0`.
"""
import difflib
import importlib.util
import json
import re
import sys
from functools import lru_cache

from jsonschema import Draft202012Validator

from . import asmjob, draftjob, dwg, elecjob, flowjob, fluidjob, framejob, loops, partjob, pidasked, pipespecs, racklines, sheetjob, skill_index, stations
from .state import ROOT

PREDEFINED = {"project", "site", "building", "body"}
# What agents (and people) tend to write -> the job format's own names, for "did you mean".
SYNONYMS = {"wall": "host", "slab": "host", "storey": "container", "story": "container", "level": "container",
            "position_mm": "location_mm", "position": "location_mm", "origin_mm": "location_mm", "origin": "location_mm",
            "rotation": "rotation_z_deg", "polygon_mm": "outline_mm", "points_mm": "outline_mm", "alias": "as", "id": "as",
            "sill_height_mm": "sill_mm", "elevation_mm": "base_mm", "class": "ifc_class", "function": "call",
            "arguments": "args", "route": "via", "waypoints": "via", "path_mm": "via", "dn": "size", "diameter": "size", "nominal_size": "size",
            "start": "from", "end": "to", "nozzle": "on", "direction": "direction_deg", "slope": "slope_1_in", "slope_deg": "pitch_deg", "angle_deg": "pitch_deg"}


@lru_cache(maxsize=1)
def _validator():
    schema = json.loads((ROOT / "schemas" / "job.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _explain(err):
    """A feature failing `oneOf` only says "not valid under any of the given schemas". Report the errors of the
    branch for its op instead (or the unknown op), which name the actual field."""
    inst = err.instance
    if err.validator == "oneOf" and isinstance(inst, dict) and "op" not in inst:
        # true-or-object outputs (quantities, drawings): an object is wrong in its object branch
        subs = [sub for sub in err.context if sub.validator != "type"]
        return subs or [err]
    if err.validator != "oneOf" or not isinstance(inst, dict) or "op" not in inst:
        return [err]
    by_branch = {}
    for sub in err.context:
        by_branch.setdefault(sub.relative_schema_path[0], []).append(sub)
    for subs in by_branch.values():
        if not any(s.validator == "const" and list(s.relative_path) == ["op"] for s in subs):
            return _name_fields(subs, inst["op"])  # the branch whose op matched: its errors are the real ones
    ops = [b["properties"]["op"]["const"] for b in err.validator_value]
    err.message = f"unknown op {inst['op']!r}" + _did_you_mean(str(inst["op"]), ops, "ops")
    return [err]


def _did_you_mean(name, known, what="its fields", free=None):
    """", did you mean 'host'?" for a likely slip, else the names that do exist. free: the names worth suggesting
    (default all of them; a field the feature already has isn't what a wrong name meant)."""
    free = known if free is None else free
    guess = SYNONYMS.get(name.lower())
    if guess not in free:
        guess = next(iter(difflib.get_close_matches(name.lower(), free, 1, 0.72)), None)
    return f", did you mean {guess!r}?" if guess else f" ({what}: {', '.join(known)})"


def _name_fields(errors, op):
    """One problem per wrong field, with the likely right name, and one for all the missing fields together (a field
    that a "did you mean" already points at isn't also reported missing)."""
    out, missing, guessed = [], [], set()
    for e in errors:
        if e.validator == "required" and isinstance(e.instance, dict):
            missing.append(e)
        elif e.validator == "additionalProperties" and isinstance(e.instance, dict) and "properties" in e.schema:
            known = [k for k in e.schema["properties"] if k != "op"]
            free = [k for k in known if k not in e.instance]
            parts = []
            for name in sorted(set(e.instance) - set(e.schema["properties"])):
                hint = _did_you_mean(name, known, free=free)
                guessed.update(k for k in free if hint == f", did you mean {k!r}?")
                parts.append(f"{name!r} is not a field here{hint}")
            e.message = "; ".join(parts)
            out.append(e)
        else:
            out.append(e)
    by_place = {}
    for e in missing:
        by_place.setdefault(tuple(e.absolute_path), []).append(e)
    for group in by_place.values():
        e = group[0]
        names = [n for n in e.validator_value if n not in e.instance and n not in guessed]
        if names:
            e.message = f"{op if e.instance.get('op') == op else e.absolute_path[-1]} needs {', '.join(names)}"
            out.append(e)
    return out


def _walk(value):
    """Yield every string and every dict found inside a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def _aliases_used(value):
    return {s[1:] for s in _walk(value) if isinstance(s, str) and s.startswith("$") and len(s) > 1}


def _params_used(value):
    return {d["param"] for d in _walk(value) if isinstance(d, dict) and isinstance(d.get("param"), str)}


def _measures(value):
    """Every value under a *_mm or *_deg key (positions, sizes, angles): parameters used there must be numbers."""
    if isinstance(value, dict):
        out = []
        for k, v in value.items():
            out.extend([v] if k.endswith(("_mm", "_deg")) else _measures(v))
        return out
    if isinstance(value, list):
        return [m for item in value for m in _measures(item)]
    return []


def _number(value, parameters):
    """A job number (literal, param, neg, sum) worked out, or None when it can't be."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict) and len(value) == 1:
        (kind, inner), = value.items()
        if kind == "param":
            return _number(parameters.get(inner), {})
        if kind == "neg":
            v = _number(inner, parameters)
            return None if v is None else -v
        if kind == "sum":
            parts = [_number(x, parameters) for x in inner]
            return None if None in parts else sum(parts)
    return None


def _overlapping_openings(features, parameters):
    """Doors and windows that overlap in the same wall. Every other check passes on these: each sits in its own hole.
    Openings without a fill may overlap (that is how an L-shaped hole is made)."""
    by_host = {}
    for i, f in enumerate(features):
        if f["op"] == "opening" and f.get("fill"):
            x, w, z, h = (_number(f.get(k, 0), parameters) for k in ("offset_mm", "width_mm", "sill_mm", "height_mm"))
            if None not in (x, w, z, h):
                by_host.setdefault(json.dumps(f["host"], sort_keys=True), []).append((x, x + w, z, z + h, i, f["name"]))
    problems = []
    for rows in by_host.values():
        rows.sort()
        for n, a in enumerate(rows):
            for b in rows[n + 1:]:
                if b[0] >= a[1] - 0.5:
                    break
                along, up = min(a[1], b[1]) - b[0], min(a[3], b[3]) - max(a[2], b[2])
                if along > 0.5 and up > 0.5:
                    first, second = sorted((a, b), key=lambda r: r[4])
                    problems.append(f"features[{second[4]}] (opening): '{second[5]}' overlaps '{first[5]}' in the same "
                                    f"wall by {along:.0f} mm along it and {up:.0f} mm in height")
    return problems


@lru_cache(maxsize=None)
def _shapes(name="shapes"):
    """The builder's own geometry (blender/shapes.py, railings.py, framing.py: plain numbers, no Blender), to refuse a shape before a run."""
    spec = importlib.util.spec_from_file_location(f"unified_3d_{name}", ROOT / "blender" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "blender"))  # some of them use each other
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / "blender"))
    return module


def _dormer_fields(f, parameters):
    """What can't be right about a dormer or a roof window whatever roof it is in; the run says whether it fits its own."""
    size = {k: _number(f[k], parameters) for k in ("width_mm", "height_mm", "window_width_mm", "window_height_mm", "wall_mm") if k in f}
    out = [f"{k} must be more than 0" for k, x in size.items() if x is not None and x <= 0]
    if f["op"] == "roof_window" or out:
        return out
    wide, glass, wall = size["width_mm"], size["window_width_mm"], size.get("wall_mm", 150.0)
    if None not in (wide, glass, wall) and glass > wide - 2 * wall - 100:
        out.append(f"the window is too wide: a front of {wide:.0f} mm has room for {max(wide - 2 * wall - 100, 0):.0f} mm between its side walls")
    pitch = _number(f["pitch_deg"], parameters) if "pitch_deg" in f else None
    if pitch is not None and not 0 <= pitch <= 60:
        out.append(f"pitch_deg is 0 to 60, not {pitch:g}")
    elif pitch is not None and pitch < 5 and f.get("shape", "gable") == "gable":
        out.append("a gable needs a pitch of 5 degrees or more; for a flat roof give shape shed")
    return out


def _unbuildable(f, parameters, stair=None, pipes=None, hall=None, skin=None):
    """Why this wall, column, beam, stair, railing, roof or pipe can't be built, or None (also when a number isn't known until the run).
    stair: the feature a railing goes on (a stair or a ramp). pipes: the earlier pipe features by alias. hall: the steel_hall a cladding or
    foundations belong to, skin: its hall_cladding."""
    shapes = _shapes()
    def n(field, default=None, of=f): return _number(of.get(field, default), parameters)
    def many(field, *keys): return [{**p, **{k: n(k + "_mm", 0, p) for k in keys if k + "_mm" in p}} for p in f.get(field, [])]
    try:
        if f["op"] == "wall" and "through_mm" in f:
            points = [[_number(c, parameters) for c in f[k]] for k in ("start_mm", "through_mm", "end_mm")]
            numbers = [c for p in points for c in p] + [n("thickness_mm")]
            if None not in numbers:
                shapes.curved_wall(*points, n("thickness_mm"), f.get("align", "center"))
        elif f["op"] in ("column", "beam"):
            said = f["profile"]
            if not isinstance(said, str):
                said = {k.removesuffix("_mm"): v if k == "shape" else _number(v, parameters) for k, v in said.items()}
            if isinstance(said, str) or None not in said.values():
                _shapes("framing").section(said)
            if f["op"] == "column" and n("height_mm") is not None and n("height_mm") <= 0:
                return "height_mm must be more than 0"
            ends = [[_number(c, parameters) for c in f[k]] for k in ("start_mm", "end_mm") if k in f]
            tops = [n("top_mm"), n("end_top_mm")] if "end_top_mm" in f else [0, 0]
            if ends and None not in ends[0] + ends[1] + tops:
                _shapes("framing").slope(*ends, tops[1] - tops[0], f.get("cut", "plumb" if f.get("kind") == "rafter" else "square") == "plumb")
        elif f["op"] == "steel_hall":
            made = _hall(f, parameters)
            return made if isinstance(made, str) else None
        elif f["op"] == "pipe_rack":
            made = _rack(f, parameters)
            return made if isinstance(made, str) else None
        elif f["op"] == "vessel":
            return _unbuildable_vessel(f, parameters)
        elif f["op"] == "equipment":
            return _unbuildable_equipment(f, parameters)
        elif f["op"] == "platform":
            return _unbuildable_platform(f, parameters)
        elif f["op"] == "pallet_racking":
            return _unbuildable_racking(f, parameters)
        elif f["op"] == "conveyor":
            return _unbuildable_conveyor(f, parameters)
        elif f["op"] == "overhead_crane":
            return _unbuildable_crane(f, parameters)
        elif f["op"] in ("duct", "cable_tray"):
            return _unbuildable_run(f, parameters)
        elif f["op"] == "hall_cladding":
            return _unbuildable_cladding(f, parameters, hall)
        elif f["op"] == "footing":
            return _unbuildable_footing(f, parameters)
        elif f["op"] in ("pit", "bund"):
            return _unbuildable_pit(f, parameters)
        elif f["op"] == "loading_dock":
            return _unbuildable_dock(f, parameters)
        elif f["op"] == "floor_joints":
            return _unbuildable_joints(f, parameters)
        elif f["op"] == "hall_foundations":
            return _unbuildable_foundations(f, parameters, hall, skin)
        elif f["op"] == "ramp" or stair and stair["op"] == "ramp":
            of, ramps = stair or f, _shapes("ramps")
            landings = None if "landings" not in of else [{"turn": p["turn"], **{k: n(k + "_mm", 0, p) for k in ("up", "length", "gap") if k + "_mm" in p}} for p in of["landings"]]
            size = [n("height_mm", None, of), n("width_mm", None, of), n("slope_1_in", 12, of)]
            thick, top = n("thickness_mm", None, of) if "thickness_mm" in of else None, n("top_landing_mm", 0, of)
            if None in [*size, top, *(v for p in landings or [] for v in p.values())] or ("thickness_mm" in of) != (thick is not None):
                return None
            try:
                made = ramps.layout(*size, landings, thick, top)
            except ValueError as exc:
                return str(exc) if f is of else None  # else it is said of the ramp itself
            if f is not of:
                where, rail = ramps.beside(made, size[1], f["side"], f.get("leave_top_landing_open", False)), [n("height_mm", 1000), n("gap_mm", 100)]
                if None not in rail:
                    _shapes("railings").build(where, *rail)
        elif f["op"] in ("stair", "railing"):
            of = stair or f
            landings = [{"turn": p["turn"], "after": n("after", None, p), **{k: n(k + "_mm", 0, p) for k in ("length", "gap") if k + "_mm" in p}}
                        for p in of.get("landings", [])]
            numbers = [n("height_mm", None, of), n("going_mm", 280, of), n("waist_mm", 150, of), n("width_mm", None, of)]
            risers = n("risers", None, of) if "risers" in of else None
            known = [*numbers, *(v for p in landings for k, v in p.items() if k in ("after", "length", "gap"))]
            if f["op"] == "stair":
                if None not in known and ("risers" in f) == (risers is not None):
                    shapes.stair_flights(*numbers, landings, risers)
                return None
            size, rails, where = [n("height_mm", 1000), n("gap_mm", 100)], _shapes("railings"), None
            if stair:
                if None not in known and ("risers" in of) == (risers is not None):
                    try:
                        flights = shapes.stair_flights(*numbers, landings, risers)
                    except ValueError:
                        return None  # said of the stair itself
                    where = rails.beside(flights, numbers[3], f["side"])
            else:
                path = [[_number(c, parameters) for c in p] for p in f["path_mm"]]
                if None not in [c for p in path for c in p]:
                    where = rails.along(path, f.get("closed", False))
            if where and None not in size:
                rails.build(where, *size)
        elif f["op"] == "roof":
            wings = many("wings", "offset", "width", "length")
            size = [_number(c, parameters) for c in f["size_mm"]]
            numbers = [*size, n("pitch_deg"), n("thickness_mm"), n("overhang_mm", 0)]
            if None not in [*numbers, *(w[k] for w in wings for k in ("offset", "width", "length"))]:
                shapes.roof(f["shape"], *numbers, ridge=f.get("ridge"), low_side=f.get("low_side"), wings=wings)
        elif f["op"] == "pipe":
            return _unbuildable_pipe(f, parameters, pipes or {})
    except ValueError as exc:
        return str(exc)


def _section(said, parameters):
    """framing.section() of a job's profile, or None when a size isn't known until the run."""
    if not isinstance(said, str):
        said = {x.removesuffix("_mm"): v if x == "shape" else _number(v, parameters) for x, v in said.items()}
        if None in said.values():
            return None
    return _shapes("framing").section(said)


def _hall(f, parameters):
    """halls.layout() of a steel_hall step, why its bays make no sense, or None when a number isn't known until the run."""
    n = lambda field, default=None: _number(f.get(field, default), parameters)  # noqa: E731
    made = {k: _section(f[k], parameters) for k in ("column", "rafter", "eaves_beam", "brace")}
    if ("bays_mm" in f) == ("bays" in f) or ("bays" in f) != ("bay_mm" in f):
        return "give either bay_mm and bays (bays all alike), or bays_mm (the length of each)"
    bays = [_number(b, parameters) for b in f["bays_mm"]] if "bays_mm" in f else [n("bay_mm"), n("bays")]
    more = {k: n(k + "_mm") for k in ("haunch_length", "haunch_depth", "apex_haunch") if k + "_mm" in f}
    size = [n("span_mm"), n("eaves_mm"), n("pitch_deg", 6), n("spans", 1), n("base_plate_mm", 25)]
    if None in [*made.values(), *bays, *more.values(), *size]:
        return None
    if "bays" in f:
        if bays[1] != int(bays[1]) or not 1 <= bays[1] <= 200:
            return f"bays is a whole number from 1 to 200, not {bays[1]:g}"
        bays = [bays[0]] * int(bays[1])
    return _shapes("halls").layout(size[0], bays, size[1], size[2], **made, spans=size[3], plate=size[4], braced=f.get("braced_bays"), **more)


def _rack(f, parameters):
    """racks.layout() of a pipe_rack step, why its bays make no sense, or None when a number isn't known until the run."""
    n = lambda field, default=None: _number(f.get(field, default), parameters)  # noqa: E731
    made = {k: _section(f[k], parameters) for k in ("column", "beam", "stringer", "brace")}
    if ("bays_mm" in f) == ("bays" in f) or ("bays" in f) != ("bay_mm" in f):
        return "give either bay_mm and bays (bays all alike), or bays_mm (the length of each)"
    bays = [_number(b, parameters) for b in f["bays_mm"]] if "bays_mm" in f else [n("bay_mm"), n("bays")]
    levels, size = [_number(z, parameters) for z in f["levels_mm"]], [n("width_mm"), n("beams_between", 1), n("base_plate_mm", 25)]
    if None in [*made.values(), *bays, *levels, *size]:
        return None
    if "bays" in f:
        if bays[1] != int(bays[1]) or not 1 <= bays[1] <= 200:
            return f"bays is a whole number from 1 to 200, not {bays[1]:g}"
        bays = [bays[0]] * int(bays[1])
    return _shapes("racks").layout(size[0], bays, levels, **made, between=size[1], plate=size[2], braced=f.get("braced_bays"))


def _unbuildable_vessel(f, parameters):
    """Why a tank, vessel or silo can't be built, or None."""
    unknown = []

    def n(v):
        got = _number(v, parameters)
        unknown.append(got is None)
        return 1.0 if got is None else got
    vessels, least = _shapes("vessels"), n(f.get("holds_m3", 0))
    asked = vessels.read(n, f)
    if any(unknown):
        return None
    holds = vessels.layout(**asked)["holds_m3"]
    return f"it holds {holds:.1f} m3, not {least:g}" if holds < least else None


def _unbuildable_equipment(f, parameters):
    """Why a pump, an exchanger or another machine can't be built, or None."""
    unknown = []

    def n(v):
        got = _number(v, parameters)
        unknown.append(got is None)
        return 1.0 if got is None else got
    machines = _shapes("machines")
    try:
        machines.layout(n, f)
    except ValueError:
        if not any(unknown):
            raise
    return None


def _unbuildable_racking(f, parameters):
    """Why a pallet_racking step can't work, or None."""
    n = lambda v: _number(v, parameters)  # noqa: E731
    if len(f["rows"]) > 1 and "aisle_mm" not in f:
        return "with more than one row it needs aisle_mm, the way between them"
    more = {k: n(f[k + "_mm"]) for k in ("frame_depth", "back_gap", "beam", "above", "lift") if k + "_mm" in f}
    whole = {"bays": n(f["bays"]), **({"per_bay": n(f["per_bay"])} if "per_bay" in f else {})}
    tunnels = [{"bay": n(t["bay"]), "height": n(t["height_mm"])} for t in f.get("tunnels", [])]
    levels, load = [n(z) for z in f["levels_mm"]], [n(f["pallet"][k]) for k in ("width_mm", "depth_mm", "height_mm")]
    bay, aisle, free = n(f["bay_mm"]), n(f.get("aisle_mm", 0)), n(f.get("clear_above_mm", 500))
    if None in [*more.values(), *whole.values(), *(v for t in tunnels for v in t.values()), *levels, *load, bay, aisle, free]:
        return None
    for what, v in (*whole.items(), *(("a tunnel's bay", t["bay"]) for t in tunnels)):
        if v != int(v) or not 1 <= v <= 500:
            return f"{what} is a whole number from 1 to 500, not {v:g}"
    if free < 457:  # 18 inches, the least below sprinklers: https://www.osha.gov/laws-regs/standardinterpretations/2008-09-29
        return f"clear_above_mm is {free:g}: 457 mm is the least that has to stay free above stored goods"
    _shapes("racking").layout(f["rows"], int(whole.pop("bays")), bay, aisle, levels, tuple(load), truck=f.get("truck", "reach"), floor=f.get("floor", True), **{k: int(v) for k, v in whole.items()},
                              tunnels=[{**t, "bay": int(t["bay"])} for t in tunnels], **more)
    return None


def _unbuildable_conveyor(f, parameters):
    """Why a conveyor can't work, or None."""
    other = ("roller_mm", "pitch_mm") if f["kind"] == "belt" else ("surface",)
    for k in other:
        if k in f:
            return f"{k} is for a {'roller' if f['kind'] == 'belt' else 'belt'} conveyor, this one is a {f['kind']} conveyor"
    unknown = []

    def n(v):
        got = _number(v, parameters)
        unknown.append(got is None)
        return 1.0 if got is None else got
    conveyors = _shapes("conveyors")
    want = conveyors.said(n, f)
    if not any(unknown):
        conveyors.layout(**want)
    return None


def _unbuildable_crane(f, parameters):
    """Why an overhead crane can't work, or None."""
    unknown = []

    def n(v):
        got = _number(v, parameters)
        unknown.append(got is None)
        return 1.0 if got is None else got
    cranes, framing = _shapes("cranes"), _shapes("framing")
    try:
        want = cranes.said(n, f, framing.section)
    except ValueError:
        if not any(unknown):
            raise
        return None
    if not any(unknown):
        cranes.layout(**want)
    return None


def _unbuildable_run(f, parameters):
    """Why a duct or a cable tray can't be made along its points, or None."""
    if f["op"] == "duct" and (("diameter_mm" in f) == ("width_mm" in f or "height_mm" in f) or ("width_mm" in f) != ("height_mm" in f)):
        return "a duct needs width_mm and height_mm, or diameter_mm alone when it is round"
    unknown = []

    def n(k, usual=None):
        got = _number(f[k], parameters) if k in f else usual
        unknown.append(k in f and got is None)
        return got
    tray = f["op"] == "cable_tray"
    points = [[_number(c, parameters) for c in p] for p in f["path_mm"]]
    wide, high = n("diameter_mm") or n("width_mm"), n("diameter_mm") or n("height_mm", 100.0)
    sheet, radius, apart, rungs = n("sheet_mm", 1.0), n("radius_mm", 300.0 if tray else 150.0), n("support_mm", 1500.0 if tray else 2500.0), n("rungs_mm", 300.0)
    top = n("hang_from_mm")
    if any(unknown) or any(c is None for p in points for c in p):
        return None
    for what, v, lo, hi in (("width" if "diameter_mm" not in f else "diameter", wide, 50, 4000), ("height", high, 30, 4000), ("sheet_mm", sheet, 0.3, min(wide, high) / 4),
                            ("radius_mm", radius, 0 if not tray else 100, 5000), ("support_mm", apart, 500, 6000), ("rungs_mm", rungs, 100, 600)):
        if not lo <= v <= hi:
            return f"{what} must be {lo:g} to {hi:g} mm, not {v:g}"
    _shapes("ducting").layout(points, wide, high, radius, apart, top, round_="diameter_mm" in f)
    return None


def _unbuildable_platform(f, parameters):
    """Why a platform step can't be built, or None."""
    n = lambda v: _number(v, parameters)  # noqa: E731
    made = {k: _section(f[k], parameters) for k in ("column", "beam", "joist")}
    more = {"base": n(f.get("base_mm", 0)), "deck": n(f.get("deck_mm", 30)), "bay": n(f.get("bay_mm", 4000)), "span": n(f.get("span_mm", 6000)), "joists": n(f.get("joists_mm", 1000)),
            "plate": n(f.get("base_plate_mm", 20)), "railing": n(f.get("railing_mm", 1100))}
    size = [n(f[k]) for k in ("length_mm", "width_mm", "top_mm")]
    ladders = [{**x, "at": n(x["at_mm"])} for x in f.get("ladders", [])]
    openings = [{**x, "at": n(x["at_mm"]), "width": n(x["width_mm"])} for x in f.get("openings", [])]
    if None in [*made.values(), *more.values(), *size, *(x["at"] for x in ladders + openings), *(x["width"] for x in openings)]:
        return None
    _shapes("platforms").layout(size[0], size[1], size[2] - more.pop("base"), **made, **more, ladders=ladders, openings=openings)
    return None


def _lay_racks(job, origins):
    """Put the pipes of every rack_lines step after it (racklines.lay): (features, origins, problems)."""
    parameters, features, named, problems, racks, taken = job["parameters"], [], [], [], {}, set()
    for i, (f, origin) in enumerate(zip(job["features"], origins)):
        features.append(f)
        named.append(origin)
        if f["op"] == "pipe_rack" and "as" in f:
            racks[f["as"]] = f
        if f["op"] != "rack_lines":
            continue
        rack = racks.get(str(f["rack"])[1:])
        try:
            if rack is None:
                raise ValueError("rack has to be the alias of a pipe_rack earlier in this job")
            if (f["rack"], f["level"]) in taken:
                raise ValueError(f"level {f['level']} already has lines: give all lines of a level in one step, so they are kept apart")
            taken.add((f["rack"], f["level"]))
            try:
                made = _rack(rack, parameters)
            except ValueError:
                continue  # said of the rack itself
            if not isinstance(made, dict):
                continue
            pipes = racklines.lay(f, rack, made, lambda v: _number(v, parameters), _shapes)
        except ValueError as exc:
            problems.append(f"{origin} (rack_lines): {exc}")
            continue
        features += pipes
        named += [f"{origin} → {p['name']}" for p in pipes]
    return features, named, problems


def _unbuildable_footing(f, parameters):
    pad, strip = {"at_mm", "size_mm"}, {"start_mm", "end_mm", "width_mm"}
    if not (pad <= f.keys() and not f.keys() & (strip | {"kind"})) and not (strip <= f.keys() and not f.keys() & (pad | {"direction_deg", "pedestal"})):
        return "is either a pad (at_mm and size_mm, with direction_deg and pedestal if needed) or a strip (start_mm, end_mm and width_mm, with kind if needed)"
    size = lambda s: [_number(v, parameters) for v in s]  # noqa: E731
    neck = f.get("pedestal")
    sizes = [_number(f["depth_mm"], parameters), *(size(f["size_mm"]) if "size_mm" in f else [_number(f["width_mm"], parameters)]), *([*size(neck["size_mm"]), _number(neck["height_mm"], parameters)] if neck else [])]
    if any(s is not None and s <= 0 for s in sizes) or ("start_mm" in f and f["start_mm"] == f["end_mm"]):
        return "its sizes have to be more than 0"
    if neck and None not in sizes and (sizes[3] > sizes[1] or sizes[4] > sizes[2]):
        return "its pedestal is wider than the pad"
    return None


def _unbuildable_pit(f, parameters):
    """Of a pit, a trench or a bund. A ValueError of pits.py is said by the caller."""
    if ("floor" in f) == ("container" in f):
        return "give either floor (the slab it belongs to) or container (a storey, with no slab there)"
    if "floor" in f and "top_mm" in f:
        return "top_mm goes with container; with a floor, that slab's top counts"
    pit, trench = {"at_mm", "size_mm"}, {"start_mm", "end_mm", "width_mm"}
    if f["op"] == "pit" and not (pit <= f.keys() and not f.keys() & trench) and not (trench <= f.keys() and not f.keys() & (pit | {"direction_deg"})):
        return "is either a pit (at_mm and size_mm, with direction_deg if needed) or a trench (start_mm, end_mm and width_mm)"
    n = lambda k, default=None: _number(f.get(k, default), parameters)  # noqa: E731
    many = lambda k: [_number(v, parameters) for v in f[k]]  # noqa: E731
    pits = _shapes("pits")
    if f["op"] == "bund":
        given = [many("size_mm"), n("height_mm"), n("wall_mm", 200)]
        if None in [*given[0], *given[1:]]:
            return None
        most, need = pits.bund(*given)["holds_m3"], n("holds_m3", 0)
        return f"it holds {most:.1f} m3 before anything stands in it, less than holds_m3 ({need:g})" if need is not None and most < need else None
    given = [many("size_mm")] if "size_mm" in f else [many("start_mm"), many("end_mm"), n("width_mm")]
    given += [n("depth_mm"), n("wall_mm", 200), n("base_mm", 200)]
    if None not in [v for g in given for v in (g if isinstance(g, list) else [g])]:
        (pits.pit if "size_mm" in f else pits.trench)(*given)
    return None


def _unbuildable_dock(f, parameters):
    """A ValueError of docks.py is said by the caller."""
    n = lambda k, default=None, of=f: _number(of.get(k, default), parameters)  # noqa: E731
    size = {"width": n("width_mm", 2000), "length": n("length_mm", 2500), "deep": n("pit_depth_mm", 600), "wall": n("wall_mm", 200), "base": n("base_mm", 200), "yard": n("yard_mm")}
    pads, roof = f.get("bumpers"), f.get("canopy")
    bumper = {"size": [_number(v, parameters) for v in pads["size_mm"]], "out": n("out_mm", of=pads)} if isinstance(pads, dict) else None
    canopy = {"out": n("out_mm", of=roof), "clear": n("clear_mm", of=roof), "thick": n("thickness_mm", 150, roof), "wide": n("width_mm", 1000, roof), "from": 0} if roof else None
    if None not in [*size.values(), *(bumper["size"] if bumper else []), *(bumper or {}).values(), *(canopy or {}).values()]:
        _shapes("docks").dock(**size, bumper=bumper, canopy=canopy)
    return None


def _gate_fields(fill, height, parameters):
    """What is wrong with the fill of a door that doesn't swing."""
    kind, out = fill.get("kind"), []
    sizes = {k: _number(fill[k], parameters) for k in ("lift_mm", "headroom_mm", "side_room_mm", "room_depth_mm") if k in fill}
    if not kind:
        return [f"fill.{k} needs fill.kind" for k in [*sizes, *(["slides_to"] if "slides_to" in fill else [])]]
    if fill.get("ifc_class") != "IfcDoor":
        out.append(f"fill.kind is for doors; this fill is {fill.get('ifc_class')}")
    if "operation_type" in fill:
        out.append("give either fill.kind or fill.operation_type (a swing)")
    if "lift_mm" in fill and kind != "sectional":
        out.append("fill.lift_mm is for sectional doors")
    if ("slides_to" in fill) != (kind == "sliding"):
        out.append("a sliding door needs fill.slides_to: start, end or both" if kind == "sliding" else "fill.slides_to is for sliding doors")
    out += [f"fill.{k} has to be {'0 or more' if k == 'lift_mm' else 'more than 0'}" for k, v in sizes.items() if v is not None and (v < 0 or v == 0 and k != "lift_mm")]
    lift, above = sizes.get("lift_mm") or 0, sizes.get("headroom_mm")
    if kind == "sectional" and above and height and above <= min(lift, height):
        out.append(f"fill.headroom_mm {above:g} leaves no room above the lift of {min(lift, height):g} mm; it counts from the top of the opening")
    return out


def _unbuildable_joints(f, parameters):
    """Of floor_joints, as far as it can be said without the slab. A ValueError of joints.py is said by the caller."""
    if ("largest_bay_mm" in f) == bool({"x_mm", "y_mm"} & f.keys()):
        return "give either largest_bay_mm or where the joints are (x_mm, y_mm)"
    cuts = [[_number(v, parameters) for v in f.get(k, [])] for k in ("x_mm", "y_mm")]
    largest, depth, width = (_number(f.get(k, d), parameters) for k, d in (("largest_bay_mm", 6000), ("depth_mm", 25), ("width_mm", 5)))
    if None not in [*cuts[0], *cuts[1], largest, depth, width]:
        lo, hi = ([side(c, default=0) + off for c in cuts] for side, off in ((min, -1e5), (max, 1e5)))
        _shapes("joints").layout([*lo, -1e6], [*hi, 0], *(cuts if "largest_bay_mm" not in f else (None, None)), largest if "largest_bay_mm" in f else None, depth, width)
    return None


def _unbuildable_foundations(f, parameters, hall, skin):
    if hall is None:
        return "hall has to be the alias of a steel_hall earlier in this job"
    if "cladding" in f and (skin is None or skin["hall"] != f["hall"]):
        return "cladding has to be the alias of a hall_cladding of that hall, earlier in this job"
    size = lambda s: {"size": [_number(v, parameters) for v in s["size_mm"]], **{k: _number(s[k + "_mm"], parameters) for k in ("depth", "height") if k + "_mm" in s}}  # noqa: E731
    more = {k: size(f[k]) for k in ("pad", "post_pad", "pedestal") if k in f}
    if "ground_beam" in f:
        more["beam"] = {k: _number(f["ground_beam"].get(k + "_mm", 0), parameters) for k in ("width", "depth", "top")}
    top = _number(f.get("top_mm", 0), parameters)
    if top is None or any(None in (v if isinstance(v, list) else [v]) for part in more.values() for v in part.values()):
        return None
    try:
        made = _hall(hall, parameters)
        over = _skin(skin, parameters, made) if skin and isinstance(made, dict) else None
    except ValueError:
        return None  # said of the hall or its skin
    if isinstance(made, dict) and (over or not skin):
        _shapes("footings").layout(made, top=top, skin=over, **more)
    return None


def _skin(f, parameters, made):
    """cladding.layout() of a hall_cladding step on a hall, or None when a number isn't known until the run."""
    size = {k: _section(f[k], parameters) for k in ("purlin", "rail", "post")}
    size.update({k: _number(f[k + "_mm"], parameters) for k in ("roof", "wall", "purlin_spacing", "rail_spacing", "post_spacing", "base", "overhang") if k + "_mm" in f})
    openings = [{"name": o["name"], "wall": o["wall"], "sill": _number(o.get("sill_mm", 0), parameters), **{k: _number(o[k + "_mm"], parameters) for k in ("offset", "width", "height")}}
                for o in f.get("openings", [])]
    if None in size.values() or any(None in o.values() for o in openings):
        return None
    return _shapes("cladding").layout(made, **size, openings=openings)


def _unbuildable_cladding(f, parameters, hall):
    names = [o["name"] for o in f.get("openings", [])]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        return f"openings: {twice[0]} twice; give each its own name"
    if hall is None:
        return "hall has to be the alias of a steel_hall earlier in this job"
    try:
        made = _hall(hall, parameters)
    except ValueError:
        return None  # said of the hall itself
    if isinstance(made, dict):
        _skin(f, parameters, made)
    return None


def _unbuildable_pipe(f, parameters, pipes):
    piping = _shapes("piping")
    n = lambda v: _number(v, parameters)  # noqa: E731
    wall = n(f["wall_mm"]) if "wall_mm" in f else None
    size = piping.pipe_size(f["size"], wall)
    for which in ("from", "to"):
        main = pipes.get(str(f[which].get("on"))[1:])
        if main:
            try:
                piping.tee_reach(piping.pipe_size(main["size"]), size)
            except ValueError as exc:
                return f"{which}: {exc}"
    twice = sorted({v["name"] for v in f.get("valves", []) if [w["name"] for w in f["valves"]].count(v["name"]) > 1})
    if twice:
        return f"valves: {twice[0]} twice; give each valve its own name"
    blind = [v["name"] for v in f.get("valves", []) if v["kind"] == "control" and "kv" not in v]
    if "flow" in f and blind:
        return f"{blind[0]}: what a control valve loses depends on its make, so give its kv, or leave out the pipe's flow"
    margin = n(f["hole_margin_mm"]) if "hole_margin_mm" in f else None
    if margin is not None and not 0 <= margin <= 300:
        return f"hole_margin_mm must be 0 to 300, not {margin:g}: the free space all round the pipe in the holes cut for it"
    apart = n(f["supports"]["spacing_mm"]) if "spacing_mm" in f.get("supports", {}) else None
    if apart is not None and not 300 <= apart <= 12000:
        return f"supports: spacing_mm must be 300 to 12000, not {apart:g}: the most pipe between two supports"
    for v in f.get("valves", []):
        has = v.get("flange") or f.get("flange")
        if has and "length_mm" not in v and size["dn"] not in piping.VALVES[has][v["kind"]]:
            return f"{v['name']}: a {size['name']} {v['kind']} valve has no {has} length in this tool's table: give its length_mm"
    gauges = _shapes("gauges")
    for i, g in enumerate(f.get("gauges", [])):
        if g["name"] in {o["name"] for o in [*f["gauges"][:i], *f.get("valves", [])]}:
            return f"gauges: {g['name']} twice; give each its own name"
        try:  # on a pipe that runs square to it: where it really goes is checked below, or in the run
            up = piping.FACINGS[g["facing"]]
            gauges.layout(g["kind"], size["od"], piping.FACINGS["+x" if abs(up[0]) < 0.5 else "+y"], up, *(n(g[k]) if k in g else None for k in ("case_mm", "reach_mm")), piping.FACINGS.get(g.get("front")))
        except ValueError as exc:
            return f"{g['name']}: {exc}"
    if "on" in f["from"] or "on" in f["to"]:
        return None  # the nozzle is only known in the run
    ends = [f["from"], f["to"]]
    moves = [{k.removesuffix("_mm"): [n(c) for c in v] if k == "at_mm" else v if k == "diagonal" else n(v)
              for k, v in m.items()} for m in f.get("via", [])]
    at = [[n(c) for c in e["at_mm"]] for e in ends]
    out = [n(e["out_mm"]) if "out_mm" in e else None for e in ends]
    known = [*at[0], *at[1], *(c for m in moves for v in m.values() for c in (v if isinstance(v, list) else [v])),
             *(o for o, e in zip(out, ends) if "out_mm" in e)]
    if None not in known:
        hold = tuple(piping.FLANGES[e["flange"]][size["dn"]][5] if "flange" in e else 0.0 for e in ends)
        line = piping.route(at[0], -piping.FACINGS[ends[0]["facing"]], at[1], -piping.FACINGS[ends[1]["facing"]], moves, size["radius"], hold, tuple(out))
        flanges = [e.get("flange") for e in ends]
        run = piping.pieces(line, size, *flanges)
        for v in f.get("valves", []):
            asked = {k: n(v[f"{k}_mm"]) for k in ("length", "height", "actuator") if f"{k}_mm" in v}
            near = [n(c) for c in v["near_mm"]]
            if None in near or None in asked.values():
                return
            i, new = piping.valve(run, {"name": v["name"], "kind": v["kind"], "near": near, "stem": piping.FACINGS.get(v.get("stem")), **asked}, size,
                                  v.get("flange") or f.get("flange") or flanges[0] or flanges[1] or "PN16")
            run[i:i + 1] = new
        asked = [{"name": g["name"], "kind": g["kind"], "near": [n(c) for c in g["near_mm"]], "facing": piping.FACINGS[g["facing"]]} for g in f.get("gauges", [])]
        if not any(None in g["near"] for g in asked):
            gauges.on_run(asked, run, size["od"])


def _pipe_fields(f, pipes, places):
    """What is wrong with the mix of fields at a pipe's ends. places: aliases of storeys and the like, which have no nozzles."""
    out = []
    for which in ("from", "to"):
        e = f[which]
        if "on" not in e:
            if "at_mm" not in e or "facing" not in e:
                out.append(f"{which}: an open end needs at_mm and facing (or give `on`, the equipment or pipe it joins)")
            if "near_mm" in e:
                out.append(f"{which}: near_mm picks a nozzle of `on`; an open end has at_mm")
            if "reducer" in e:
                out.append(f"{which}: a reducer goes on a nozzle of another size than the pipe; an open end has none")
            continue
        name = str(e["on"])[1:]
        if "at_mm" in e:
            out.append(f"{which}: at_mm is for an open end; with `on` the nozzle or near_mm says where")
        elif isinstance(e["on"], str) and name in places:
            out.append(f"{which}: `on` must be a piece of equipment or an earlier pipe, not {e['on']}")
        elif name in pipes:
            missing = [k for k in ("near_mm", "facing") if k not in e]
            if missing:
                out.append(f"{which}: a branch from another pipe needs {' and '.join(missing)}: where along it, and which way it leaves")
            if "flange" in e:
                out.append(f"{which}: a branch is welded into a tee; leave out flange")
            if "reducer" in e:
                out.append(f"{which}: a tee already has a branch of this pipe's size; leave out reducer")
    return out


def _railing_fields(f, stairs):
    """A railing goes on a stair or along a path: what is wrong with this one's mix of fields."""
    if ("on" in f) == ("path_mm" in f):
        return ["give either `on` and `side` (beside a stair or a ramp) or `container` and `path_mm` (along a floor's edge)"]
    if "on" in f:
        if str(f["on"])[1:] not in stairs:
            return [f"`on` must be the alias of a stair or ramp feature earlier in this job, not {f['on']!r}; along anything else use path_mm"]
        extra = [k for k in ("container", "closed", "base_mm") if k in f]
        out = [] if "side" in f else ["say which side of the stair or ramp, looking up it: side left or right (one railing each)"]
        return out + ([f"{', '.join(extra)} is for a railing along a path; one on a stair or a ramp follows it"] if extra else [])
    out = [] if "container" in f else ["a railing along a path needs its container, the storey it stands on"]
    return out + (["side is for a railing on a stair or a ramp; this one follows path_mm"] if "side" in f else [])


def _schema_problems(job) -> list[str]:
    problems = []
    for err in sorted(_validator().iter_errors(job), key=lambda e: list(e.absolute_path)):
        for e in _explain(err):
            where = "/".join(str(p) for p in e.absolute_path) or "(root)"
            problems.append(f"schema: {where}: {e.message[:300]}")
    return problems


FEATURE_REF = re.compile(r"\bfeatures(?:/(\d+)|\[(\d+)\])")


def _lay_stations(job, origins):
    """Turn every pipe with stations into its pipes (stations.lay): (features, origins, problems)."""
    features, named, problems, specs = [], [], [], job.get("pipe_specs") or {}
    for f, origin in zip(job["features"], origins):
        pipes = [f]
        if f["op"] == "pipe" and "stations" in f:
            spec = specs.get(f.get("data", {}).get("spec"))
            try:
                pipes = stations.lay(pipespecs.filled(f, spec) if spec else f, lambda v: _number(v, job["parameters"]), _shapes("piping"))
            except ValueError as exc:
                problems.append(f"{origin} (pipe): {f['name']}: {exc}")
        features += pipes
        named += [origin, *(f"{origin} → {p['name']}" for p in pipes[1:])]
    return features, named, problems


def _relabel(problem: str, origins: list[str]) -> str:
    """Point a problem about an expanded feature at the place in the job as written that made it."""
    def swap(m):
        i = int(m.group(1) or m.group(2))
        return origins[i] if i < len(origins) else m.group(0)
    return FEATURE_REF.sub(swap, problem, count=1)


def prepare(job) -> tuple[dict | None, list[str]]:
    """Validate a job and expand its loops. Returns (expanded job, problems); the job is None when it can't be
    expanded. Only a job with no problems may run, and it runs as the expanded job."""
    if isinstance(job, dict) and job.get("document_type") == "part":
        return partjob.prepare(job)
    if isinstance(job, dict) and job.get("document_type") == "sheet_metal":
        return sheetjob.prepare(job)
    if isinstance(job, dict) and job.get("document_type") == "welded_frame":
        return framejob.prepare(job)
    if isinstance(job, dict) and job.get("document_type") == "assembly":
        return asmjob.prepare(job)
    if isinstance(job, dict) and job.get("document_type") == "flow_diagram":
        return flowjob.prepare(job)
    if isinstance(job, dict) and job.get("document_type") == "electrical_diagram":
        return elecjob.prepare(job)
    if isinstance(job, dict) and job.get("document_type") == "fluid_power_diagram":
        return fluidjob.prepare(job)
    if isinstance(job, dict) and job.get("document_type") == "drafting":
        return draftjob.prepare(job)
    problems = _schema_problems(job)
    if problems:
        return None, problems
    try:
        expanded, origins = loops.expand(job)
    except loops.ExpandError as exc:
        return None, exc.problems
    looped = loops.has_loops(job)
    if looped:
        problems = [_relabel(p, origins) for p in _schema_problems(expanded)]
        if problems:
            return expanded, problems
    if any(f["op"] == "rack_lines" for f in expanded["features"]):
        features, origins, problems = _lay_racks(expanded, origins)
        if len(features) > loops.MAX_FEATURES:
            problems.append(f"the job has {len(features):,} features with the lines on its racks; the limit is {loops.MAX_FEATURES:,}")
        if problems:
            return expanded, problems
        expanded, looped = {**expanded, "features": features}, True
    if any("stations" in f for f in expanded["features"]):
        features, origins, problems = _lay_stations(expanded, origins)
        if len(features) > loops.MAX_FEATURES:
            problems.append(f"the job has {len(features):,} features with its control stations; the limit is {loops.MAX_FEATURES:,}")
        if problems:
            return expanded, problems
        expanded, looped = {**expanded, "features": features}, True
    if expanded.get("pipe_specs"):
        features, problems = pipespecs.fill(expanded["features"], origins, expanded["pipe_specs"], lambda v: _number(v, expanded["parameters"]))
        if problems:
            return expanded, problems
        expanded = {**expanded, "features": features}
    if looped:
        return expanded, [_relabel(p, origins) for p in _rules(expanded)] + _strength(expanded)
    return expanded, _rules(expanded) + _strength(expanded)


def check(job) -> list[str]:
    """Return a list of problems; empty means the job may run."""
    return prepare(job)[1]


def report(job, show_expanded=False) -> dict:
    """check_job's answer: the problems, and for a job with loops how many features it expands to."""
    expanded, problems = prepare(job)
    problems = problems or dwg.problems(expanded)  # what this computer lacks
    out = {"problems": problems}
    if expanded is not None and job.get("document_type") == "flow_diagram":
        if not problems and (left := flowjob.balance(expanded)[1]):
            out["not_balanced"] = left
        return out
    if expanded is not None and (kind := {"electrical_diagram": elecjob, "fluid_power_diagram": fluidjob}.get(job.get("document_type"))):
        if not problems and (said := kind.warnings(expanded)):
            out["warnings"] = said
        return out
    if expanded is not None and job.get("document_type") not in ("part", "assembly", "drafting", "sheet_metal", "welded_frame") and loops.has_loops(job):
        out["features_after_expansion"] = len(expanded["features"])
        if show_expanded:
            out["expanded_features"] = expanded["features"]
    return out


STEEL = {"column", "beam", "pipe_rack", "platform", "steel_hall", "hall_cladding"}


def _strength(job) -> list[str]:
    """What is wrong with the job's strength cases; whether the names in them exist shows in the run."""
    cases, problems = job.get("strength", []), []
    names = [c["name"] for c in cases]
    problems += [f"strength: two cases are called '{n}'" for n in dict.fromkeys(names) if names.count(n) > 1]
    if cases and not job["dependencies"] and not any(f["op"] in STEEL for f in job["features"]):
        problems.append("strength: the job makes no columns or beams to work out")
    return problems


def _rules(job) -> list[str]:
    """The cross-field rules, on a job without loops."""
    problems = []

    deps = job["dependencies"]
    features = job["features"]
    first = features[0]["op"]
    if job["document_type"] == "ifc_new" and first != "new_project":
        problems.append("ifc_new jobs must start with a new_project feature")
    if job["document_type"] == "ifc_edit" and first != "open_model":
        problems.append("ifc_edit jobs must start with an open_model feature")
    if sum(f["op"] in ("new_project", "open_model") for f in features) != 1:
        problems.append("exactly one new_project or open_model feature is allowed")

    def need_dep(name, kind, where):
        if name not in deps:
            problems.append(f"{where}: dependency '{name}' is not declared")
        elif deps[name]["kind"] != kind:
            problems.append(f"{where}: dependency '{name}' must be kind '{kind}', not '{deps[name]['kind']}'")

    asked = job["outputs"].get("drawings")
    problems += [f"outputs.drawings.pid: {p}" for p in pidasked.problems(asked.get("pid") if isinstance(asked, dict) else None, features)]
    if (job.get("validation") or {}).get("pid") and not any(f["op"] == "pipe" for f in features):
        problems.append("validation.pid is compared with the lines of the job's pipe features, and it has no pipe")
    weights = job["outputs"].get("weights")
    for name, said in (weights.get("items", {}) if isinstance(weights, dict) else {}).items():
        if isinstance(said, dict) and "full_kg" in said and not said.get("empty_kg", said["full_kg"] + 1) <= said["full_kg"]:
            problems.append(f"outputs.weights.items.{name}: " + ("the full weight is less than the empty one" if "empty_kg" in said else "full_kg needs empty_kg with it"))
    if job["outputs"].get("pcf"):
        lines, files = [f["name"] for f in features if f["op"] == "pipe"], {}
        if not lines:
            problems.append("outputs.pcf writes a file for each pipe of the job, and it has none")
        name_of = _shapes("pcf").file_name
        for line in lines:
            other = files.setdefault(name_of(line).lower(), line)
            if other != line:
                problems.append(f"outputs.pcf: the lines {other} and {line} would both be {name_of(other)}: give them names that differ in letters or digits")
    lists = job["outputs"].get("lists", {})
    said = _shapes("linelist").problem([{"name": f["name"], "size": f["size"], "data": f.get("data", {})} for f in features if f["op"] == "pipe"],
                                       **{k: lists[v] for k, v in (("fmt", "line_tag"), ("first", "first_number")) if v in lists})
    if said:
        problems.append(f"line numbers: {said}")

    defined, stairs, steel, skins, pipes, places = set(PREDEFINED), {}, {}, {}, {}, set(PREDEFINED)
    for i, f in enumerate(features):
        where = f"features[{i}] ({f['op']})"
        for name in sorted(_aliases_used(f) - defined):
            problems.append(f"{where}: ${name} is used before it is defined")
        for name in sorted(_params_used(f) - set(job["parameters"])):
            problems.append(f"{where}: parameter '{name}' is not declared")
        if "rotation_z_deg" in f and "rotation_deg" in f:
            problems.append(f"{where}: give rotation_z_deg or rotation_deg, not both")
        for name in sorted(_params_used(_measures(f)) & set(job["parameters"])):
            value = job["parameters"][name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                problems.append(f"{where}: parameter '{name}' is used as a position or angle but is {value!r}, not a number")
        if f["op"] == "open_model":
            need_dep(f["dependency"], "ifc", where)
        if f["op"] in ("insert_step", "insert_assembly"):
            need_dep(f["dependency"], "step", where)
        if f["op"] == "api":
            attrs = f.get("args", {}).get("attributes")
            if isinstance(attrs, dict) and any(isinstance(x, dict) and "mm" in x for x in _walk(attrs)):
                problems.append(f"{where}: `attributes` are raw IFC values in the model's own length unit, not SI "
                                "metres: write lengths there as {\"model_mm\": 200}, not {\"mm\": 200}")
            for p in skill_index.check_job_call(f["call"], f.get("args", {})):
                problems.append(f"{where}: {p} (IfcOpenShell {skill_index.manifest()['ifcopenshell']}; "
                                f"read get_skill: {', '.join(skill_index.for_call(f['call']))})")
        if f["op"] == "add_storey":
            others = {o["op"] for o in features}
            if job["document_type"] != "ifc_edit":
                problems.append(f"{where}: add_storey goes on a finished building: put it in a job that opens that model (document_type ifc_edit)")
            elif {o["op"] for o in features[:i]} - {"open_model", "remove", "pset", "add_storey", "move_wall"}:
                problems.append(f"{where}: add_storey comes right after open_model: the check compares with the model as it was opened")
            if "move_wall" in others:
                problems.append(f"{where}: add_storey and move_wall each need a job of its own; do one on the result of the other")
            if any(o["op"] == "add_storey" for o in features[:i]):
                problems.append(f"{where}: one storey per job; add the next one in a job on the result")
        if f["op"] == "remove_wall":
            others = {o["op"] for o in features}
            if job["document_type"] != "ifc_edit":
                problems.append(f"{where}: remove_wall changes a finished building: put it in a job that opens that model (document_type ifc_edit)")
            elif {o["op"] for o in features[:i]} - {"open_model", "remove", "pset", "remove_wall", "move_wall", "add_storey"}:
                problems.append(f"{where}: remove_wall comes right after open_model: the check compares with the model as it was opened")
            if others & {"move_wall", "add_storey"}:
                problems.append(f"{where}: remove_wall and {', '.join(sorted(others & {'move_wall', 'add_storey'}))} each need a job of its own; do one on the result of the other")
            if any(o["op"] == "remove_wall" for o in features[:i]):
                problems.append(f"{where}: one remove_wall per job: name all the walls under `walls`")
        if f["op"] == "change_opening":
            others = {o["op"] for o in features} & {"move_wall", "add_storey", "remove_wall", "split_room"}
            if job["document_type"] != "ifc_edit":
                problems.append(f"{where}: change_opening changes a finished building: put it in a job that opens that model (document_type ifc_edit)")
            elif {o["op"] for o in features[:i]} - {"open_model", "remove", "pset", "change_opening", *others}:
                problems.append(f"{where}: change_opening comes right after open_model: the check compares with the model as it was opened")
            if others:
                problems.append(f"{where}: change_opening and {', '.join(sorted(others))} each need a job of its own; do one on the result of the other")
            if any(o["op"] == "change_opening" and o["element"] == f["element"] for o in features[:i]):
                problems.append(f"{where}: this door or window is changed above already: give its move and its size in one step")
            if not {"by_mm", "sill_mm", "width_mm", "height_mm"} & f.keys():
                problems.append(f"{where}: say what changes: by_mm, sill_mm, width_mm or height_mm")
            if "keep" in f and "width_mm" not in f:
                problems.append(f"{where}: keep says which side stays when the width changes, so it needs width_mm")
        if f["op"] == "split_room":
            others = {o["op"] for o in features}
            if job["document_type"] != "ifc_edit":
                problems.append(f"{where}: split_room changes a finished building: put it in a job that opens that model (document_type ifc_edit)")
            elif {o["op"] for o in features[:i]} - {"open_model", "remove", "pset", "split_room", "remove_wall", "move_wall", "add_storey"}:
                problems.append(f"{where}: split_room comes right after open_model: the check compares with the model as it was opened")
            if others & {"move_wall", "add_storey", "remove_wall"}:
                problems.append(f"{where}: split_room and {', '.join(sorted(others & {'move_wall', 'add_storey', 'remove_wall'}))} each need a job of its own; do one on the result of the other")
            if any(o["op"] == "split_room" for o in features[:i]):
                problems.append(f"{where}: one split_room per job; split the next room in a job on the result")
            if "like" in f and "thickness_mm" in f:
                problems.append(f"{where}: give like or thickness_mm, not both: a wall to copy, or how thick a plain one is")
        if f["op"] == "move_wall":
            before = sorted({o["op"] for o in features[:i]} - {"open_model", "remove", "pset", "move_wall"})
            if job["document_type"] != "ifc_edit":
                problems.append(f"{where}: move_wall changes a finished building: put it in a job of its own that opens that model (document_type ifc_edit)")
            elif before:
                problems.append(f"{where}: move_wall comes right after open_model, before {', '.join(before)}: the check compares with the model as it was opened")
            if ("by_mm" in f) == ("size" in f):
                problems.append(f"{where}: give by_mm or size: how far the wall moves, or how wide the room should be")
            if [_number(c, job["parameters"]) for c in f.get("by_mm", [])] == [0, 0]:
                problems.append(f"{where}: by_mm is zero, so nothing would move")
            if "part" in f:
                if len(f["walls"]) > 1:
                    problems.append(f"{where}: part is for one wall; name only that one in walls")
                if any(o["op"] == "move_wall" for o in features[i + 1:]):
                    problems.append(f"{where}: moving part of a wall has to be the job's last move_wall; do the others before it, or in a job on the result")
                ends = [_number(f["part"].get(k), job["parameters"]) for k in ("from_mm", "to_mm")]
                if ends[0] is not None and ends[0] == ends[1]:
                    problems.append(f"{where}: part: from_mm and to_mm are the same place")
            if "roof" in f:
                pitch = _number(f["roof"]["pitch_deg"], job["parameters"]) if "pitch_deg" in f["roof"] else None
                if "shape" in f["roof"] and len(f["roof"]) > 1:
                    problems.append(f"{where}: a gable over a bay takes its pitch, thickness and overhang from the roof it runs into: give roof.shape only")
                if "part" not in f:
                    problems.append(f"{where}: roof is for a bay (part); the building's own roof follows a whole wall by itself")
                if pitch is not None and not 0 <= pitch <= 60:
                    problems.append(f"{where}: roof.pitch_deg is 0 to 60 (0 is flat), not {pitch:g}")
        if f["op"] == "opening" and isinstance(f.get("fill"), dict):
            fill = f["fill"]
            if "operation_type" in fill and fill.get("ifc_class") != "IfcDoor":
                problems.append(f"{where}: fill.operation_type is for doors; this fill is {fill.get('ifc_class')}")
            if "opens_to" in fill and not {"operation_type", "kind"} & fill.keys():
                problems.append(f"{where}: fill.opens_to needs fill.operation_type (the door's swing) or fill.kind")
            problems += [f"{where}: {p}" for p in _gate_fields(fill, _number(f["height_mm"], job["parameters"]), job["parameters"])]
            if "thickness_mm" in fill and "operation_type" in fill:
                problems.append(f"{where}: a swing door's lining is as deep as its wall; leave out fill.thickness_mm")
        for o in f.get("openings", []) if f["op"] == "hall_cladding" else ():
            problems += [f"{where}: {o['name']}: {p}" for p in _gate_fields(o.get("fill", {}), _number(o["height_mm"], job["parameters"]), job["parameters"])]
        if f["op"] in ("dormer", "roof_window"):
            problems += [f"{where}: {p}" for p in _dormer_fields(f, job["parameters"])]
        if f["op"] == "roof":
            for field, shape in (("ridge", "gable"), ("low_side", "shed")):
                if field in f and f["shape"] != shape:
                    problems.append(f"{where}: {field} is for {shape} roofs; this one is {f['shape']}")
            if "gable_wall_mm" in f and f["shape"] == "hip":
                problems.append(f"{where}: a hip roof has no gables; leave out gable_wall_mm")
        for k, p in enumerate(f.get("landings", []) if f["op"] == "stair" else [], 1):
            if "length_mm" in p and p["turn"] in ("left", "right"):
                problems.append(f"{where}: landing {k} turns a quarter, so it is square (the stair's width); leave out length_mm")
            if "gap_mm" in p and not p["turn"].startswith("half"):
                problems.append(f"{where}: landing {k}: gap_mm is the space between the flights of a half turn; leave it out")
        if f["op"] == "railing" and "leave_top_landing_open" in f and stairs.get(str(f.get("on"))[1:], {}).get("op") != "ramp":
            problems.append(f"{where}: leave_top_landing_open is for a railing on a ramp")
        if f["op"] == "ramp":
            if ("start_mm" in f) == ("end_mm" in f):
                problems.append(f"{where}: give either start_mm or end_mm: the ramp's foot, or the middle of its last edge at the top")
            if "end_mm" in f and "align" in f:
                problems.append(f"{where}: align goes with start_mm; end_mm is the middle of the ramp's last edge")
            for k, p in enumerate(f.get("landings", []), 1):
                if "gap_mm" in p and not p["turn"].startswith("half"):
                    problems.append(f"{where}: landing {k}: gap_mm is the space between the runs of a half turn; leave it out")
        if f["op"] == "railing":
            problems += [f"{where}: {p}" for p in _railing_fields(f, stairs)]
        if f["op"] == "pipe":
            problems += [f"{where}: {p}" for p in _pipe_fields(f, pipes, places)]
        if f["op"] in ("place", "remove") and str(f["element"])[1:] in pipes:
            problems.append(f"{where}: {f['element']} is a pipe of this job: it follows its ends, so change those (or leave the pipe out) instead")
        if f["op"] == "steel_hall" and "as" in f:
            steel[f["as"]] = f
        if f["op"] == "hall_cladding" and "as" in f:
            skins[f["as"]] = f
        if f["op"] in ("stair", "ramp") and "as" in f:
            stairs[f["as"]] = f
        if f["op"] in ("wall", "column", "beam", "steel_hall", "pipe_rack", "platform", "pallet_racking", "conveyor", "overhead_crane", "duct", "cable_tray", "vessel", "equipment", "hall_cladding", "hall_foundations", "footing", "pit", "bund", "loading_dock", "floor_joints", "stair", "ramp", "railing", "roof", "pipe") and not any(p.startswith(where) for p in problems):
            why = _unbuildable(f, job["parameters"], stairs.get(str(f.get("on"))[1:]), pipes, steel.get(str(f.get("hall"))[1:]), skins.get(str(f.get("cladding"))[1:]))
            if why:
                problems.append(f"{where}: {why}")
        if f["op"] == "pipe" and "as" in f:
            pipes[f["as"]] = f
        if f["op"] == "new_project":
            defined |= {s["as"] for s in f.get("storeys", []) if "as" in s}
            places |= {s["as"] for s in f.get("storeys", []) if "as" in s}
        if "as" in f:
            if f["as"] in defined:
                problems.append(f"{where}: alias '{f['as']}' is already defined")
            defined.add(f["as"])

    problems += _overlapping_openings(features, job["parameters"])

    v = job["validation"]
    for name in sorted(_aliases_used(v) - defined):
        problems.append(f"validation: ${name} is not defined by any feature")
    for i, m in enumerate(v.get("step_match", [])):
        need_dep(m["dependency"], "step", f"validation.step_match[{i}]")
    if "ids" in v:
        need_dep(v["ids"], "ids", "validation.ids")
    if "flow_diagram" in v:
        need_dep(v["flow_diagram"], "flow", "validation.flow_diagram")
        if not any(f["op"] == "pipe" for f in features):
            problems.append("validation.flow_diagram is compared with the lines of the job's pipe features, and it has no pipe")
    problems += [f"dependency '{n}': a flow diagram comes from a job of this project: give job, not path" for n, d in deps.items() if d["kind"] == "flow" and "job" not in d]
    removes = sum(f["op"] == "remove" for f in features)
    if removes != v.get("allow_removed", 0):
        problems.append(f"validation.allow_removed is {v.get('allow_removed', 0)} but the job has {removes} remove feature(s)")
    if job["document_type"] == "ifc_new" and removes:
        problems.append("ifc_new jobs cannot remove elements")
    return problems
