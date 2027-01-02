"""Ducts and cable trays on plans: a dashed outline of what runs above the cut, each run's name and size beside it, and the height of its underside.
pipeplan.py does the drawing and the placing; ductcheck.py reads it back for the verifier."""
import re

import numpy as np
import shapely

import pipeplan

KINDS = ("DuctSegment", "DuctFitting", "CableCarrierSegment", "CableCarrierFitting")
NOTES = {"BOD": "BOD: height of a duct's underside above the floor it is on.", "BOT": "BOT: height of a cable tray's underside above the floor it is on."}


def _size(kind, name):
    """The size in the name of a type that ductwork.py made: "400 x 200" or "315 dia"."""
    m = re.match(r"(?:Duct|Cable ladder) ([\d.]+ (?:x [\d.]+|dia)\b)", name or "")
    return m.group(1) if m else None


def collect(ifc):
    """Every duct and cable tray, as pipeplan.collect() gives lines of pipe, and "tray"; the "levels" hold the underside's height as "z"."""
    lines = pipeplan.collect(ifc, KINDS, _size)
    for ln in lines:
        ln["tray"] = any(ifc.by_id(i).is_a("IfcCableCarrierSegment") or _typed(ifc.by_id(i), "IfcCableCarrier") for i in ln["ids"])
        ln["high"] = min(float(np.ptp(v[:, 2])) for v, *_ in ln["parts"])
        for s in ln["levels"]:
            s["middle"], s["z"] = s["z"], min(float(v[:, 2].min()) for v, *_ in s["parts"])
    return lines


def _typed(el, start):
    import ifcopenshell.util.element as ue
    of = ue.get_type(el)
    return of is not None and of.is_a().startswith(start)


def outline(line, lo, hi):
    """What it covers between two heights; a ladder as one band, without the gaps between its rungs."""
    if not line["tray"]:
        return pipeplan.outline(line, lo, hi)
    parts = []
    for verts, faces, straight in line["parts"]:
        raw = pipeplan.overhead(verts, faces, lo, hi, lambda polygons: shapely.union_all(polygons, grid_size=0.01))
        level = np.ptp(verts[:, 2]) < 1.01 * line["high"]
        parts.append(raw if level and not straight else raw.convex_hull)  # the rails of a level bend close its gaps, with the straights at its ends
    whole = shapely.union_all([p.buffer(1.0, join_style="mitre") for p in parts if not p.is_empty])
    filled = [shapely.Polygon(p.exterior, [r for r in p.interiors if shapely.Polygon(r).area > 2e6]) for p in shapely.get_parts(whole) if not p.is_empty]
    return shapely.union_all(filled).buffer(-1.0, join_style="mitre").simplify(0.5) if filled else shapely.Polygon()


def labelled(line, level, top, spot):
    """(its name to place or None, the heights to place) on the plan of the storey from level to top."""
    if not line["text"]:
        return None, []
    at = pipeplan.places_for(line, level, top, spot)
    name = {"text": line["text"], "guid": line["guid"], **at} if at["straights"] or at["spots"] else None
    return name, [{"text": f"{'BOT' if line['tray'] else 'BOD'} {round(s['z'] - level)}", "guid": line["guid"], **pipeplan.places_for(s, level, top, spot)} for s in line["levels"]]
