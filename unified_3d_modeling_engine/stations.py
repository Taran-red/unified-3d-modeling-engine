"""Control stations: a pipe's `stations` become a control valve between two block valves in the pipe, and a bypass pipe round them with a valve
of its own. The field stays on the pipe, so the verifier can look for the station in the finished model."""

OWN = ("length_mm", "height_mm", "actuator_mm", "stem", "flange", "kv")  # of the control valve


def lay(f, number, piping):
    """One pipe step with stations as pipe steps: [itself with the valves, each bypass]. number(value): a job number worked out, or None; piping: the
    builder's own sizes. Raises ValueError with what is wrong."""
    out = {**f, "valves": [*f.get("valves", [])]}
    out.setdefault("as", "station_" + "".join(c if c.isascii() and c.isalnum() else "_" for c in f["name"].lower())[:50])
    extra = []
    for s in f["stations"]:
        try:
            valves, bypass = _one(out, s, number, piping)
        except ValueError as exc:
            raise ValueError(f"station {s['name']}: {exc}") from None
        out["valves"] += valves
        extra.append(bypass)
    return [out, *extra]


def names(s):
    """What the parts of a station are called: (its block valves, the bypass valve, the bypass pipe)."""
    return s.get("blocks") or [f"{s['name']}-1", f"{s['name']}-2"], s.get("bypass_valve") or f"{s['name']}-3", f"{s['name']} bypass"


def _one(f, s, number, piping):
    def n(value, field):
        v = number(value)
        if v is None:
            raise ValueError(f"{field} has to be a number that is known before the run")
        return v

    size, small = piping.pipe_size(f["size"]), piping.pipe_size(s.get("bypass_size") or f["size"])
    ring = s.get("flange") or f.get("flange") or f["from"].get("flange") or f["to"].get("flange") or "PN16"
    long = lambda kind, of, own=None: own or piping.VALVES[ring][kind].get(of["dn"])  # noqa: E731
    neck = lambda of: piping.FLANGES[ring][of["dn"]][5]  # noqa: E731
    way, out = piping.FACINGS[s["along"]], piping.FACINGS[s["bypass"]]
    if abs(way @ out) > 0:
        raise ValueError(f"bypass ({s['bypass']}) has to be square to along ({s['along']}), the way the pipe runs there")
    stem = piping.FACINGS[s["stem"]] if "stem" in s else piping.FACINGS["+x" if s["along"][1] == "z" else "+z"]
    if out @ stem > 0:
        raise ValueError(f"the bypass would run over its actuator, which points {s.get('stem', 'up') if abs(stem[2]) else s.get('stem', '+x')}: put it to a side or give the valve another stem")
    gap = n(s.get("gap_mm", 100), "gap_mm")
    if not 50 <= gap <= 5000:
        raise ValueError(f"gap_mm must be 50 to 5000, not {gap:g}: the pipe between two of its parts")
    kinds = {"control": size, s.get("block_kind", "gate"): size, "globe": small}
    own = n(s["length_mm"], "length_mm") if "length_mm" in s else None
    for kind, of in kinds.items():
        if long(kind, of, own if kind == "control" else None) is None:
            raise ValueError(f"a {of['name']} {kind} valve has no {ring} length in this tool's table: " + ("give its length_mm" if kind == "control" else "it can't be part of a station yet"))
    block = s.get("block_kind", "gate")
    reach = piping.tee_reach(size, small)
    to_block = long("control", size, own) / 2 + 2 * neck(size) + gap + long(block, size) / 2
    to_tee = to_block + long(block, size) / 2 + neck(size) + gap + size["tee"]
    across = piping.FLANGES[ring][size["dn"]][0]
    least = reach + small["radius"] + 1
    aside = n(s["bypass_mm"], "bypass_mm") if "bypass_mm" in s else max(least, across / 2 + piping.FLANGES[ring][small["dn"]][0] / 2 + 300)
    if aside < least:
        raise ValueError(f"bypass_mm must be at least {least:.0f}, not {aside:g}: a tee and a bend have to fit between the pipe and its bypass")
    if "bypass_mm" not in s:
        aside = 50 * -(-aside // 50)
    straight = 2 * (to_tee - small["radius"])
    if straight < long("globe", small) + 2 * neck(small):
        raise ValueError(f"the bypass has {straight:.0f} mm of straight pipe, and its valve needs {long('globe', small) + 2 * neck(small):g}: make gap_mm larger")
    middle = [n(c, "near_mm") for c in s["near_mm"]]
    at = lambda along, off=0.0: [round(float(c + along * w + off * o), 3) + 0.0 for c, w, o in zip(middle, way, out)]  # noqa: E731
    blocks, third, pipe = names(s)
    ring = {"flange": ring}
    valves = [{"name": blocks[0], "kind": block, "near_mm": at(-to_block), **ring}, {"name": s["name"], "kind": "control", "near_mm": at(0), **ring, **{k: s[k] for k in OWN if k in s}},
              {"name": blocks[1], "kind": block, "near_mm": at(to_block), **ring}]
    axis = s["bypass"][1]
    ends = {which: {"on": "$" + f["as"], "near_mm": at(where), "facing": s["bypass"]} for which, where in (("from", -to_tee), ("to", to_tee))}
    same = {k: f[k] for k in ("container", "material", "hole_margin_mm", "gasket", "flange") if k in f}
    if "wall_mm" in f and small["name"] == size["name"]:
        same["wall_mm"] = f["wall_mm"]
    if "data" in f:  # the same service and spec, and the next free number
        same["data"] = {k: v for k, v in f["data"].items() if k != "number"}
    return valves, {"op": "pipe", "name": pipe, "size": small["name"], **same, **ends, "via": [{f"{axis}_mm": at(0, aside)["xyz".index(axis)]}],
                    "valves": [{"name": third, "kind": "globe", "near_mm": at(0, aside), **ring}]}
