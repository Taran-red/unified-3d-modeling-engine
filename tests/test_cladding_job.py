"""What check_job says of a hall_cladding step before anything runs."""
import copy

from test_halls_job import JOB

from unified_3d_modeling_engine import schema

BAR = {"shape": "box", "width_mm": 80, "depth_mm": 200, "wall_mm": 4}
SKIN = {"op": "hall_cladding", "name": "Skin", "hall": "$hall", "purlin": BAR, "rail": BAR, "post": "IPE300", "roof_mm": 100, "wall_mm": 80, "openings": [
    {"name": "Gate", "wall": "start", "offset_mm": 7000, "width_mm": 4000, "height_mm": 4500, "fill": {"ifc_class": "IfcDoor"}}], "as": "skin"}


def said(before=False, gate=None, steel=None, **changes):
    job = copy.deepcopy(JOB)
    skin = {**copy.deepcopy(SKIN), **changes}
    skin["openings"][0].update(gate or {})
    job["features"][2].update(steel or {})
    job["features"].insert(2 if before else 3, skin)
    return " ".join(schema.prepare(job)[1])


def test_a_skin_on_a_hall_is_fine():
    assert said() == "" and said(purlin_spacing_mm={"param": "bay"}) == ""


def test_the_hall_comes_first_and_is_a_steel_hall():
    assert "steel_hall" in said(hall="$g") and said(before=True) != "" and said(hall={"guid": "0" * 22}) != ""


def test_what_cant_be_built_is_refused_with_the_reason():
    assert "gable post at 6000 mm would stand in it" in said(gate={"offset_mm": 5000}) and "bay 1 is braced" in said(gate={"wall": "first_line", "offset_mm": 800})
    assert "300 or more" in said(rail_spacing_mm=100) and "IPE310" in said(post="IPE310")


def test_a_hall_that_cant_be_built_is_told_once():
    found = said(steel={"eaves_mm": 800})
    assert found.count("too low") == 1


def test_two_openings_need_two_names():
    gate = SKIN["openings"][0]
    assert "Gate twice" in said(openings=[gate, {**gate, "wall": "end"}])
