"""Sizes of standard parts for assemblies, in mm. Nominal sizes, as published:
bolts and screws ISO 4014, 4017 and 4762, nuts ISO 4032, washers ISO 7089 (fasten.it), deep groove ball bearings (mikipulley.co.jp, gmn.de).
A bearing that neither page lists isn't here.
"""
# thread: (across the flats, head of ISO 4017, head of ISO 4014, thread of ISO 4014 up to 125 long, nut, washer inside, outside, thick, socket head wide, high, its key)
_THREADS = {
    "M3": (5.5, 2, 2, 12, 2.4, 3.2, 7, 0.5, 5.5, 3, 2.5), "M4": (7, 2.8, 2.8, 14, 3.2, 4.3, 9, 0.8, 7, 4, 3), "M5": (8, 3.5, 3.5, 16, 4.7, 5.3, 10, 1, 8.5, 5, 4),
    "M6": (10, 4, 4, 18, 5, 6.4, 12, 1.6, 10, 6, 5), "M8": (13, 5.3, 5.3, 22, 6.8, 8.4, 16, 1.6, 13, 8, 6), "M10": (16, 6.4, 6.4, 26, 8.4, 10.5, 20, 2, 16, 10, 8),
    "M12": (18, 7.5, 7.5, 30, 10.8, 13, 24, 2.5, 18, 12, 10), "M16": (24, 10, 10, 38, 14.8, 17, 30, 3, 24, 16, 14), "M20": (30, 12.5, 12.5, 46, 18, 21, 37, 3, 30, 20, 17),
    "M24": (36, 15, 15, 54, 19, 25, 44, 4, 36, 24, 19), "M30": (46, 19, 18.7, 66, 25.6, 31, 56, 4, 45, 30, 22)}
# number: (bore, outside, wide, least edge radius)
BEARINGS = {
    "6000": (10, 26, 8, 0.3), "6001": (12, 28, 8, 0.3), "6002": (15, 32, 9, 0.3), "6003": (17, 35, 10, 0.3), "6004": (20, 42, 12, 0.6), "6005": (25, 47, 12, 0.6),
    "6006": (30, 55, 13, 1), "6007": (35, 62, 14, 1), "6008": (40, 68, 15, 1), "6010": (50, 80, 16, 1), "6011": (55, 90, 18, 1.1), "6012": (60, 95, 18, 1.1),
    "6200": (10, 30, 9, 0.6), "6201": (12, 32, 10, 0.6), "6202": (15, 35, 11, 0.6), "6203": (17, 40, 12, 0.6), "6204": (20, 47, 14, 1), "6205": (25, 52, 15, 1),
    "6206": (30, 62, 16, 1), "6207": (35, 72, 17, 1), "6208": (40, 80, 18, 1.1), "6210": (50, 90, 20, 1.1), "6211": (55, 100, 21, 1.5), "6212": (60, 110, 22, 1.5),
    "6302": (15, 42, 13, 1), "6303": (17, 47, 14, 1), "6304": (20, 52, 15, 1.1), "6305": (25, 62, 17, 1.1), "6306": (30, 72, 19, 1.1), "6307": (35, 80, 21, 1.5)}
PITCH = {"M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1, "M8": 1.25, "M10": 1.5, "M12": 1.75, "M16": 2, "M20": 2.5, "M24": 3, "M30": 3.5}  # coarse
SCREWS = ("ISO 4014", "ISO 4017", "ISO 4762")
NAMES = {"ISO 4014": "Hexagon head bolt", "ISO 4017": "Hexagon head screw", "ISO 4762": "Socket head cap screw", "ISO 4032": "Hexagon nut", "ISO 7089": "Plain washer"}


def sizes(p):
    """A standard part of a job with its name and sizes, ready to be made and measured. ValueError: there is no such part."""
    kind, thread, long = p["standard"], p.get("thread"), p.get("length_mm")
    if kind in BEARINGS or kind.isdigit():
        if kind not in BEARINGS:
            raise ValueError(f"bearing {kind} isn't in the list ({', '.join(BEARINGS)}): draw it as a part, or give its STEP file")
        if thread or long:
            raise ValueError(f"bearing {kind} has no thread and no length to give")
        bore, wide, thick, edge = BEARINGS[kind]
        return {"kind": "bearing", "name": "Deep groove ball bearing", "number": kind, "bore_mm": bore, "outside_mm": wide, "wide_mm": thick, "edge_mm": edge}
    if thread is None:
        raise ValueError(f"{kind}: give its thread")
    if (long is None) == (kind in SCREWS):
        raise ValueError(f"{kind}: {'give its length_mm' if kind in SCREWS else 'length_mm is for bolts and screws'}")
    flats, head17, head14, turned, nut, inside, outside, thick, round_, high, key = _THREADS[thread]
    out = {"name": NAMES[kind], "number": f"{kind} - {thread}" + (f" x {long:g}" if long else ""), "thread": thread}
    drill = round(int(thread[1:]) - PITCH[thread] + 1e-9, 1)  # as a part job drills for it
    if kind == "ISO 4032":
        return {"kind": "nut", **out, "flats_mm": flats, "high_mm": nut, "drill_mm": drill}
    if kind == "ISO 7089":
        return {"kind": "washer", **out, "inside_mm": inside, "outside_mm": outside, "high_mm": thick}
    out["drill_mm"] = drill
    if not 1.2 * int(thread[1:]) <= long <= 20 * int(thread[1:]):
        raise ValueError(f"{out['number']}: a length of {long:g} mm isn't made in that size")
    if kind == "ISO 4762":
        return {"kind": "screw", **out, "length_mm": long, "round_mm": round_, "high_mm": high, "key_mm": key}
    if kind == "ISO 4014" and long > 125:
        raise ValueError(f"{out['number']}: ISO 4014 is here up to 125 mm long")
    return {"kind": "screw", **out, "length_mm": long, "flats_mm": flats, "high_mm": head14 if kind == "ISO 4014" else head17,
            **({"threaded_mm": min(turned, long)} if kind == "ISO 4014" else {})}
