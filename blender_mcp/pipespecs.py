"""pipe_specs of a job: named classes of pipe (sizes, wall, material, flanges, valves, gaskets). A pipe whose data names one gets from it what it leaves out, and
what isn't in its spec is refused before anything is built. The verifier reads the same specs by itself (pipecheck.spec_problems)."""


def _filled(f, spec, number):
    """The pipe step with its spec's values where it has none of its own."""
    size, out = f["size"].upper(), dict(f)
    if "wall_mm" not in f and size in spec.get("wall_mm", {}):
        out["wall_mm"] = spec["wall_mm"][size]
    for k in ("material", "flange", "gasket"):
        if k not in f and k in spec:
            out[k] = spec[k]
    return out


def _against(f, name, spec, number):
    """Everything in the filled step that its spec doesn't have."""
    size, out = f["size"].upper(), []
    if spec.get("sizes") and size not in spec["sizes"]:
        out.append(f"has no {size} ({', '.join(spec['sizes'])})")
    wall = number(f["wall_mm"]) if "wall_mm" in f else None
    if wall is not None and size in spec.get("wall_mm", {}) and abs(wall - spec["wall_mm"][size]) > 0.05:
        out.append(f"has {size} with a wall of {spec['wall_mm'][size]:g} mm, not {wall:g}")
    if "material" in spec and f.get("material") != spec["material"]:
        out.append(f"is of {spec['material']}, not {f['material']}")
    if "flange" in spec:
        own, nozzle = {spec["flange"]}, {spec["flange"], *spec.get("nozzle_flanges", [])}
        used = [("the line", f.get("flange"), own), *((f"its {e} end", f[e].get("flange"), nozzle) for e in ("from", "to")), *((v["name"], v.get("flange"), own) for v in f.get("valves", []))]
        out += [f"has {spec['flange']} flanges, not {has} as at {where}" + (" (nozzle_flanges in the spec allows others at nozzles)" if allowed is nozzle else "")
                for where, has, allowed in used if has and has not in allowed]
    if spec.get("valves"):
        out += [f"has no {v['kind']} valve like {v['name']} ({', '.join(spec['valves'])})" for v in f.get("valves", []) if v["kind"] not in spec["valves"]]
    return out


def fill(features, origins, specs, number):
    """(the features with every pipe's spec filled in, problems). number(value): a job number worked out, or None when it isn't known yet."""
    if not specs:
        return features, []
    out, problems = [], []
    for f, origin in zip(features, origins):
        name = f.get("data", {}).get("spec") if f["op"] == "pipe" else None
        if name is None:
            out.append(f)
            continue
        if name not in specs:
            problems.append(f"{origin} (pipe): {f['name']} has spec {name}, which isn't in pipe_specs ({', '.join(specs)})")
            out.append(f)
            continue
        out.append(_filled(f, specs[name], number))
        problems += [f"{origin} (pipe): {f['name']}: spec {name} {p}" for p in _against(out[-1], name, specs[name], number)]
    return out, problems
