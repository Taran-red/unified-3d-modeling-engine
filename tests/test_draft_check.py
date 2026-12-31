"""The check of a changed DXF: the same changes made with a library have to give the same drawing, and what nobody asked for must be as it was."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sidecar"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import draftcheck  # noqa: E402
import dxfedit  # noqa: E402
from draftfiles import VERSIONS, base, random_edits  # noqa: E402

LAYERS = [{"name": "New", "color": 1}]


def job(*features, layers=LAYERS):
    return {"layers": list(layers), "features": [{"id": f"f{i}", **f} for i, f in enumerate(features)]}


def found(was, now, j):
    return [p for problems, _ in draftcheck.changes(was, now, j).values() for p in problems]


def everything(h):
    """One job with every kind of change that all versions know."""
    return job({"op": "move", "select": {"handle": h["wall"]}, "by": [10, 20], "expect": 1}, {"op": "copy", "select": {"block": "Door 900"}, "by": [0, 7000], "times": 2, "expect": 2},
               {"op": "rotate", "select": {"handle": h["bend"]}, "about": [0, 0], "angle_deg": 33, "expect": 1}, {"op": "delete", "select": {"type": "POINT"}, "expect": 1},
               {"op": "change_layer", "select": {"handle": h["column"]}, "layer": "New", "expect": 1}, {"op": "replace_text", "select": {"text": "Work*"}, "find": "Work", "replace": "Paint ", "expect": 1},
               {"op": "set_attribute", "select": {"block": "Title", "space": "paper"}, "tag": "REV", "value": "B", "expect": 1}, {"op": "rename_layer", "from": "Sizes", "to": "Maße"},
               {"op": "move", "select": {"type": "DIMENSION"}, "by": [0, -100], "expect": 1}, {"op": "insert", "layer": "Doors", "block": "Door 900", "at": [100, 200], "rotate_deg": 30, "scale": 2, "attributes": {"NUMBER": "D9"}},
               {"op": "line", "layer": "New", "from": [1, 2], "to": [3, 4]}, {"op": "text", "layer": "New", "at": [9, 9], "text": "Größe 5 %", "height": 3, "align": "right", "rotate_deg": 45},
               {"op": "polyline", "layer": "New", "points": [[0, 0, 1], [10, 0], [10, 10]], "closed": True}, {"op": "arc", "layer": "New", "center": [0, 0], "radius": 5, "from_deg": 300, "to_deg": 40})


@pytest.fixture(scope="module", params=[(v, r) for v in VERSIONS for r in (False, True)], ids=lambda p: f"{p[0]}-{'rough' if p[1] else 'plain'}")
def done(request):
    was, h = base(*request.param)
    j = everything(h)
    return was, dxfedit.apply(was, j)[0], j, h


def test_a_job_well_done_has_no_problems(done):
    was, now, j, _ = done
    assert found(was, now, j) == []


def without(j, k):
    return {**j, "features": j["features"][:k] + j["features"][k + 1:]}


@pytest.mark.parametrize("k", range(14))
def test_a_change_left_out_is_found_and_so_is_one_nobody_asked_for(done, k):
    was, now, j, _ = done
    less = dxfedit.apply(was, without(j, k))[0]
    assert found(was, less, j) and found(was, now, without(j, k))


def test_a_missing_and_a_changed_layer_are_found(done):
    was, now, j, _ = done
    assert found(was, dxfedit.apply(was, {**j, "layers": [{"name": "New", "color": 2}]})[0], j)
    assert found(was, dxfedit.apply(was, {**j, "layers": [*LAYERS, {"name": "More"}]})[0], j)


@pytest.mark.parametrize("seed", range(6))
def test_any_other_line_of_the_file_that_changes_is_found(done, seed):
    was, now, j, _ = done
    rng, lines = random.Random(seed), now.split(b"\n")
    for _ in range(12):
        k = rng.randrange(len(lines) // 2) * 2 + 1
        value = lines[k].rstrip(b"\r")
        if lines[k - 1].strip() == b"999" or b"$HANDSEED" in lines[max(0, k - 2)]:
            continue
        try:
            other = str(float(value) + 1).encode() if b"." in value else str(int(value) + 1).encode()
        except ValueError:
            other = value + b"x"
        broken = b"\n".join([*lines[:k], other + lines[k][len(value):], *lines[k + 1:]])
        assert found(was, broken, j), (k, lines[k - 1], value)


@pytest.mark.parametrize("seed", range(6))
def test_any_record_taken_out_or_put_in_twice_is_found(done, seed):
    was, now, j, _ = done
    rng = random.Random(100 + seed)
    pairs = now.split(b"\n")
    starts = [i for i in range(0, len(pairs) - 1, 2) if pairs[i].strip() == b"0"]
    for _ in range(4):
        n = rng.randrange(len(starts) - 1)
        a, b = starts[n], starts[n + 1]
        assert found(was, b"\n".join(pairs[:a] + pairs[b:]), j), pairs[a:b][:6]
        assert found(was, b"\n".join(pairs[:b] + pairs[a:]), j), pairs[a:b][:6]


def test_a_wrong_count_is_found(done):
    was, now, j, h = done
    j = job({"op": "move", "select": {"handle": h["wall"]}, "by": [10, 20], "expect": 2})
    assert any("finds 1" in p for p in found(was, now, j))


@pytest.mark.parametrize("rough", [False, True])
def test_the_things_only_newer_files_have(rough):
    was, h = base("R2010", rough)
    turn = {"op": "rotate", "about": [500, 500], "angle_deg": 37, "expect": 1}
    j = job(*({**turn, "select": {"handle": h[n]}} for n in ("room", "mirrored", "hatch", "edges", "oval", "curve", "note", "old", "patch", "door2")),
            {"op": "copy", "select": {"type": "HATCH"}, "by": [0, 100], "expect": 2}, {"op": "move", "select": {"type": "LEADER"}, "by": [5, 5], "expect": 1},
            {"op": "delete", "select": {"handle": h["outline"]}, "expect": 1}, {"op": "replace_text", "select": {"type": "MTEXT"}, "find": "north", "replace": "south {1}", "expect": 1},
            {"op": "hatch", "layer": "New", "points": [[0, 0], [10, 0], [10, 10]]})
    now = dxfedit.apply(was, j)[0]
    assert found(was, now, j) == []
    for k in range(len(j["features"])):
        assert found(was, dxfedit.apply(was, without(j, k))[0], j), k


DOOR = {"block": "Door 900", "window": [900, 6900, 1100, 7100]}  # the copy of the first door


@pytest.mark.parametrize("rough", [False, True])
@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("change, wrong", [
    ({"op": "set_attribute", "tag": "NUMBER", "value": "D3"}, {"value": "D4"}), ({"op": "move", "by": [500, 0]}, {"by": [501, 0]}), ({"op": "rotate", "about": [0, 0], "angle_deg": 30}, {"angle_deg": 31}),
    ({"op": "change_layer", "layer": "New"}, {"layer": "Text"}), ({"op": "copy", "by": [0, 900]}, {"by": [0, 901]}), ({"op": "delete"}, None)])
def test_a_copy_can_be_changed_in_the_same_job(version, rough, change, wrong):
    was, h = base(version, rough)
    asked = lambda *more: job({"op": "copy", "select": {"handle": h["door"]}, "by": [0, 7000], "expect": 1}, *({**m, "select": DOOR, "expect": 1} for m in more))  # noqa: E731
    now = dxfedit.apply(was, asked(change))[0]
    assert found(was, now, asked(change)) == []
    other = asked({**change, **wrong}) if wrong else asked()
    assert found(was, now, other) and found(was, dxfedit.apply(was, other)[0], asked(change))


@pytest.mark.parametrize("seed", range(12))
def test_random_changes_one_after_another(seed):
    was, j, now = random_edits(seed, VERSIONS[seed % len(VERSIONS)], bool(seed // len(VERSIONS) % 2))
    assert len(j["features"]) > 3 and found(was, now, j) == []
    k = seed % len(j["features"])
    try:
        less = dxfedit.apply(was, without(j, k))[0]
    except dxfedit.EditError:  # a later change was to what this one made
        return
    if less != now:
        assert found(was, less, j)


@pytest.mark.parametrize("version", VERSIONS)
def test_another_value_than_asked_for_is_found_beside_other_changes(version):
    was, h = base(version)
    asked = lambda value: job({"op": "copy", "select": {"handle": h["column"]}, "by": [0, 7000], "expect": 1}, {"op": "set_attribute", "select": {"block": "Door 900"}, "tag": "NUMBER", "value": value, "expect": 2},  # noqa: E731
                              {"op": "line", "layer": "New", "from": [0, 0], "to": [9, 9]})
    assert found(was, dxfedit.apply(was, asked("D7"))[0], asked("D7")) == []
    assert found(was, dxfedit.apply(was, asked("D8"))[0], asked("D7"))


@pytest.mark.parametrize("version", VERSIONS)
def test_a_copy_of_a_changed_copy_is_right(version):
    was, h = base(version)
    j = job({"op": "copy", "select": {"handle": h["door"]}, "by": [0, 7000], "expect": 1}, {"op": "set_attribute", "select": DOOR, "tag": "NUMBER", "value": "D3", "expect": 1}, {"op": "copy", "select": DOOR, "by": [0, 900], "expect": 1})
    assert found(was, dxfedit.apply(was, j)[0], j) == []
