"""Hydraulic and pneumatic diagram jobs (document_type "fluid_power_diagram"): the JSON schema, and the rules a schema can't say: valves that don't fit the
medium, a load the pressure can't move, a centre position that takes the pressure from the other axes."""
import importlib.util
import json
from functools import lru_cache

from jsonschema import Draft202012Validator

from . import partjob
from .state import ROOT

NEEDS = {"hydraulic": ("tank_l", "pump_lpm", "motor_kw", "relief_bar"), "pneumatic": ("from", "pressure_bar", "set_bar")}
MAY = {"hydraulic": ("cooler", "accumulator_l"), "pneumatic": ("lubricator",)}


@lru_cache(maxsize=1)
def _validator():
    return Draft202012Validator(json.loads((ROOT / "schemas" / "fluid.schema.json").read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _net():
    spec = importlib.util.spec_from_file_location("unified_3d_modeling_engine_fluidnet", ROOT / "sidecar" / "fluidnet.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _supply(job):
    s, medium = job["supply"], job["medium"]
    other = "pneumatic" if medium == "hydraulic" else "hydraulic"
    out = [f"supply: say its {k}" for k in NEEDS[medium] if k not in s]
    out += [f"supply: a {medium} circuit has no {k}" for k in (*NEEDS[other], *MAY[other]) if k in s]
    if out:
        return out
    if medium == "pneumatic" and s["set_bar"] > s["pressure_bar"]:
        out.append(f"supply: the regulator can't give {s['set_bar']:g} bar from {s['pressure_bar']:g} bar")
    if medium == "hydraulic" and (need := s["relief_bar"] * s["pump_lpm"] / 600) > s["motor_kw"] + 1e-9:
        out.append(f"supply: {s['pump_lpm']:g} l/min at {s['relief_bar']:g} bar takes {need:.2f} kW before losses, more than the motor's {s['motor_kw']:g} kW")
    return out


def _valve(a, job):
    """What is wrong with an axis's valve and what hangs on it."""
    kind, valve, out, medium = a["kind"], a["valve"], [], job["medium"]
    if kind == "single" and valve != "3/2":
        out.append("a single-acting cylinder takes a 3/2 valve")
    elif kind != "single" and valve == "3/2":
        out.append("a 3/2 valve works only a single-acting cylinder")
    elif valve[0] == "4" and medium == "pneumatic":
        out.append(f"{valve} is for a hydraulic circuit; with air take 5/{valve[-1]}")
    elif valve[0] == "5" and medium == "hydraulic":
        out.append(f"{valve} is for a pneumatic circuit; with oil take 4/{valve[-1]}")
    centre = a.get("centre")
    if valve.endswith("/3"):
        if centre is None:
            out.append(f"say the centre of its {valve} valve: what it joins at rest")
        if "coils" in a:
            out.append(f"leave out coils: a {valve} valve has two, and springs that centre it")
    elif centre:
        out.append(f"a {valve} valve has no centre position: leave out centre")
    if centre in ("tandem", "open"):
        if medium == "pneumatic":
            out.append(f"centre {centre} would let the air out all the time: take closed or float")
        elif len(job["axes"]) > 1:
            out.append(f"centre {centre} lets the pump idle and so takes the pressure from every other axis: take closed or float")
    if a.get("hold"):
        if medium == "pneumatic" or kind != "double":
            out.append("hold is for a double-acting hydraulic cylinder")
        elif centre != "float":
            out.append("hold needs centre float: the check valves close only when their pilot lines empty into the tank")
    return out


def _axis(a, job):
    kind, out = a["kind"], []
    needs, never = (("displacement_cc",), ("bore_mm", "rod_mm", "stroke_mm", "switches", "load_kn")) if kind == "motor" else (("bore_mm", "rod_mm", "stroke_mm"), ("displacement_cc",))
    out += [f"say its {k}" for k in needs if k not in a] + [f"a {'motor' if kind == 'motor' else 'cylinder'} has no {k}" for k in never if k in a]
    if not out and kind != "motor" and a["rod_mm"] >= a["bore_mm"]:
        out.append("its rod is as thick as its bore")
    out += _valve(a, job)
    if out:
        return out
    does = _net().performance(a, job)
    for move, key in (("extend", "push_kn"), ("retract", "pull_kn")):
        load = a.get("load_kn", {}).get(move)
        if load is not None and key not in does:
            out.append("only its spring pulls it back: leave out load_kn.retract")
        elif load is not None and load > does[key]:
            out.append(f"it can't {'push' if move == 'extend' else 'pull'} {load:g} kN: the pressure gives {does[key]:.{1 if does[key] >= 10 else 2}f} kN")
    return out


def warnings(job):
    out = []
    if job["medium"] == "hydraulic":
        s = job["supply"]
        for a in job["axes"]:
            if a["kind"] == "double" and "extend" in a.get("throttle", ()):
                bar = _net().performance(a, job)["rod_side_bar"]
                out.append(f"{a['name']}: throttling the oil from its rod side can raise that side to {bar:.0f} bar, more than the {s['relief_bar']:g} bar of the relief valve: cylinder, hose and "
                           "fittings there must stand it")
        if not any(a.get("centre") in ("tandem", "open") for a in job["axes"]):
            out.append(f"the pump never idles: while nothing moves, up to {s['relief_bar'] * s['pump_lpm'] / 600:.1f} kW goes over the relief valve and heats the oil")
    return out


def prepare(job):
    """(the job, problems). Only a job without problems may be drawn."""
    problems = [w for err in sorted(_validator().iter_errors(job), key=lambda e: list(map(str, e.absolute_path))) for w in partjob._said(err)]
    if problems:
        return None, problems
    out = json.loads(json.dumps(job))
    problems += _supply(out)
    names = [a["name"] for a in out["axes"]]
    problems += [f"the name {n} is there twice" for n in dict.fromkeys(n for n in names if names.count(n) > 1)]
    if not problems:
        problems += [f"{a['name']}: {w}" for a in out["axes"] for w in _axis(a, out)]
    return out, problems
