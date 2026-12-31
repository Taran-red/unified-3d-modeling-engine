"""New drawings in DXF: written with a library, and read back without it."""
import copy
import io
import random
import sys
from pathlib import Path

import pytest
from ezdxf import recover

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sidecar"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import draftcheck  # noqa: E402
import draftnew  # noqa: E402
from draftfiles import random_job  # noqa: E402

from unified_3d_modeling_engine import draftjob  # noqa: E402

SEEDS = range(8)


def found(data, job):
    return [p for problems, _ in draftcheck.made(data, job).values() for p in problems]


@pytest.fixture(scope="module", params=SEEDS)
def drawn(request):
    job, problems = draftjob.prepare(random_job(request.param))
    assert problems == []
    return job, draftnew.write(job)


def test_a_drawing_holds_what_was_asked_for_and_opens_without_errors(drawn):
    job, data = drawn
    assert found(data, job) == []
    doc, auditor = recover.read(io.BytesIO(data))
    assert not auditor.has_errors and len(doc.modelspace()) == len(job["features"])
    assert doc.units == {"mm": 4, "cm": 5, "m": 6, "in": 1, "ft": 2}[job["units"]]


def _numbers(thing, path=()):
    """Every number and word in a feature that a drawing shows."""
    items = thing.items() if isinstance(thing, dict) else enumerate(thing) if isinstance(thing, list) else ()
    for k, v in items:
        if k in ("id", "op", "direction", "decimals", "description"):
            continue
        yield from _numbers(v, (*path, k)) if isinstance(v, (dict, list)) else [(*path, k)]


@pytest.mark.parametrize("seed", range(3))
def test_a_drawing_that_shows_something_else_is_found(drawn, seed):
    job, data = drawn
    rng = random.Random(seed)
    for part in ("features", "blocks", "layers"):
        for path in rng.sample(spots := list(_numbers(job[part])), min(12, len(spots))):
            other = copy.deepcopy(job)
            place = other[part]
            for k in path[:-1]:
                place = place[k]
            was = place[path[-1]]
            if path[-1] in ("layer", "block", "name", "tag", "linetype", "pattern", "lineweight_mm", "line_at") or path[-2:-1] == ("line_at",):
                continue
            place[path[-1]] = not was if isinstance(was, bool) else was + ("x" if isinstance(was, str) else 1)
            if path[-1] in ("rotate_deg", "from_deg", "to_deg") or was != place[path[-1]]:
                assert found(data, other), (path, was)


@pytest.mark.parametrize("change", ["layer", "drop", "twice", "order", "pattern", "align", "linetype", "lineweight", "units", "dimension", "attribute"])
def test_other_differences_are_found(change):
    job = random_job(3)
    data, other, f = draftnew.write(job), copy.deepcopy(job), None
    things = other["features"]
    first = lambda op: next(f for f in things if f["op"] == op)  # noqa: E731
    if change == "layer":
        f = things[2]
        f["layer"] = next(x["name"] for x in job["layers"] if x["name"] != f["layer"])
    elif change == "drop":
        things.pop(4)
    elif change == "twice":
        things.insert(3, dict(things[3], id="more"))
    elif change == "order":
        things[0], things[1] = things[1], things[0]
    elif change == "pattern":
        f = first("hatch")
        f["pattern"], f["scale"] = ("NET" if f.get("pattern") != "NET" else "BRICK"), 30
    elif change == "align":
        f = first("text")
        f["align"] = "right" if f["align"] != "right" else "left"
    elif change == "linetype":
        other["layers"][1]["linetype"] = "DOT" if job["layers"][1].get("linetype") != "DOT" else "CENTER"
    elif change == "lineweight":
        other["layers"][1]["lineweight_mm"] = 0.7
    elif change == "units":
        other["units"] = "m" if job["units"] != "m" else "mm"
    elif change == "dimension":
        f = first("dimension")
        f["line_at"] = [f["line_at"][0] + 7, f["line_at"][1] + 19]
    elif change == "attribute":
        next(f for f in things if f["op"] == "insert" and f["block"] == "Door 900").setdefault("attributes", {})["FIRE"] = "T30"
    assert found(data, other)


@pytest.mark.parametrize("seed", range(6))
def test_a_file_changed_after_it_was_written_is_found(drawn, seed):
    job, data = drawn
    rng, lines = random.Random(50 + seed), data.split(b"\n")
    shown = {b"LINE": range(10, 30), b"CIRCLE": range(8, 50), b"ARC": range(8, 60), b"LWPOLYLINE": range(8, 60), b"TEXT": range(1, 60), b"INSERT": range(2, 60), b"ATTRIB": range(1, 60), b"DIMENSION": range(10, 30)}
    start, kind, places = lines.index(b"BLOCKS"), None, []
    for i in range(start + 1, len(lines) - 1, 2):
        code, value = int(lines[i]), lines[i + 1].strip()
        kind = value if code == 0 else kind
        if value == b"OBJECTS":
            break
        if code in shown.get(kind, ()) and code not in (0, 5, 7, 30, 31, 38, 39, 100) and kind in shown:
            places.append(i + 1)
    names = {b"*Paper_Space", b"_CLOSEDFILLED"}
    for i in rng.sample(places, 12):
        value = lines[i].strip()
        if value in names:
            continue
        try:
            other = str(float(value) + 1).encode()
        except ValueError:
            other = value + b"x"
        broken = b"\n".join([*lines[:i], other, *lines[i + 1:]])
        assert found(broken, job), (lines[i - 1], value)


@pytest.mark.parametrize("way, a, b, at, number, turn", [
    ("horizontal", [4000, 0], [0, 0], [0, 500], (2000, 585), 0), ("horizontal", [0, 0], [4000, 700], [9, -500], (2000, -415), 0), ("vertical", [0, 4000], [0, 0], [500, 0], (415, 2000), 90),
    ("aligned", [4000, 0], [0, 0], [0, 500], (2000, 585), 0), ("aligned", [0, 0], [0, -4000], [500, 9], (415, -2000), 90), ("aligned", [0, 0], [-3000, 3000], [500, 500], (-939.896, 2060.104), -45)])
def test_a_dimension_reads_the_same_whichever_end_comes_first(way, a, b, at, number, turn):
    for p, q in ((a, b), (b, a)):
        job = {"units": "mm", "layers": [], "features": [{"id": "d", "op": "dimension", "layer": "0", "from": p, "to": q, "line_at": at, "direction": way, "text_height": 100}]}
        data = draftnew.write(job)
        assert found(data, job) == []
        doc, _ = recover.read(io.BytesIO(data))
        text = doc.modelspace()[0].get_geometry_block().query("MTEXT").first
        assert tuple(text.dxf.insert)[:2] == pytest.approx(number, abs=0.01) and text.get_rotation() == pytest.approx(turn)  # above its line, and read from below or from the right


def test_a_dimension_has_one_colour_and_dashes_show_on_paper():
    job = {"units": "mm", "layers": [{"name": "Sizes", "color": 1}, {"name": "Axes", "linetype": "CENTER"}], "features": [
        {"id": "a", "op": "line", "layer": "Axes", "from": [0, 0], "to": [36000, 0]},
        {"id": "d", "op": "dimension", "layer": "Sizes", "from": [0, 0], "to": [36000, 0], "line_at": [0, -900], "direction": "horizontal", "text_height": 300}]}
    doc, _ = recover.read(io.BytesIO(draftnew.write(job)))
    assert {e.dxf.layer for e in doc.modelspace()[1].get_geometry_block()} == {"Sizes", "Defpoints"}
    step = doc.linetypes.get("CENTER").pattern_tags.tags[2].value * doc.header["$LTSCALE"]  # of the drawing, 36 m on 400 mm of paper
    assert 5 < step / 90 < 40
