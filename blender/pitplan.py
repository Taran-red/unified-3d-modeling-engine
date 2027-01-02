"""Names of pits, trenches, bunds, loading docks, platforms and pallet racking on the floor plans, with what a plan can't show: how deep or how high they are, what a bund has to
hold, how many pallets the racking has room for.
pipeplan.py finds a place for each. The verifier measures them again in pitcheck.py, which shares no code with this."""
import math
import re

import numpy as np
import shapely

import equipnames
import pipeplan

KINDS = ("Pit", "Trench", "Bund", "Loading dock", "Platform", "Pallet racking")


def level(z):
    """A height in the model as drawings write levels: in metres, with its sign."""
    return "±0.000" if abs(z) < 0.5 else f"{z / 1000:+.3f}"


def collect(ifc, model):
    """Every pit, trench, bund, loading dock and platform: [{"guid", "storey", "kind", "text", "outline" (its corners on plan), "line" (start, end and half its width, of a trench), "on"}]."""
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up
    out = []
    for whole in ifc.by_type("IfcElementAssembly"):
        storey = ue.get_container(whole, ifc_class="IfcBuildingStorey")
        walls = [np.array(model.mesh(p)[0], float) for p in ue.get_parts(whole) if (p.is_a("IfcWall") or p.ObjectType in ("Deck", "Rack frame")) and p.Representation]
        if whole.ObjectType not in KINDS or not storey or not walls:
            continue
        m = np.array(up.get_local_placement(whole.ObjectPlacement), float)
        m[:3, 3] *= model.unit
        local = [(v - m[:3, 3]) @ m[:3, :3] for v in walls]
        lo, hi = np.min([v.min(0) for v in local], axis=0), np.max([v.max(0) for v in local], axis=0)
        flat = lambda x, y: (m[:3, :3] @ [x, y, 0] + m[:3, 3])[:2]  # noqa: B023,E731
        said, high = whole.ObjectType, round(hi[2] - lo[2])
        holds = re.search(r"at least ([\d.]+) m3", whole.Description or "")
        text = f"{equipnames.short(whole.Name or said)}, {high} {'high' if said == 'Bund' else 'deep'}" + (f", holds {holds.group(1)} m³" if holds else "")
        if said == "Loading dock":
            text = f"{equipnames.short(whole.Name or said)}, {re.search(r'Floor (\d+)', whole.Description or 'Floor 0').group(1)} above yard"
        if said == "Platform":
            text = f"{equipnames.short(whole.Name or said)}, {round(hi[0] - lo[0])} x {round(hi[1] - lo[1])}, top {level(hi[2] + m[2, 3])}"
        if said == "Pallet racking":
            text = f"{equipnames.short(whole.Name or said)}, {(re.findall(chr(94) + r'(\d+) pallet', whole.Description or '') or [0])[0]} pallet places"
        middle, half = (lo + hi) / 2, (hi - lo) / 2
        ends = (flat(lo[0], middle[1]), flat(hi[0], middle[1]), half[1]) if half[0] >= half[1] else (flat(middle[0], lo[1]), flat(middle[0], hi[1]), half[0])
        edge = (local[0].min(0) + local[0].max(0)) / 2  # a line to a bund ends on its wall: a tank may stand in the middle
        out.append({"guid": whole.GlobalId, "storey": storey.GlobalId, "kind": said, "text": text, "line": ends if said == "Trench" else None,
                    "outline": [flat(x, y) for x, y in ((lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1]))],
                    "on": flat(*edge[:2]) if said == "Bund" else flat(*middle[:2])})
    return out


def names(doc, g, pits, spot, taken):
    """The names on the plan of one storey as a group, or None; the GlobalIds of those without room."""
    runs = []
    for p in pits:
        ring = np.array([spot(q) for q in p["outline"]], float)
        run = {"text": p["text"], "guid": p["guid"], "line": p["guid"], "straights": [], "spots": []}
        if p["line"]:
            a, b = (spot(q) for q in p["line"][:2])
            run["straights"] = [(a, b, p["line"][2] * math.dist(a, b) / math.dist(*p["line"][:2]))]
        else:
            run.update(boxes=[(*ring.min(0), *ring.max(0))], on=spot(p["on"]), within=True, body=shapely.Polygon(ring))
        runs.append(run)
    placed = pipeplan.place(runs, *equipnames.drawn_lines(g), taken)
    return pipeplan.labels(doc, [t for t in placed if t], "pit") if any(placed) else None, [r["guid"] for r, t in zip(runs, placed) if not t]
