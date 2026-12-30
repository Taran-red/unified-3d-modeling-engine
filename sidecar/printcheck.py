"""A part for a 3D printer (filament, one nozzle): its STL is read back and held against the solid, and what a printer can't make is measured
on its triangles. The limits are common starting points for a 0.4 mm nozzle (see the 3d-printing skill); a user's own trials come before them."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

LOSS = 0.02  # mm a round hole may lose in diameter by being made of straight pieces
SIZE = 0.03  # mm the file's size may differ from the solid's
ACROSS = np.cos(np.radians(30))  # two faces this nearly parallel make a wall or a gap; a sharp edge isn't one
STEEP = np.cos(np.radians(45)) + 0.01  # a face leaning out further than 45 degrees needs something under it
WALLS = {"PLA": (2, 2.5), "PETG": (2, 2.5), "TPU": (1.5, 2), "other": (2, 2.5)}  # nozzle widths: no wall below the first, a warning below the second
GAPS = {"PLA": (0.2, 0.3), "PETG": (0.25, 0.35), "TPU": (0.4, 0.5), "other": (0.2, 0.3)}  # mm: closes below the first, may below the second
SMALL, UNDER, SAGS = 1, 3, 5  # mm: a hole too small to make, one that comes out too small, a lying one with a roof that sags
RAYS = 4000
WAYS = {s + c: np.eye(3)[i] * (1 if s == "" else -1) for i, c in enumerate("xyz") for s in ("", "-")}


def read(file):
    """The triangles of a binary STL, (n, 3 corners, 3)."""
    raw = file.read_bytes()
    n = int.from_bytes(raw[80:84], "little") if len(raw) >= 84 else -1
    if n < 1 or len(raw) != 84 + 50 * n:
        raise ValueError(f"{file.name} can't be read as a binary STL")
    return np.frombuffer(raw[84:], dtype=np.dtype([("f", "<f4", 12), ("a", "<u2")]))["f"][:, 3:].reshape(-1, 3, 3)


def stl(file, solid, bores):
    """(problems, figures, triangles) of the file for the printer: one closed skin the right way out, the solid's size and volume, round holes round enough."""
    if not file.is_file():
        return [f"there is no {file.name}"], {}, None
    try:
        tri = read(file)
    except ValueError as err:
        return [str(err)], {}, None
    problems = []
    at, index = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
    index, tri = index.reshape(-1, 3), tri.astype(float)
    real = (index != np.roll(index, 1, axis=1)).all(axis=1)  # a triangle with two corners in one place, as at a drill's tip, is nothing
    index, tri = index[real], tri[real]
    ab = np.concatenate([index[:, [0, 1]], index[:, [1, 2]], index[:, [2, 0]]])
    way, there = np.unique(ab[:, 0].astype(np.int64) * len(at) + ab[:, 1], return_counts=True)
    _, both = np.unique(np.sort(ab, axis=1) @ np.array([len(at), 1], dtype=np.int64), return_counts=True)
    if (both == 1).any():
        problems.append(f"the skin is open: {(both == 1).sum()} edges have a triangle on one side only")
    if (both > 2).any():
        problems.append(f"{(both > 2).sum()} edges are shared by more than two triangles")
    volume = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6
    if (there > 1).any() and (both == 2).all() or volume <= 0:
        problems.append("triangles are inside out")
    bodies = connected_components(coo_matrix((np.ones(len(ab)), (ab[:, 0], ab[:, 1])), shape=(len(at),) * 2), directed=False)[0]
    if bodies != len(solid.shells()):
        problems.append(f"the file holds {bodies} separate skins, the solid has {len(solid.shells())}")
    bb = solid.bounding_box()
    size, want = np.ptp(at, axis=0), np.array(tuple(bb.size))
    off = max(np.abs(at.min(0) - np.array(tuple(bb.min))).max(), np.abs(at.max(0) - np.array(tuple(bb.max))).max())
    if off > SIZE:
        problems.append(f"its size is {' x '.join(f'{x:.2f}' for x in size)} mm and the solid's {' x '.join(f'{x:.2f}' for x in want)}, or it lies elsewhere")
    elif abs(volume - solid.volume) > SIZE * solid.area:
        problems.append(f"it holds {volume:.0f} mm3 and the solid {solid.volume:.0f}")
    loss, one, two = 0.0, at[ab[:, 0]].astype(float), at[ab[:, 1]].astype(float)
    for d, q, w in bores:
        r1, r2, mid = (np.linalg.norm(np.cross(p - q, w), axis=1) for p in (one, two, (one + two) / 2))
        on = (np.abs(r1 - d / 2) < 1e-3) & (np.abs(r2 - d / 2) < 1e-3) & (np.abs((two - one) @ w) < 1e-3) & (np.linalg.norm(two - one, axis=1) < d / 2)
        if on.any():
            loss = max(loss, d - 2 * mid[on].min())
    if loss > LOSS + 1e-3:
        problems.append(f"a round hole loses {loss:.3f} mm of its diameter to straight pieces")
    return problems, {"triangles": len(tri), "hole_loss_mm": round(float(loss), 4)}, tri


def first_hit(at, way, tri):
    """How far each ray goes until it meets a triangle, and which: (distance, index), inf where it meets none."""
    a, e1, e2 = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    far, which = np.full(len(at), np.inf), np.zeros(len(at), int)
    step = max(1, 1_500_000 // len(tri))
    for i in range(0, len(at), step):
        o, d = at[i:i + step, None], way[i:i + step, None]
        h = np.cross(d, e2[None])
        det = (e1[None] * h).sum(2)
        with np.errstate(divide="ignore", invalid="ignore"):
            s = o - a[None]
            u = (s * h).sum(2) / det
            q = np.cross(s, e1[None])
            v = (d * q).sum(2) / det
            t = (e2[None] * q).sum(2) / det
            hit = (np.abs(det) > 1e-12) & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-3)
        t[~hit] = np.inf
        k = t.argmin(1)
        far[i:i + step], which[i:i + step] = t[np.arange(len(k)), k], k
    return far, which


def hangs(tri, normal, area, up, bores):
    """Which triangles need something under them, standing that way up; and the area on the bed and the height."""
    high = tri @ up
    low = high.min()
    needs = (normal @ up < -STEEP) & (high.max(1) > low + 0.01)
    middle = tri.mean(1)
    for d, q, w in bores:
        if d < SAGS and abs(w @ up) < 0.7:  # a small lying hole closes over by itself
            needs &= ~(np.abs(np.linalg.norm(np.cross(middle - q, w), axis=1) - d / 2) < 0.03)
    return needs, float(area[(high.max(1) <= low + 0.01) & (normal @ up < -0.99)].sum()), float(np.ptp(high))


def fits(size, axis, bed):
    """Does a part of this size stand on the bed with that axis up, as it is or turned a quarter?"""
    a, b = (size[i] for i in range(3) if i != axis)
    return size[axis] <= bed[2] and (a <= bed[0] and b <= bed[1] or b <= bed[0] and a <= bed[1])


def check(tri, skin, rows, bores, job, blame, rng):
    """(problems, figures) of printing the part. skin: points on every face with the way out there; blame(points): the feature each lies on."""
    asked = job["validation"]["print"]
    asked = asked if isinstance(asked, dict) else {}
    nozzle, material, up = asked.get("nozzle_mm", 0.4), asked.get("material", "PLA"), asked.get("up", "z")
    problems, warnings = [], []
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(cross, axis=1) / 2
    tri, cross, area = tri[area > 1e-9], cross[area > 1e-9], area[area > 1e-9]
    normal = cross / (2 * area[:, None])

    k = rng.choice(len(tri), RAYS, p=area / area.sum())
    u, v = rng.random((2, RAYS))
    u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
    at = np.concatenate([tri[k, 0] + u[:, None] * (tri[k, 1] - tri[k, 0]) + v[:, None] * (tri[k, 2] - tri[k, 0]), skin[0]])
    out = np.concatenate([normal[k], skin[1]])
    limits = [x * nozzle for x in WALLS[material]]

    def narrow(way, low, high, what, bad, unsure):
        far, which = first_hit(at, out * way, tri)
        facing = np.isfinite(far) & ((normal[which] * out).sum(1) < -ACROSS)
        close = np.flatnonzero(facing & (far < high - 1e-3))
        close = close[np.argsort(far[close])][:300]
        said = {}
        for i, name in zip(close, blame(at[close]) if len(close) else []):
            said.setdefault(name or "the part", []).append(i)
        for name, points in said.items():
            if len(points) < 2:
                continue  # one point alone is an edge, not a wall
            thin, p = far[points[0]], at[points[0]]
            (problems if thin < low - 1e-3 else warnings).append(
                f"{name}: {what} of {thin:.2f} mm near ({', '.join(f'{x:.1f}' for x in p)}) {bad if thin < low - 1e-3 else unsure}")
        return float(far[facing].min()) if facing.any() else None
    thinnest = narrow(-1, *limits, "a wall", f"is thinner than {limits[0]:g} mm, two lines of the nozzle: it can be left out" if WALLS[material][0] == 2 else f"is thinner than {limits[0]:g} mm: it can be left out",
                      f"is under {limits[1]:g} mm: weak, and it may come out uneven")
    shut, unsure = GAPS[material]
    narrow(1, shut, unsure, "a gap", f"is under {shut:g} mm: the two sides print as one", f"is under {unsure:g} mm: the two sides may stick together")

    for r in rows:
        lying, d = r["along"][-1] != up[-1], r["drill_mm"]
        if d < SMALL:
            problems.append(f"{r['name']}: a hole of {d:g} mm is too small to print; leave it out and drill it")
        elif d < UNDER:
            warnings.append(f"{r['name']}: a hole of {d:g} mm comes out smaller: drill it after printing or make it 0.2 to 0.5 mm larger")
        elif lying and d >= SAGS:
            warnings.append(f"{r['name']}: a lying hole of {d:g} mm sags at the top: drill or ream it, or give it a pointed roof")

    size = [float(x) for x in np.ptp(tri.reshape(-1, 3), axis=0)]
    bed = asked.get("bed_mm")
    ways = {n: (*hangs(tri, normal, area, w, bores), bed is None or fits(size, "xyz".index(n[-1]), bed)) for n, w in WAYS.items()}
    needs, stands, height, fitting = ways[up]
    hanging = float(area[needs].sum())
    if not fitting:
        others = [n for n, w in ways.items() if w[3]]
        problems.append(f"the part is {' x '.join(f'{x:g}' for x in np.round(size, 2))} mm and doesn't fit the bed of {' x '.join(f'{x:g}' for x in bed)} mm standing on its {'top' if up[0] == '-' else 'foot'} "
                        f"({up} up)" + (f"; it does with {' or '.join(others)} up" if others else " or any other way: split it"))
    best = min((n for n in ways if ways[n][3]) if any(w[3] for w in ways.values()) else ways, key=lambda n: (round(float(area[ways[n][0]].sum())), -round(ways[n][1]), n != up, ways[n][2]))
    if hanging > 1:
        spots = tri.mean(1)[needs]
        biggest = np.argsort(-area[needs])[:60]
        share = {}
        for i, name in zip(biggest, blame(spots[biggest])):
            share[name or "the part"] = share.get(name or "the part", 0) + area[needs][i]
        names = sorted(share, key=share.get, reverse=True)[:4]
        better = float(area[ways[best][0]].sum())
        words = f"{hanging:.0f} mm2 hangs in the air and needs supports: {', '.join(names)}" + (f"; with {best} up it is {better:.0f} mm2" if better < 0.8 * hanging else "")
        (problems if asked.get("supports") is False else warnings).append(words)
        drawing = job["outputs"].get("drawing")
        fitted = {t["of"] for t in (drawing.get("tolerances", []) if isinstance(drawing, dict) else []) if "fit" in t}
        warnings += [f"{n}: supports leave marks on a face with a fit" for n in names if n in fitted]
    if stands < 1:
        warnings.append(f"with {up} up it has no flat face on the bed")
    narrowest = min(s for i, s in enumerate(size) if i != "xyz".index(up[-1]))
    if height > 10 * narrowest:
        warnings.append(f"it stands {height:.0f} mm high on {narrowest:.0f} mm: it may wobble or come loose")
    return problems, {"supports_mm2": round(hanging, 1), "on_bed_mm2": round(stands, 1), "height_mm": round(height, 2), "best_up": best,
                      **({"thinnest_mm": round(thinnest, 3)} if thinnest else {}), **({"warnings": list(dict.fromkeys(warnings))} if warnings else {})}
