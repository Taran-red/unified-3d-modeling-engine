"""A straight belt or roller conveyor from its sizes: frame, belt or rollers, legs and motor. Plain numbers in mm, no Blender: conveyorwork.py builds it, check_job refuses
with the same code what can't work, and the verifier measures the result with conveyorcheck.py. x runs along it on plan, y across it to the left from its middle, z up from
the floor; "long" runs up the slope.

At least three rollers under every load (https://www.interroll.com/fileadmin/products/product_data/Rollers_Technical_Information_Planning/Foerderrollen_Planungsgrundlagen_EN.pdf);
packages on a smooth belt up to 16 degrees (https://www.engineeringtoolbox.com/conveyor-slopes-d_1559.html), boxes up to 30 without cleats and 45 with them
(https://www.cisco-eagle.com/category/3368/incline-conveyor-guide). No drive power, belt pull or strength is calculated."""
import math

FRAME = (40.0, 120.0)  # a side frame: how thick, how deep
PROUD = 10.0  # the belt or the rollers above the frame
BELT, DRUM = 5.0, 100.0  # the belt's thickness, the drums' diameter with the belt
LEG, FOOT, END = 50.0, (120.0, 8.0), 200.0  # square posts, their foot plates, from the end of the frame to the first legs
MOTOR = (320.0, 260.0, 220.0)  # along, across, high
STEEPEST = {"smooth": 16.0, "rough": 30.0, "cleated": 45.0}
FALL = 5.0  # degrees a roller conveyor may fall


def said(value, f):
    """layout()'s arguments from a job step; value works a number out."""
    a, b = ([value(c) for c in f[k]] for k in ("start_mm", "end_mm"))
    top = value(f["top_mm"])
    return {"kind": f["kind"], "length": math.dist(a, b), "tops": (top, value(f["end_top_mm"]) if "end_top_mm" in f else top), "width": value(f["width_mm"]),
            "load": tuple(value(f["load"][k]) for k in ("length_mm", "width_mm", "height_mm")), "surface": f.get("surface", "smooth"), "drive": f.get("drive", "end"),
            **{k: value(f[k + "_mm"]) for k in ("support", "roller", "pitch") if k + "_mm" in f}}


def layout(kind, length, tops, width, load, surface="smooth", support=2500.0, roller=50.0, pitch=None, drive="end"):
    """{"angle", "long", "outer", "rollers" (along the slope), "pitch", "legs", "motor"}. length: on plan; tops: what the load stands on, at its start and its end;
    width: between the side frames; load: the smallest one's length, the widest one's width, the highest one's height."""
    if kind not in ("belt", "roller"):
        raise ValueError(f"there is no conveyor of kind {kind!r}: say belt or roller")
    if surface not in STEEPEST:
        raise ValueError(f"there is no belt surface {surface!r}: say {', '.join(STEEPEST)}")
    if drive not in ("start", "end", "none"):
        raise ValueError(f"the drive sits at the start or the end, or there is none, not {drive!r}")
    if length < 1000:
        raise ValueError(f"{length:g} mm is too short for a conveyor: 1000 or more")
    if support < 500:
        raise ValueError(f"support_mm, between two pairs of legs, has to be 500 or more, not {support:g}")
    if load[1] > width:
        raise ValueError(f"a load {load[1]:g} mm wide doesn't fit between frames {width:g} mm apart")
    rise = tops[1] - tops[0]
    angle, long = math.degrees(math.atan2(rise, length)), math.hypot(length, rise)
    if kind == "belt" and abs(angle) > STEEPEST[surface] + 1e-6:
        more = next((f"; a {s} belt goes up to {d:g}" for s, d in STEEPEST.items() if d >= abs(angle)), "")
        raise ValueError(f"it climbs {abs(angle):.1f} degrees, loads stay put on a {surface} belt up to {STEEPEST[surface]:g}{more}")
    if kind == "roller" and angle > 1e-6:
        raise ValueError("loads don't climb on rollers: a conveyor that has to rise needs a belt")
    if kind == "roller" and angle < -FALL:
        raise ValueError(f"it falls {-angle:.1f} degrees, loads run away on rollers from about {FALL:g}")
    slope, cos = rise / length, math.cos(math.radians(angle))
    deep = (PROUD + FRAME[1]) / cos  # from the top of the belt straight down to the frame's underside
    if min(tops) - deep < 150:
        raise ValueError(f"its top at {min(tops):g} mm is too low: {min(tops) - deep:.0f} mm would be left under the frame, 150 is the least for legs")
    rollers = []
    if kind == "roller":
        widest = load[0] / 3
        if pitch is not None and pitch > widest + 1e-6:
            raise ValueError(f"rollers {pitch:g} mm apart leave fewer than three under a load {load[0]:g} mm long: {widest:.0f} mm at most")
        if (pitch or widest) < roller + 10:
            raise ValueError(f"a load {load[0]:g} mm long needs rollers {pitch or widest:.0f} mm apart, and they are {roller:g} mm thick: take thinner rollers or a belt")
        first = roller / 2 + 10
        n = math.ceil((long - 2 * first) / (pitch or widest) - 1e-9)
        rollers = [first + (long - 2 * first) * i / n for i in range(n + 1)]
    n = max(1, math.ceil((length - 2 * END) / support - 1e-9))
    legs = [{"x": x, "height": tops[0] + slope * x - deep} for x in (END + (length - 2 * END) * i / n for i in range(n + 1))]
    motor = None
    if drive != "none":
        x = END + LEG + MOTOR[0] / 2 + 100
        x = x if drive == "start" else length - x
        under = tops[0] + slope * x - deep - abs(slope) * MOTOR[0] / 2
        if under < MOTOR[2] + 100:
            raise ValueError(f"there is no room for the motor under it: {under:.0f} mm, {MOTOR[2] + 100:g} needed; put the top at {max(tops) + MOTOR[2] + 100 - under:.0f} mm, or say drive none")
        motor = {"x": x, "top": under, "size": MOTOR}
    return {"angle": angle, "long": long, "outer": width + 2 * FRAME[0], "rollers": rollers, "pitch": rollers[1] - rollers[0] if rollers else None, "legs": legs, "motor": motor, "deep": deep}
