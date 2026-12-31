"""Electrical diagram jobs (document_type "electrical_diagram"): the JSON schema, and the rules a schema can't say: ratings that can't carry the motor's current,
cables with too few cores, motors that wait for each other."""
import importlib.util
import json
import math
from functools import lru_cache

from jsonschema import Draft202012Validator

from . import partjob
from .state import ROOT

STARTER = ("power_kw", "current_a", "contactor_a", "overload_a")


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "electrical.schema.json").read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _net():
    spec = importlib.util.spec_from_file_location("unified_3d_modeling_engine_elecnet", ROOT / "sidecar" / "elecnet.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cores(c):
    return c["cores"] * c.get("runs", 1)


def _feeder(f, job):
    """What is wrong with one feeder by itself."""
    t, out, starter = f["tag"], [], f["kind"] != "outgoing"
    if not starter:
        wrong = [k for k in (*STARTER, "changeover_s", "control_cable", "start", "buttons", "interlocks", "lamps") if k in f]
        if wrong:
            out.append(f"{t} has no motor: leave out {', '.join(wrong)}")
        need = 3 if "phase" in f else 5 if f.get("neutral") else 4
        if "phase" in f and "neutral" in f:
            out.append(f"{t}: a single-phase circuit has its neutral anyway: leave out neutral")
        if ("phase" in f or f.get("neutral")) and not job["supply"].get("neutral"):
            out.append(f"{t} needs the neutral: say supply.neutral true if the supply has one")
    else:
        out += [f"{t}: only an outgoing feeder has {k}" for k in ("phase", "neutral") if k in f]
        out += [f"{t}: say its {k}" for k in STARTER if k not in f]
        if "changeover_s" in f and f["kind"] != "star_delta":
            out.append(f"{t}: only a star-delta starter has changeover_s")
        if isinstance(f.get("start"), dict) and "buttons" in f:
            out.append(f"{t} is started by a contact: leave out buttons")
        if isinstance(f.get("start"), dict) and f["kind"] == "reversing":
            out.append(f"{t}: a reversing starter needs its buttons, forward and reverse")
        need = 7 if f["kind"] == "star_delta" else 4
        if not any(k not in f for k in STARTER):
            amps, least = f["current_a"], f["power_kw"] * 1000 / (math.sqrt(3) * job["supply"]["voltage_v"])
            through = amps / math.sqrt(3) if f["kind"] == "star_delta" else amps  # behind the main contactor, in one winding
            low, high = f["overload_a"]
            if amps < least:
                out.append(f"{t}: {amps:g} A can't be right: a {f['power_kw']:g} kW motor's current at {job['supply']['voltage_v']:g} V can't be less than {least:.1f} A")
            elif amps > 4 * least:
                out.append(f"{t}: {amps:g} A is far more than {f['power_kw']:g} kW takes at {job['supply']['voltage_v']:g} V (about {least / 0.72:.0f} A)")
            if f["breaker_a"] < amps:
                out.append(f"{t}: its breaker ({f['breaker_a']:g} A) is smaller than its current ({amps:g} A)")
            if f["contactor_a"] < through - 1e-9:
                out.append(f"{t}: its contactor ({f['contactor_a']:g} A) is smaller than the {through:.3g} A through it")
            if low >= high:
                out.append(f"{t}: give overload_a from low to high")
            elif not low <= through <= high:
                out.append(f"{t}: the overload relay can't be set to {through:.3g} A" + (", the current in one winding" if f["kind"] == "star_delta" else ""))
    if _cores(f["cable"]) < need:
        out.append(f"{t}: its cable has {_cores(f['cable'])} cores and needs {need}")
    return out


def _waits(job):
    """What is wrong with who waits for whom."""
    out, kinds = [], {f["tag"]: f["kind"] for f in job["feeders"]}
    for f in job["feeders"]:
        for w in f.get("interlocks", ()):
            other = w.get("feeder")
            if other is None:
                continue
            if other not in kinds:
                out.append(f"{f['tag']}: there is no feeder {other}")
            elif other == f["tag"]:
                out.append(f"{f['tag']} can't wait for itself")
            elif kinds[other] == "outgoing":
                out.append(f"{f['tag']}: {other} has no starter to wait for")
    after = {f["tag"]: [w["feeder"] for w in f.get("interlocks", ()) if w.get("when") == "running"] for f in job["feeders"]}
    left = dict(after)
    while free := [t for t, v in left.items() if not any(q in left for q in v)]:
        for t in free:
            del left[t]
    round_ = [t for t in left if any(t in left[q] for q in left)]
    if round_ and not out:
        out.append(f"{', '.join(round_)} wait for each other to run, so none of them can ever start")
    if out:
        return out
    for t in after:
        needs, todo = set(), [t]
        while todo:
            q = todo.pop()
            if q not in needs:
                needs.add(q)
                todo += after[q]
        clash = [(f["tag"], w["feeder"]) for f in job["feeders"] if f["tag"] in needs for w in f.get("interlocks", ()) if w.get("when") == "stopped" and w["feeder"] in needs]
        if clash:
            out.append(f"{t} can never run: it needs {clash[0][1]} running, and {clash[0][0]} needs {clash[0][1]} stopped")
    return out


def warnings(job):
    amps = sum(f.get("current_a", 0) for f in job["feeders"])
    most = job["supply"]["main_switch_a"]
    return [f"the motors take {amps:.1f} A when all of them run, and the main switch is {most:g} A: fine only if they never do"] if amps > most else []


def prepare(job):
    """(the job, problems). Only a job without problems may be drawn."""
    problems = [w for err in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in partjob._said(err)]
    if problems:
        return None, problems
    out = json.loads(json.dumps(job))
    s, c = out["supply"], out.get("control")
    starters = any(f["kind"] != "outgoing" for f in out["feeders"])
    if starters and c is None:
        problems.append("say control: what feeds the starters' control circuits")
    if c and not starters:
        problems.append("no feeder has a starter: leave out control")
    names = [f["tag"] for f in out["feeders"]] + [w["tag"] for f in out["feeders"] for w in [*f.get("interlocks", ()), f.get("start")] if isinstance(w, dict) and "tag" in w]
    problems += [f"{t} is there twice" for t in dict.fromkeys(t for t in names if names.count(t) > 1)]
    need = 5 if s.get("neutral") else 4
    if _cores(s["cable"]) < need:
        problems.append(f"the supply's cable has {_cores(s['cable'])} cores and needs {need}")
    if c and c["source"] == "phase":
        if not s.get("neutral"):
            problems.append("control.source phase needs the neutral: say supply.neutral true, or take a transformer")
        if abs(c["voltage_v"] - s["voltage_v"] / math.sqrt(3)) > 0.05 * c["voltage_v"]:
            problems.append(f"control.source phase gives {s['voltage_v'] / math.sqrt(3):.0f} V, not {c['voltage_v']:g} V")
        problems += [f"control.source phase has no {k}: leave it out" for k in ("fuse_a", "size") if k in c]
    elif c and "fuse_a" not in c:
        problems.append("say control.fuse_a: the control circuit needs its own fuse behind the " + c["source"].replace("_", " "))
    for f in out["feeders"]:
        problems += _feeder(f, out)
    problems += _waits(out)
    if problems:
        return out, problems
    try:
        net = _net().build(out)
    except ValueError as exc:
        return out, [str(exc)]
    has = {f"-W{n}.2": f for n, f in enumerate(out["feeders"], 1)}
    for w in net["cables"]:
        f = has.pop(w["cable"], None)
        if f and "control_cable" not in f:
            problems.append(f"{f['tag']}: say its control_cable: {w['used']} cores go to what stands outside the panel")
        elif f and w["cores"] < w["used"]:
            problems.append(f"{f['tag']}: its control cable has {w['cores']} cores and needs {w['used']}")
    problems += [f"{f['tag']}: nothing of its control circuit is outside the panel: leave out control_cable" for f in has.values() if "control_cable" in f]
    return out, problems
