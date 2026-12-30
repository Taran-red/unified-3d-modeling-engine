"""Pumps and equipment from simple shapes as plain numbers (blender/machines.py): where the solids and nozzles are, and what is refused."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender"))
import machines as mc  # noqa: E402

PUMP = {"suction": "DN100", "discharge": "DN80", "shaft": 400, "suction_face": 250, "discharge_face": 350, "base": (1400, 550, 120), "motor": (320, 480)}


def pump(**more):
    return mc.pump(**{**PUMP, **more})


def nozzle(r, name):
    return next(n for n in r["nozzles"] if n["name"] == name)


def test_a_pump_has_its_nozzles_where_the_data_sheet_says():
    r = pump()
    s, d = nozzle(r, "Suction"), nozzle(r, "Discharge")
    assert s["face"].tolist() == [-250, 0, 400] and s["facing"].tolist() == [-1, 0, 0] and s["size"]["dn"] == 100
    assert d["face"].tolist() == [0, 0, 750] and d["facing"].tolist() == [0, 0, 1] and d["size"]["dn"] == 80


def test_a_pump_stands_on_its_base_with_the_motor_on_the_shaft_line():
    r = pump()
    base, motor = (next(s for s in r["solids"] if s["part"] == p) for p in ("base", "motor"))
    assert (base["hi"] - base["lo"]).tolist() == [1400, 550, 120] and base["lo"][2] == 0
    assert motor["start"][1:].tolist() == [0, 400] and motor["ends"] == (320, 320) and motor["end"][0] - motor["start"][0] == 480
    assert motor["end"][0] <= base["hi"][0] + 1e-9


def test_everything_of_a_pump_is_joined():
    r = pump()
    assert mc.loose(r["solids"]) == []


@pytest.mark.parametrize("change, says", [
    ({"shaft": 200}, "motor"), ({"base": (700, 550, 120)}, "base"), ({"discharge_face": 100}, "discharge"), ({"suction_face": 60}, "suction"), ({"casing": 700}, "casing")])
def test_a_pump_that_does_not_fit_together_is_refused(change, says):
    with pytest.raises(ValueError, match=says):
        pump(**change)


def test_a_relief_valve_of_an_orifice_letter_has_the_published_sizes():
    r = mc.relief(orifice="H")
    i, o = nozzle(r, "Inlet"), nozzle(r, "Outlet")
    assert i["face"].tolist() == [0, 0, 0] and i["facing"].tolist() == [0, 0, -1] and i["size"]["dn"] == 40 and i["standard"] == "CLASS150"
    assert o["face"].tolist() == [124, 0, 130] and o["facing"].tolist() == [1, 0, 0] and o["size"]["dn"] == 80 and o["standard"] == "CLASS150"
    assert max(s["end"][2] for s in r["solids"]) == 521


@pytest.mark.parametrize("letter", "DEFGHJKLMNP")
@pytest.mark.parametrize("inlet_flange", ["CLASS150", "CLASS300"])
def test_every_orifice_letter_can_be_built_in_one_piece(letter, inlet_flange):
    r = mc.relief(orifice=letter, inlet_flange=inlet_flange)
    assert mc.loose(r["solids"]) == [] and nozzle(r, "Inlet")["standard"] == inlet_flange


def test_a_relief_valve_from_its_data_sheet():
    r = mc.relief(inlet="DN50", outlet="DN80", centre=150, outlet_face=160, height=600, inlet_flange="PN40", outlet_flange="PN16")
    assert nozzle(r, "Outlet")["face"].tolist() == [160, 0, 150] and [n["standard"] for n in r["nozzles"]] == ["PN40", "PN16"]


@pytest.mark.parametrize("asked, says", [
    ({"orifice": "H", "inlet_flange": "PN16"}, "CLASS"), ({"orifice": "Z"}, "orifice"), ({"orifice": "H", "centre": 200}, "orifice"), ({"inlet": "DN50", "outlet": "DN80"}, "centre"),
    ({"inlet": "DN50", "outlet": "DN80", "centre": 80, "outlet_face": 160, "height": 600}, "centre"), ({"inlet": "DN50", "outlet": "DN80", "centre": 150, "outlet_face": 80, "height": 600}, "outlet"),
    ({"inlet": "DN50", "outlet": "DN80", "centre": 150, "outlet_face": 160, "height": 200}, "high")])
def test_a_relief_valve_that_does_not_fit_together_is_refused(asked, says):
    with pytest.raises(ValueError, match=says):
        mc.relief(**asked)


BOX = {"box": (1000, 600, 800), "at": (0, 0, 0)}
DRUM = {"cylinder": (500, 900), "along": "z", "at": (0, 0, 800)}


def test_shapes_stand_where_they_are_put():
    r = mc.shapes([BOX, DRUM, {"cone": (500, 200, 300), "along": "z", "at": (0, 0, 1700)}])
    a, b, c = r["solids"]
    assert a["lo"].tolist() == [-500, -300, 0] and a["hi"].tolist() == [500, 300, 800]
    assert b["start"].tolist() == [0, 0, 800] and b["end"].tolist() == [0, 0, 1700] and c["ends"] == (500, 200)


def test_a_nozzle_runs_back_until_its_whole_pipe_is_in_the_body():
    r = mc.shapes([BOX, DRUM], nozzles=[{"name": "N1", "size": "DN100", "face": (400, 0, 1200), "facing": "+x"}])
    n = r["nozzles"][0]
    off = 114.3 / 2
    assert n["start"][0] == pytest.approx(np.sqrt(250 ** 2 - off ** 2), abs=1.5) and n["start"][0] < np.sqrt(250 ** 2 - off ** 2)


@pytest.mark.parametrize("n, says", [
    ({"face": (400, 230, 1200), "facing": "+x"}, "beside"), ({"face": (260, 0, 1200), "facing": "+x"}, "neck"), ({"face": (400, 0, 1200), "facing": "-x"}, "inside|neck|into"),
    ({"face": (100, 0, 1200), "facing": "+x"}, "inside")])
def test_a_nozzle_that_does_not_meet_the_body_is_refused(n, says):
    with pytest.raises(ValueError, match=says):
        mc.shapes([BOX, DRUM], nozzles=[{"name": "N1", "size": "DN100", **n}])


def test_a_shape_in_the_air_is_named():
    with pytest.raises(ValueError, match="shape 2.*touch"):
        mc.shapes([BOX, {**DRUM, "at": (0, 0, 900)}])


def test_equipment_has_to_reach_the_floor():
    with pytest.raises(ValueError, match="floor"):
        mc.shapes([{**BOX, "at": (0, 0, 50)}])


UNIT = {"shell": 600, "length": 3000, "centre": 1100, "channel": 500, "shell_in": "DN150", "shell_out": "DN100", "tube_in": "DN100", "tube_out": "DN100", "face": 550}


def exchanger(**more):
    return mc.exchanger(**{**UNIT, **more})


def test_an_exchanger_lies_on_saddles_with_its_channel_at_the_front():
    r = exchanger()
    shell, channel = (next(s for s in r["solids"] if s["part"] == p) for p in ("shell", "channel"))
    assert shell["ends"] == (600, 600) and shell["start"].tolist() == [0, 0, 1100] and shell["end"].tolist() == [3000, 0, 1100]
    assert channel["end"][0] <= 0 and channel["ends"] == (600, 600)
    saddles = [s for s in r["solids"] if s["part"].startswith("saddle")]
    assert len(saddles) == 2 and all(s["lo"][2] == 0 for s in saddles)
    assert mc.loose(r["solids"]) == []


def test_an_exchanger_has_its_four_nozzles_above_and_below():
    r = exchanger()
    ways = {n["name"]: (n["facing"].tolist(), round(float(n["face"][2]))) for n in r["nozzles"]}
    assert ways == {"Shell in": ([0, 0, 1], 1650), "Shell out": ([0, 0, -1], 550), "Tube in": ([0, 0, -1], 550), "Tube out": ([0, 0, 1], 1650)}
    assert nozzle(r, "Shell in")["face"][0] > 2000 and 0 < nozzle(r, "Shell out")["face"][0] < 1000 and nozzle(r, "Tube in")["face"][0] < 0


@pytest.mark.parametrize("change, says", [({"centre": 500}, "floor"), ({"face": 320}, "neck"), ({"length": 700}, "long"), ({"channel": 150}, "channel")])
def test_an_exchanger_that_does_not_fit_together_is_refused(change, says):
    with pytest.raises(ValueError, match=says):
        exchanger(**change)


@pytest.mark.parametrize("f, cls, sort", [({"pump": {}}, "IfcPump", "ENDSUCTION"), ({"exchanger": {}}, "IfcHeatExchanger", "SHELLANDTUBE"), ({"relief": {}}, "IfcValve", "PRESSURERELIEF"),
                                          ({"shapes": [], "kind": "compressor"}, "IfcCompressor", None), ({"shapes": []}, "IfcBuildingElementProxy", None)])
def test_what_the_model_calls_it_is_checked(f, cls, sort):
    import machinecheck
    assert machinecheck.class_problems(f, cls, sort) == []
    assert machinecheck.class_problems(f, "IfcTank", sort) and (sort is None or machinecheck.class_problems(f, cls, "ISOLATING"))
