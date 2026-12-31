"""Pallet racking from its sizes: blender/racking.py, pure numbers."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))

import racking  # noqa: E402

BLOCK = {"rows": ["single", "double", "single"], "bays": 10, "bay": 2700, "aisle": 2900, "levels": [1700, 3400, 5100], "pallet": (800, 1200, 1450)}


def made(**changes):
    return racking.layout(**{**BLOCK, **changes})


def test_a_block_with_two_aisles():
    r = made()
    assert r["length"] == 10 * 2700 + 11 * 100 and len(r["frames"]) == 4 * 11
    assert r["per_bay"] == 3 and r["places"] == 4 * 10 * 4 * 3  # four rows, ten bays, the floor and three levels
    assert r["rows"] == [(0, 1100), (4100, 5200), (5400, 6500), (9500, 10600)]  # 2900 between pallets that stand 50 mm out of the frames on either side
    assert r["aisles"] == [(1150, 4050), (6550, 9450)]
    assert r["frame_height"] == 5600 and r["flue"] == 100


def test_nothing_on_the_floor():
    assert made(floor=False)["places"] == 4 * 10 * 3 * 3


def test_a_tunnel_takes_its_places_and_beams_away():
    r = made(tunnels=[{"bay": 5, "height": 3200}])
    assert r["places"] == 480 - 4 * 2 * 3
    assert {(b["bay"], b["level"]) for b in r["beams"] if b["row"] == 1 and b["bay"] == 5} == {(5, 2), (5, 3)}


@pytest.mark.parametrize("truck, levels, fits", [("reach", [1700, 9100], 2), ("reach", [1700, 8900], 3), ("turret_man_up", [1700, 9100], 3), ("turret_man_down", [1700, 9100], 2)])
def test_high_levels_need_more_room_beside_a_pallet(truck, levels, fits):
    assert made(truck=truck, levels=levels)["per_bay"] == fits


@pytest.mark.parametrize("changes, says", [
    ({"levels": [1600, 3300]}, "level 1.*75"), ({"levels": [1700, 3340, 5000]}, "level 2.*75"), ({"levels": [1700, 3400, 5060]}, "level 3.*100"), ({"levels": [3400, 1700]}, "upwards"), ({"bay": 850}, "bay"),
    ({"per_bay": 4}, "4 pallets.*3"), ({"aisle": 1700}, "aisle.*1800"), ({"rows": ["triple"]}, "triple"), ({"rows": []}, "row"), ({"bays": 0}, "bay"), ({"back_gap": 90}, "back"),
    ({"pallet": (800, 1000, 1450)}, "1000.*frames"), ({"pallet": (800, 1400, 1450)}, "150"), ({"lift": 5200}, "200"), ({"levels": [1700, 14000]}, "13000"), ({"truck": "crane"}, "crane"),
    ({"tunnels": [{"bay": 11, "height": 3000}]}, "bay 11"), ({"tunnels": [{"bay": 5, "height": 5200}]}, "tunnel"), ({"tunnels": [{"bay": 5, "height": 3000}, {"bay": 5, "height": 3100}]}, "twice")])
def test_what_does_not_work_is_refused(changes, says):
    with pytest.raises(ValueError, match=says):
        made(**changes)


def test_a_turret_truck_may_work_in_a_narrow_aisle():
    assert made(truck="turret_man_up", aisle=1700)["aisles"][0] == (1150, 2850)


def test_beams_lie_between_the_frames_and_end_flush_with_them():
    r = made()
    b = r["beams"][0]
    assert (b["from"], b["to"]) == (100, 2800) and b["top"] == 1700
    f = r["frames"][0]
    assert f["at"] == (0, 0) and all(0 <= z <= r["frame_height"] for s in f["braces"] for z in (s[0][1], s[1][1]))
