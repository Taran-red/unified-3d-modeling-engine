"""The verifier's own measuring of a conveyor: it takes the finished mesh apart into its pieces and looks among them for frames, rollers or belt, legs and motor, from the job's
sizes alone. Plain numpy; shares no code with conveyors.py. x runs along it on plan, y across it to the left from its middle, z up from the floor, all in mm."""
import numpy as np

STEEP = {"smooth": 16, "rough": 30, "cleated": 45}


def pieces(verts, faces):
    """Which piece each corner belongs to: corners joined by faces are one piece."""
    label = np.arange(len(verts))
    while True:
        low = label[faces].min(1)
        new = label.copy()
        for k in range(3):
            np.minimum.at(new, faces[:, k], low)
        new = new[new]
        if (new == label).all():
            return label
        label = new


def above(verts, faces, lo, hi):
    """What a plan has to outline of it between two heights, as [(verts, faces)] flat just over the lower one: the hull of everything there. Empty without any."""
    tri, points = np.asarray(verts, float)[np.asarray(faces, int)], []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        p, q = tri[:, a], tri[:, b]
        points.append(p[(p[:, 2] > lo) & (p[:, 2] < hi)][:, :2])
        for z in (lo, hi):
            over = (p[:, 2] - z) * (q[:, 2] - z) < 0
            t = (z - p[over, 2]) / (q[over, 2] - p[over, 2])
            points.append((p[over] + (q[over] - p[over]) * t[:, None])[:, :2])
    points = sorted({(round(x, 2), round(y, 2)) for x, y in np.concatenate(points)})
    if len(points) < 3:
        return []
    ring = []
    for way in (points, points[::-1]):  # the lower side, then the upper one, each turning left all the way
        side = []
        for p in way:
            while len(side) > 1 and (side[-1][0] - side[-2][0]) * (p[1] - side[-2][1]) - (side[-1][1] - side[-2][1]) * (p[0] - side[-2][0]) <= 0:
                side.pop()
            side.append(p)
        ring += side[:-1]
    return [(np.array([(*p, lo + 1.0) for p in ring]), np.array([(0, i, i + 1) for i in range(1, len(ring) - 1)]))]


def measure(verts, faces, want):
    """want: kind, length, tops (start, end), width, load (long, wide, high), surface, support, roller, drive. {"angle_deg", "rollers", "pitch_mm", "legs", "problems"}."""
    verts, faces, said = np.asarray(verts, float), np.asarray(faces, int), []
    label = pieces(verts, faces)
    used = np.unique(label[faces[:, 0]])
    rise = want["tops"][1] - want["tops"][0]
    tilt = np.arctan2(rise, want["length"])
    c, s = np.cos(tilt), np.sin(tilt)
    turned = (verts - [0, 0, want["tops"][0]]) @ np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])  # along the slope, across, away from it
    box = {i: (turned[label == i].min(0), turned[label == i].max(0)) for i in used}
    flat = {i: (verts[label == i].min(0), verts[label == i].max(0)) for i in used}
    size = {i: b - a for i, (a, b) in box.items()}
    left, long = set(used.tolist()), want["length"] / c

    # frames: the longest two pieces narrower than a hand
    frames = sorted((i for i in left if size[i][1] < 60), key=lambda i: -size[i][0])[:2]
    if len(frames) < 2 or min(size[i][0] for i in frames) < long / 2:
        return {"problems": ["it has no two frames along its sides"], "legs": 0, "rollers": 0, "pitch_mm": None, "angle_deg": None}
    left -= set(frames)
    a, b = (np.min([box[i][0] for i in frames], 0), np.max([box[i][1] for i in frames], 0))
    line = verts[label == frames[0]]
    ends = [line[np.abs(line[:, 0] - x) < 60][:, 2].max() for x in (line[:, 0].min(), line[:, 0].max())]
    real = float(np.degrees(np.arctan2(ends[1] - ends[0], np.ptp(line[:, 0]) - 0)))
    if max(size[i][2] for i in frames) > 130 or abs(real - np.degrees(tilt)) > 0.5:
        said.append(f"it climbs {real:.1f} degrees, expected {np.degrees(tilt):.1f}")
    if abs(a[0]) > 2 or abs(b[0] - long) > 2:
        said.append(f"it is {b[0] - a[0]:.0f} mm long from {a[0]:.0f} mm on, expected {long:.0f} from 0")
    inner = max(box[i][0][1] for i in frames) - min(box[i][1][1] for i in frames)
    if abs(inner - want["width"]) > 2 or abs(a[1] + b[1]) > 2:
        said.append(f"there are {inner:.0f} mm between its frames, expected {want['width']:.0f}, in the middle")

    # what carries the load: rollers all alike, or one belt; both end at the height the job asks for
    wide = [i for i in left if size[i][1] > 0.9 * want["width"] - 25 and box[i][1][2] > -40]
    pitch, rows = None, []
    if want["kind"] == "roller":
        rows = sorted((i for i in wide if size[i][0] < 130), key=lambda i: box[i][0][0])
        if len(rows) < 3:
            said.append(f"it has {len(rows)} rollers")
        else:
            at = np.array([(box[i][0][0] + box[i][1][0]) / 2 for i in rows])
            pitch = float(np.diff(at).max())
            open_ = max((at[3:] - at[:-3]).max() if len(at) > 3 else 0.0, 0.0)
            if open_ > want["load"][0] + 1:
                said.append(f"a load {want['load'][0]:.0f} mm long lies on two rollers somewhere: they are up to {pitch:.0f} mm apart")
            if at[0] > want["load"][0] / 3 or long - at[-1] > want["load"][0] / 3:
                said.append("no roller is near one of its ends")
            off = max((abs(box[i][1][2]) for i in rows))
            if off > 1.5:
                said.append(f"a roller's top is {off:.0f} mm off the height asked for")
            if any(abs(size[i][k] - want["roller"]) > 1.5 for i in rows for k in (0, 2)):
                said.append(f"its rollers aren't {want['roller']:.0f} mm thick")
        if any(size[i][0] > long / 2 for i in wide):
            said.append("it has a belt, rollers were asked for")
    else:
        belts = [i for i in wide if size[i][0] > long - 5]
        if len(belts) != 1:
            said.append(f"it has {'no belt' if not belts else f'{len(belts)} belts'} from end to end")
        elif abs(box[belts[0]][1][2]) > 1.5:
            said.append(f"the belt lies {box[belts[0]][1][2]:.0f} mm off the height asked for")
        rows = wide
    left -= set(wide)
    if abs(b[2] + 10) > 1.5:
        said.append(f"the frame's top is {-b[2]:.0f} mm below the load, expected 10; it stands {abs(b[2] + 10):.0f} mm off its height")

    # legs: posts under both frames, from their foot plates to the frame
    posts = {-1: [], 1: []}
    for i in sorted(left):
        lo, hi = flat[i]
        x, y = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        if hi[0] - lo[0] < 60 and hi[1] - lo[1] < 60 and hi[2] - lo[2] > 60 and abs(abs(y) - want["width"] / 2 - 20) < 12:
            under = want["tops"][0] + x * np.tan(tilt) - 130 / c
            posts[1 if y > 0 else -1].append(x)
            left.discard(i)
            if lo[2] > 12:
                said.append(f"the leg at {x:.0f} mm ends {lo[2]:.0f} mm above the floor")
            if not -1 <= under - hi[2] <= 60 * abs(np.tan(tilt)) + 2:
                said.append(f"the leg at {x:.0f} mm ends {under - hi[2]:.0f} mm below the frame")
    for side, at in posts.items():
        at = np.sort(at)
        if len(at) < 2 or np.diff(at).max() > want["support"] + 1 or at[0] > 260 or want["length"] - at[-1] > 260:
            said.append(f"its legs on the {'left' if side > 0 else 'right'} are up to {np.diff(at).max() if len(at) > 1 else want['length']:.0f} mm apart, {want['support']:.0f} at most, one near each end")
    if len(posts[1]) != len(posts[-1]):
        said.append(f"it has {len(posts[1])} legs on the left and {len(posts[-1])} on the right")
    if verts[np.unique(faces)][:, 2].min() < -1:
        said.append("it reaches into the floor")
    boxes = [i for i in left if min(flat[i][1] - flat[i][0]) > 150]
    middle = [(flat[i][0][0] + flat[i][1][0]) / 2 for i in boxes]
    if want["drive"] == "none" and boxes:
        said.append("it has a motor, none was asked for")
    elif want["drive"] != "none" and (len(boxes) != 1 or not (middle[0] < 900 if want["drive"] == "start" else middle[0] > want["length"] - 900)):
        said.append(f"there is no motor at its {want['drive']}")
    if want["kind"] == "belt" and abs(real) > STEEP[want["surface"]] + 0.1:
        said.append(f"it climbs {abs(real):.1f} degrees, loads stay on a {want['surface']} belt up to {STEEP[want['surface']]}")
    return {"angle_deg": round(real, 1), "rollers": len(rows) if want["kind"] == "roller" else 0, "pitch_mm": round(pitch, 1) if pitch else None, "legs": len(posts[1]) + len(posts[-1]), "problems": said}
