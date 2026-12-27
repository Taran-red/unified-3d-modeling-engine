"""Where the saw cuts of a concrete floor go. Plain numbers in mm, no IFC; elements.py cuts them. A cut makes the slab crack in a straight line below it as the
concrete shrinks. Unless a job says otherwise it is a quarter of the slab deep and at least 25 mm, a usual rule for such cuts; how far apart they have to be
depends on the concrete and its reinforcement, so a job always says that."""
import math

LEAST_BAY, LEAST_DEEP, EDGE = 1000.0, 25.0, 100.0


def layout(lo, hi, xs=None, ys=None, largest=None, depth=None, width=5.0):
    """lo, hi: the slab's extent. Cuts at xs and ys, or evenly so that no bay is longer than largest: {"x", "y", "depth", "width", "longest_to_shortest"}."""
    thick = hi[2] - lo[2]
    if largest is not None:
        if largest < LEAST_BAY:
            raise ValueError(f"the largest bay has to be at least {LEAST_BAY:g} mm")
        xs, ys = ([a + (b - a) * i / n for i in range(1, n)] for a, b in zip(lo[:2], hi[:2]) for n in [math.ceil((b - a) / largest - 1e-6)])
    depth = max(LEAST_DEEP, round(thick / 4)) if depth is None else depth
    out = {"depth": depth, "width": width}
    for name, v in out.items():
        if v <= 0:
            raise ValueError(f"the {name} of a joint has to be more than 0")
    if depth >= thick:
        raise ValueError(f"{depth:g} mm goes right through the slab ({thick:g} mm thick)")
    worst = []
    for k, (name, cuts) in enumerate((("x", xs), ("y", ys))):
        cuts = sorted(cuts or [])
        for c in cuts:
            if not lo[k] <= c <= hi[k]:
                raise ValueError(f"the joint at {name} {c:g} is outside the slab ({lo[k]:g} to {hi[k]:g})")
            if min(c - lo[k], hi[k] - c) < EDGE:
                raise ValueError(f"the joint at {name} {c:g} is at the edge of the slab")
        if any(b - a < EDGE for a, b in zip(cuts, cuts[1:])):
            raise ValueError(f"two joints along {name} are closer than {EDGE:g} mm")
        out[name] = cuts
        ends = [lo[k], *cuts, hi[k]]
        worst.append([b - a for a, b in zip(ends, ends[1:])])
    if not out["x"] and not out["y"]:
        raise ValueError("there is no joint in it: the slab is no longer than one bay")
    (x, y) = worst
    out["longest_to_shortest"] = round(max(max(x) / min(y), max(y) / min(x)), 2)
    return out
