"""Pits, trenches and bunds, worked out from their clear sizes. Plain numbers in mm, no IFC; elements.py builds what this says. Sizes only: nothing is
calculated for the ground, for water pressure or for strength.

Round the middle of the pit or bund, x along it, z up from the floor it is cut into or stands on. A part is {"at": its middle on plan, "size", "top", "high"}."""
import math


def _ring(size, wall, top, high):
    """Four walls round a clear inside: two along it with the corners, two between them."""
    along, across = size
    return [{"at": [0, s * (across + wall) / 2], "size": [along + 2 * wall, wall], "top": top, "high": high} for s in (-1, 1)] + \
           [{"at": [s * (along + wall) / 2, 0], "size": [wall, across], "top": top, "high": high} for s in (-1, 1)]


def _some(**sizes):
    for name, v in sizes.items():
        if v <= 0:
            raise ValueError(f"its {name.replace('_', ' ')} has to be more than 0")


def pit(size, depth, wall, base):
    """size: clear [along, across]; depth: from the floor to the pit's own floor. The hole in the floor takes its walls too."""
    _some(length=size[0], width=size[1], depth=depth, wall_thickness=wall, base_thickness=base)
    outer = [size[0] + 2 * wall, size[1] + 2 * wall]
    return {"hole": outer, "walls": _ring(size, wall, 0, depth), "base": {"at": [0, 0], "size": outer, "top": -depth, "high": base}}


def trench(start, end, width, depth, wall, base):
    """A pit along a line, clear from its start to its end."""
    long = math.dist(start, end)
    return {**pit([long, width], depth, wall, base), "at": [(a + b) / 2 for a, b in zip(start, end)], "size": [long, width],
            "direction": math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))}


def bund(size, height, wall):
    """Walls on the floor round a clear inside. holds_m3: with nothing standing in it."""
    _some(length=size[0], width=size[1], height=height, wall_thickness=wall)
    return {"walls": _ring(size, wall, height, height), "holds_m3": size[0] * size[1] * height / 1e9}
