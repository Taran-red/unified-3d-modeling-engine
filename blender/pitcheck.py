"""The verifier's own measuring of pits, trenches and bunds: sight lines through the finished solids say how wide, how deep and how thick they are, whether
they are closed all round, and how much a bund holds. Plain numpy; shares no code with pits.py, which lays them out."""
import re

import numpy as np

TOL = 1.0  # mm


def hits(items, start, way):
    """Where a sight line goes in or out of the items: sorted distances from its start."""
    out = []
    for p in items:
        tri = p["verts"][np.asarray(p["faces"], int).reshape(-1, 3)]
        e1, e2, s = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0], np.asarray(start, float) - tri[:, 0]
        h = np.cross(np.asarray(way, float), e2)
        det = (e1 * h).sum(1)
        ok = np.abs(det) > 1e-9 * np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1)
        det = np.where(ok, det, 1.0)
        q = np.cross(s, e1)
        u, v, t = (s * h).sum(1) / det, (q @ np.asarray(way, float)) / det, (e2 * q).sum(1) / det
        out += list(t[ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-6)])
    out = np.sort(out)
    return out[np.concatenate([[True], np.diff(out) > 0.01])] if len(out) else out


def _axes(want):
    a = np.radians(want["direction"])
    return np.array([np.cos(a), np.sin(a), 0]), np.array([-np.sin(a), np.cos(a), 0])


def _level(items, point, ways):
    """Is there something 1 mm below a point? A saw cut in a floor may run just there, so a step aside along each of the ways counts too; a gap that
    follows a wall is still there after a step along it."""
    for step in [np.zeros(3), sum(23.0 * w for w in ways), sum(-23.0 * w for w in ways)]:
        d = hits(items, point + step, [0, 0, -1])
        if len(d) and abs(d[0] - 1) <= TOL:
            return True
    return False


def _sides(items, want, heights, what):
    """Clear width both ways, wall thickness and closed corners, at some heights above or below the floor."""
    along, across = _axes(want)
    middle, (wide, deep), out = np.array([*want["at"], want["top"]], float), want["size"], set()
    for z in heights:
        for way, half, other, reach in ((along, wide / 2, across, deep / 2), (across, deep / 2, along, wide / 2)):
            for sign in (-1, 1):
                for side in (-0.98, -0.31, 0.03, 0.47, 0.98):
                    d = hits(items, middle + other * reach * side + [0, 0, z], way * sign)
                    if not len(d):
                        out.add(f"{what} is open on a side")
                    elif abs(d[0] - half) > TOL:
                        out.add(f"{what} is {d[0]:.0f} mm from its middle to a wall, not {half:g}")
                    elif not np.any(np.abs(d - half - want["wall"]) < TOL):
                        out.add(f"a wall of {what} isn't {want['wall']:g} mm thick")
    return sorted(out)


def pit(parts, floor, want):
    """What is wrong with one pit. parts: its walls and base; floor: the slab it is cut into, or None; want: "at", "direction", "size" (clear, along that and
    across), "depth", "wall", "base", "top" (of the floor)."""
    every, out = parts + ([floor] if floor else []), _sides(parts, want, [-0.02 * want["depth"], -0.5 * want["depth"], -0.98 * want["depth"]], "it")
    along, across = _axes(want)
    middle, down = np.array([*want["at"], want["top"] + 1], float), [0, 0, -1]
    for u in (-0.98, -0.4, 0.05, 0.6, 0.98):
        for v in (-0.98, -0.3, 0.05, 0.5, 0.98):
            d = hits(every, middle + along * u * want["size"][0] / 2 + across * v * want["size"][1] / 2, down)
            if not len(d):
                out.append("it has no bottom somewhere")
            elif abs(d[0] - 1 - want["depth"]) > TOL:
                out.append(f"it is {d[0] - 1:.0f} mm deep, not {want['depth']:g}")
            elif not np.any(np.abs(d - 1 - want["depth"] - want["base"]) < TOL):
                out.append(f"its base isn't {want['base']:g} mm thick")
    if floor:  # what lies round it: the slab reaches its walls, and their tops are level with it
        for way, half in ((along, want["size"][0] / 2), (across, want["size"][1] / 2)):
            for sign in (-1, 1):
                for off in (0.5 * want["wall"], want["wall"] + 5):
                    if not _level(every, middle + way * sign * (half + off), [np.cross(way, [0, 0, 1])]):
                        out.append("there is a gap or a step between it and the floor")
    top = max(p["verts"][:, 2].max() for p in parts)
    if abs(top - want["top"]) > TOL:
        out.append(f"its walls end {top - want['top']:.0f} mm above the floor")
    return list(dict.fromkeys(out))


def below(item, level):
    """The volume of a closed solid below a level, mm3. Seen from a point at that level the cut face adds nothing, so only the clipped triangles count."""
    tri = item["verts"][np.asarray(item["faces"], int).reshape(-1, 3)] - [0, 0, level]
    lo, hi = item["verts"].min(0), item["verts"].max(0)
    eye, total = np.array([*(lo + hi)[:2] / 2, 0.0]), 0.0
    whole = tri[(tri[:, :, 2] <= 0).all(1)] - eye
    total += np.einsum("ij,ij->i", whole[:, 0], np.cross(whole[:, 1], whole[:, 2])).sum() / 6
    for t in tri[(tri[:, :, 2] < 0).any(1) & (tri[:, :, 2] > 0).any(1)]:
        ring = []
        for a, b in zip(t, np.roll(t, -1, 0)):
            if a[2] <= 0:
                ring.append(a)
            if (a[2] < 0 < b[2]) or (b[2] < 0 < a[2]):
                ring.append(a + (b - a) * a[2] / (a[2] - b[2]))
        ring = np.array(ring) - eye
        total += sum(ring[0] @ np.cross(p, q) for p, q in zip(ring[1:], ring[2:])) / 6
    return abs(float(total))


def bund(walls, floor, others, want):
    """What is wrong with one bund, and what it holds up to its rim. others: whatever else may stand in it; want: "at", "direction", "size" (clear), "height",
    "wall", "top" (of the floor), "holds" (m3 it has to hold, or None). (problems, {"holds_m3", "stands_in_it"})."""
    out = _sides(walls, want, [0.02 * want["height"], 0.5 * want["height"], 0.98 * want["height"]], "it")
    lo, hi = min(p["verts"][:, 2].min() for p in walls), [p["verts"][:, 2].max() for p in walls]
    if max(abs(z - want["top"] - want["height"]) for z in hi) > TOL:
        out.append(f"its walls end {min(hi) - want['top']:.0f} to {max(hi) - want['top']:.0f} mm above the floor, not {want['height']:g}")
    if abs(lo - want["top"]) > TOL:
        out.append(f"its walls start {lo - want['top']:.0f} mm above the floor")
    along, across = _axes(want)
    middle = np.array([*want["at"], want["top"] + 1], float)
    if floor:
        for u in (-1, 0, 1):
            for v in (-1, 0, 1):
                if not _level([floor], middle + along * u * (want["size"][0] / 2 + want["wall"] - 1) + across * v * (want["size"][1] / 2 + want["wall"] - 1), [along, across]):
                    out.append("it doesn't stand on the floor all over")
    rim, taken, inside = want["top"] + want["height"], 0.0, []
    for p in others:
        v = p["verts"] - [*want["at"], 0]
        x, y = v @ along, v @ across
        if v[:, 2].min() < rim - TOL and v[:, 2].max() > want["top"] + TOL and x.min() < want["size"][0] / 2 and x.max() > -want["size"][0] / 2 and y.min() < want["size"][1] / 2 and y.max() > -want["size"][1] / 2:
            taken += below(p, rim) - below(p, want["top"])
            inside.append(p["name"])
    holds = (want["size"][0] * want["size"][1] * want["height"] - taken) / 1e9
    if want.get("holds") and holds < want["holds"] - 1e-6:
        out.append(f"it holds {holds:.2f} m3, and it has to hold {want['holds']:g}")
    return list(dict.fromkeys(out)), {"holds_m3": round(holds, 3), "stands_in_it": inside}


def plan_names(wholes, place):
    """What the plan has to say of each pit, trench and bund, and where it lies on paper, as pipeplancheck.label_problems() wants it. wholes: [{"guid", "name",
    "kind", "says" (its description), "way" (x along it, on plan), "parts"}]; place: world mm to paper."""
    out = {}
    for w in wholes:
        turn = np.stack([w["way"], [-w["way"][1], w["way"][0]]])
        points = np.concatenate([p["verts"] for p in w["parts"]])
        flat = points[:, :2] @ turn.T
        (x0, y0), (x1, y1), top = flat.min(0), flat.max(0), points[:, 2].max()
        ring = [place(np.array([*(np.array(c) @ turn), top])) for c in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        if w["kind"] == "Bund":
            size, word = top - points[:, 2].min(), "high"
        else:  # down to its own floor, not to the underside of its base
            down = hits(w["parts"], [*(np.array([(x0 + x1) / 2 + 7, (y0 + y1) / 2 + 3]) @ turn), top + 1], [0, 0, -1])
            size, word = (down[0] - 1 if len(down) else 0), "deep"
        holds = re.search(r"([\d.]+) m3", w["says"] or "")
        if w["kind"] == "Loading dock":  # c_docks() checks that its description says what the job does
            size, word = float((re.findall(r"Floor (\d+) mm above the yard", w["says"] or "") or [0])[0]), "above yard"
        name = " ".join((w["name"] or w["kind"]).split())[:40]
        if w["kind"] == "Pallet racking":  # c_racking() counts them and compares its description
            out[w["guid"]] = {"text": f"{name}, {(re.findall(r'(\d+) pallet places', w['says'] or '') or ['no'])[0]} pallet places",
                              "seen": np.array([[ring[0], ring[1], ring[2]], [ring[0], ring[2], ring[3]]], float), "wanted": True}
            continue
        if w["kind"] == "Platform":  # its parts are its deck
            high = "±0.000" if abs(top) < 0.5 else ("+" if top > 0 else "-") + f"{abs(top) / 1000:.3f}"
            out[w["guid"]] = {"text": f"{name}, {x1 - x0:.0f} x {y1 - y0:.0f}, top {high}", "seen": np.array([[ring[0], ring[1], ring[2]], [ring[0], ring[2], ring[3]]], float), "wanted": True}
            continue
        out[w["guid"]] = {"text": f"{' '.join((w['name'] or w['kind']).split())[:40]}, {round(size)} {word}" + (f", holds {holds[1]} m³" if holds else ""),
                          "seen": np.array([[ring[0], ring[1], ring[2]], [ring[0], ring[2], ring[3]]], float), "wanted": True}
    return out
