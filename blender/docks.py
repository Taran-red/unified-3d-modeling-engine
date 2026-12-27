"""Loading docks at a warehouse door: a pit at the floor's edge, open to the yard, with a dock leveller in it, bumpers beside it and a canopy above. Plain
numbers in mm, no IFC; elements.py builds what this says. Sizes only: nothing is calculated for strength.

x runs along the dock's edge from its middle, y into the building from the edge, z up from the floor. A part is a box: {"name", "low", "high"}.

A 2000 x 2500 mm leveller in a pit about 600 mm deep is a common size in makers' lists; the gap round it, the bumpers and the plate's thickness are
this project's own starting values."""
STEEPEST = 0.125  # the most a leveller may slope in use (EN 1398: 12.5 %)
GAP = 15  # mm beside and behind the leveller
PLATE, FRAME = 150, 200  # mm: the leveller's deck, and the frame at its back that carries it


def reach(length):
    """How far above or below the floor a lorry's bed may be before a leveller of this length is too steep."""
    return length * STEEPEST


def dock(width, length, deep, wall, base, yard=None, bumper=None, canopy=None):
    """width, length: clear of the pit; deep: the pit's floor below the building's; yard: how far the yard lies below the floor. bumper: {"size": [wide, high],
    "out"}; canopy: {"out" (from the wall), "clear" (above the yard), "wide", "thick", "from" (the wall's face, y)}."""
    for name, v in {"width": width, "length": length, "wall thickness": wall, "base thickness": base}.items():
        if v <= 0:
            raise ValueError(f"its {name} has to be more than 0")
    if deep <= PLATE:
        raise ValueError(f"its pit has to be deeper than the leveller's deck is thick ({PLATE} mm)")
    if yard is not None and yard <= 0:
        raise ValueError("yard_mm says how far the yard lies below the floor, so it has to be more than 0")
    if yard is not None and deep + base > yard:
        raise ValueError(f"its pit and base go {deep + base:g} mm down, but the yard is only {yard:g} mm below the floor: the pit should be no deeper than the yard")
    if bumper and min(*bumper["size"], bumper["out"]) <= 0:
        raise ValueError("its bumpers' sizes have to be more than 0")
    if canopy and (min(canopy["out"], canopy["wide"], canopy["thick"]) <= 0 or canopy["clear"] <= (yard or 0)):
        raise ValueError("its canopy's sizes have to be more than 0, and clear_mm, measured from the yard, more than yard_mm")
    half, out = width / 2, width / 2 + wall
    part = lambda name, *b: {"name": name, "low": list(b[:3]), "high": list(b[3:])}  # noqa: E731
    parts = [part("pit wall 1", -out, 0, -deep, -half, length, 0), part("pit wall 2", half, 0, -deep, out, length, 0),
             part("pit wall 3", -out, length, -deep, out, length + wall, 0), part("pit base", -out, 0, -deep - base, out, length + wall, -deep),
             part("leveller", GAP - half, 0, -PLATE, half - GAP, length - GAP, 0)]
    if bumper:
        (wide, high), to = bumper["size"], bumper["out"]
        parts += [part("bumper 1", -half - wide, -to, -high, -half, 0, 0), part("bumper 2", half, -to, -high, half + wide, 0, 0)]
    if canopy:
        z = canopy["clear"] - yard
        parts.append(part("canopy", -canopy["wide"] / 2, canopy["from"] - canopy["out"], z, canopy["wide"] / 2, canopy["from"], z + canopy["thick"]))
    return {"parts": parts, "hole": [-out, 0, out, length + wall], "frame": part("frame", GAP - half, length - GAP - FRAME, -deep, half - GAP, length - GAP, -PLATE)}
