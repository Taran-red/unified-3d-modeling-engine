"""Welded frames made and measured: the maker gets one job, the checker another, so whatever differs between them has to be found."""
import copy
import csv
import json
import math
import random
import re
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "sidecar"), str(Path(__file__).resolve().parent)]

import check_frame  # noqa: E402
import make_frame  # noqa: E402
from test_frames import TUBE, bar, job, ready, ring  # noqa: E402
from unified_3d_modeling_engine import framejob  # noqa: E402

FOOT = {"name": "Foot", "thickness_mm": 8, "at_mm": [0, 0, -25], "faces": "z-", "along": "x+", "outline_mm": [[-25, -25], [75, -25], [75, 45], [-25, 45]],
        "holes": [{"at_mm": [40, 10], "diameter_mm": 11}]}


def table():
    """A mitred ring with a post against it, a sloping brace, and a foot plate."""
    return job(ring() + [bar("Post", (475, 0, 0), (475, 0, 700), {"against": "Front"}), bar("Brace", (475, 0, 500), (75, 0, 0), {"against": "Post"}, {"against": "Front"}, "small")],
               {"tube": TUBE, "small": {"shape": "box", "width_mm": 30, "depth_mm": 30, "wall_mm": 2}}, plates=[FOOT])


def made(asked, folder):
    folder.mkdir(exist_ok=True)
    out, problems = framejob.prepare(asked)
    assert problems == []
    (folder / "job.json").write_text(json.dumps(out, sort_keys=True), encoding="utf-8")  # as the supervisor stores it
    assert make_frame.main(folder) == 0, (folder / "native.json").read_text(encoding="utf-8")
    return out


def wrong(folder, asked):
    out, _ = check_frame.check(framejob.prepare(asked)[0], folder)
    return {k: c["problems"] for k, c in out["checks"].items() if not c["ok"]}, out


@pytest.fixture(scope="module")
def good(tmp_path_factory):
    folder = tmp_path_factory.mktemp("frame")
    made(table(), folder)
    return folder


def test_a_good_frame_passes_and_is_measured(good):
    said, out = wrong(good, table())
    assert said == {}
    assert out["measured"]["size_mm"] == pytest.approx([1000, 620, 733], abs=0.01)  # the foot plate reaches 20 mm past the ring: seen from below its y runs the other way
    assert out["measured"]["items"] == 7


def test_the_cut_list_is_measured(good):
    _, rows = check_frame.check(framejob.prepare(table())[0], good)
    check_frame.write_list(rows, good / "cutlist.csv")
    got = list(csv.DictReader(open(good / "cutlist.csv", encoding="utf-8")))
    assert [(r["Mark"], r["Qty"], r["Length mm"], r["Start cut deg"], r["End cut deg"]) for r in got[:3]] == [("1", "2", "1000.0", "45.0", "45.0"), ("2", "2", "600.0", "45.0", "45.0"), ("3", "1", "675.0", "0.0", "0.0")]
    assert float(got[2]["Each kg"]) == pytest.approx(4.245 * 0.675, rel=1e-3)
    assert got[0]["Items"] == "Front, Back"


@pytest.mark.parametrize("profile", ["IPE100", {"shape": "angle", "width_mm": 50, "depth_mm": 40, "wall_mm": 5}, {"shape": "pipe", "diameter_mm": 48.3, "wall_mm": 3.2},
                                     {"shape": "circle", "diameter_mm": 20}, {"shape": "rectangle", "width_mm": 60, "depth_mm": 8}, {**TUBE, "corner_mm": 0}])
def test_every_kind_of_profile_is_made_as_asked(profile, tmp_path):
    asked = job([bar("A", (0, 0, 0), (400, 0, 0), end={"mitre": "B"}), bar("B", (400, 0, 0), (400, 300, 0), {"mitre": "A"})], {"tube": profile})
    made(asked, tmp_path)
    assert wrong(tmp_path, asked)[0] == {}


def change(way):
    asked = copy.deepcopy(table())
    way(asked, {m["name"]: m for m in asked["members"]})
    return asked


FAULTS = {
    "a wall too thick": lambda j, m: j["profiles"]["tube"].update(wall_mm=3.2),
    "a corner too round": lambda j, m: j["profiles"]["tube"].update(corner_mm=8),
    "a tube too wide": lambda j, m: j["profiles"]["small"].update(width_mm=30.2),
    "a post too short": lambda j, m: m["Post"].update(to_mm=[475, 0, 699.8]),
    "a post beside its place": lambda j, m: m["Post"].update(from_mm=[475.2, 0, 0], to_mm=[475.2, 0, 700]),
    "a brace at another angle": lambda j, m: m["Brace"].update(from_mm=[475, 0, 501]),
    "a brace turned about itself": lambda j, m: m["Brace"].update(turn_deg=1),
    "a square cut for a sloping one": lambda j, m: m["Brace"].update(end="square"),
    "a foot too thin": lambda j, m: j["plates"][0].update(thickness_mm=7.8),
    "a foot upside down": lambda j, m: j["plates"][0].update(faces="z+", at_mm=[0, 0, -33]),
    "a hole beside its place": lambda j, m: j["plates"][0]["holes"][0].update(at_mm=[40.2, 10]),
    "a hole too large": lambda j, m: j["plates"][0]["holes"][0].update(diameter_mm=11.2),
    "no hole": lambda j, m: j["plates"][0].update(holes=[]),
    "an outline with another corner": lambda j, m: j["plates"][0]["outline_mm"].__setitem__(2, [75, 44.8]),
    "a bar by another name": lambda j, m: m["Brace"].update(name="Strut"),
    "a plate left out": lambda j, m: j.pop("plates"),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_a_fault_is_found(fault, tmp_path):
    made(change(FAULTS[fault]), tmp_path)
    assert wrong(tmp_path, table())[0], fault


def test_bars_through_each_other_are_found(tmp_path):
    asked = job([bar("A", (0, 0, 0), (400, 0, 0)), bar("B", (200, 0, 0), (200, 0, 300))])
    made(asked, tmp_path)
    assert "go through each other" in wrong(tmp_path, asked)[0]["clashes"][0]


def test_a_bar_that_touches_nothing_is_found(tmp_path):
    asked = job([bar("A", (0, 0, 0), (400, 0, 0)), bar("B", (0, 50, 0), (400, 50, 0)), bar("C", (0, 101, 0), (400, 101, 0))])
    made(asked, tmp_path)
    assert wrong(tmp_path, asked)[0] == {"joined": ["C isn't joined to the rest of the frame"]}


def test_a_cut_that_misses_the_other_bar_is_found(tmp_path):
    """A wide bar on a narrow one: only a part of its end has something to be welded to, and that is said."""
    asked = job([bar("A", (0, 0, 0), (400, 0, 0), profile="thin"), bar("B", (200, 0, 0), (200, 0, 300), {"against": "A"})], {"tube": TUBE, "thin": {**TUBE, "width_mm": 20, "wall_mm": 2}})
    made(asked, tmp_path)
    said, out = wrong(tmp_path, asked)
    assert said == {} and "B: only" in out["checks"]["joined"]["warnings"][0]


def test_a_leg_under_a_mitred_corner_stands_on_both_bars(tmp_path):
    """Each bar of the corner covers half of the leg: that is a whole seat, nothing to warn about."""
    asked = job(ring() + [bar("Leg", (0, 0, -400), (0, 0, 0), end={"against": "Front"})])
    made(asked, tmp_path)
    said, out = wrong(tmp_path, asked)
    assert said == {} and "warnings" not in out["checks"]["joined"]


def drawn(folder):
    asked = table()
    asked["outputs"]["drawing"] = True
    return made(asked, folder), folder / "drawing-assembly.svg"


def sheet_problems(folder):
    job_ = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    return check_frame.numbered(job_, (folder / "drawing-assembly.svg").read_text(encoding="utf-8"))


def test_the_numbers_on_the_drawing_are_the_marks_of_the_cut_list(tmp_path):
    """The stored job has its names in alphabetical order; the drawing once took its numbers from that, and the workshop would have welded a brace where the cut list says rail."""
    out, svg = drawn(tmp_path)
    assert sheet_problems(tmp_path) == []
    rows = dict(re.findall(r'<text data-col="pos"[^>]*>(\d+)</text>.*?<text data-col="part"[^>]*>([^<]*)</text>', svg.read_text(encoding="utf-8")))
    assert rows == {p["mark"]: p["part"] for p in out["pieces"]}


def test_a_drawing_with_other_numbers_is_found(tmp_path):
    out, svg = drawn(tmp_path)
    one, two = out["pieces"][0]["part"], out["pieces"][2]["part"]
    text = svg.read_text(encoding="utf-8")
    svg.write_text(text.replace(f">{one}<", ">@<").replace(f">{two}<", f">{one}<").replace(">@<", f">{two}<"), encoding="utf-8")
    assert len(sheet_problems(tmp_path)) == 2


def random_job(seed):
    """A long bar with arms on it: any profile, side, slope and turn; some carry a mitred corner, some a plate at the tip. Far enough apart never to touch each other."""
    r = random.Random(seed)

    def size(lo, hi):
        return round(r.uniform(lo, hi), 1)

    def profile(host=False):
        kind = r.choice(["box", "box", "rectangle", "angle"] + ([] if host else ["pipe", "circle", "i", "IPE80"]))
        if kind == "IPE80":
            return kind
        if kind in ("pipe", "circle"):
            return {"shape": kind, "diameter_mm": size(15, 60), **({"wall_mm": size(1.5, 5)} if kind == "pipe" else {})}
        if kind == "i":
            return {"shape": "i", "width_mm": size(40, 60), "depth_mm": size(60, 90), "web_mm": size(4, 6), "flange_mm": size(5, 8), "radius_mm": r.choice([0, 5])}
        if kind == "rectangle":
            return {"shape": kind, "width_mm": size(30, 80), "depth_mm": size(8, 30)}
        return {"shape": kind, "width_mm": size(35, 80), "depth_mm": size(35, 80), "wall_mm": size(2, 8)}
    profiles, members, plates, n = {"host": profile(True)}, [], [], r.randint(2, 5)
    tilt = [r.uniform(-1, 1) for _ in range(3)] if r.random() < 0.5 else [1, 0, 0]
    unit = [v / math.hypot(*tilt) for v in tilt]
    members.append(bar("Spine", [0, 0, 0], [round(700 * n * v, 3) for v in unit], profile="host", turn_deg=r.choice([0, 0, 90, size(0, 360)])))
    for i in range(n):
        profiles[f"p{i}"] = profile()
        at = [round(v * 700 * (i + 0.5), 3) for v in unit]
        way = [r.uniform(-1, 1) for _ in range(3)] if r.random() < 0.6 else r.choice([[0, 1, 0], [0, 0, 1], [0, -1, 0]])
        long = r.uniform(180, 260) / math.hypot(*way)
        tip = [round(a + long * w, 3) for a, w in zip(at, way)]
        level = unit[2] == 0 and way[2] == 0  # both flat on the ground: a mitred corner is possible
        arm = bar(f"Arm {i}", at, tip, {"against": "Spine"}, profile=f"p{i}", turn_deg=0 if level else r.choice([0, size(-180, 180)]))
        members.append(arm)
        if level and r.random() < 0.8:
            a = math.atan2(way[1], way[0]) + math.radians(r.choice([-1, 1]) * r.uniform(20, 150))
            arm["end"] = {"mitre": f"Corner {i}"}
            members.append(bar(f"Corner {i}", tip, [round(tip[0] + 150 * math.cos(a), 3), round(tip[1] + 150 * math.sin(a), 3), tip[2]], {"mitre": f"Arm {i}"}, profile=f"p{i}"))
        elif r.random() < 0.5 and abs(sum(a * b for a, b in zip(way, unit))) < 0.5 * math.hypot(*way):  # not so close to the spine that the plate would reach it
            w = [v / math.hypot(*way) for v in way]
            x = [-w[1], w[0], 0] if abs(w[2]) < 0.9 else [1, 0, -w[0] / w[2]]
            plates.append({"name": f"Plate {i}", "thickness_mm": size(3, 12), "at_mm": tip, "faces": w, "along": x, "outline_mm": [[-60, -60], [size(50, 90), -60], [size(50, 90), size(50, 80)], [-60, 70]],
                           "holes": [{"at_mm": [size(-40, 20), size(-40, 20)], "diameter_mm": size(5, 18)}]})
    return job(members, profiles, **({"plates": plates} if plates else {}))


@pytest.mark.parametrize("seed", range(8))
def test_frames_nobody_looked_at(seed, tmp_path):
    asked = random_job(seed)
    if framejob.prepare(asked)[1]:
        pytest.skip("refused: " + framejob.prepare(asked)[1][0])
    made(asked, tmp_path)
    assert wrong(tmp_path, asked)[0] == {}
