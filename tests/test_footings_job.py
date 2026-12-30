"""What check_job says of footing and hall_foundations steps before anything runs."""
import copy

from test_cladding_job import SKIN
from test_halls_job import JOB

from unified_3d_modeling_engine import schema

PADS = {"op": "hall_foundations", "name": "Base", "hall": "$hall", "cladding": "$skin", "pad": {"size_mm": [1800, 2400], "depth_mm": 600}, "post_pad": {"size_mm": [1100, 1400], "depth_mm": 500},
        "top_mm": -200, "ground_beam": {"width_mm": 300, "depth_mm": 500, "top_mm": -200}, "material": "C30/37"}
PAD = {"op": "footing", "name": "F", "container": "$g", "at_mm": {"grid": "A/1"}, "size_mm": [2000, 1500], "depth_mm": 500, "top_mm": -200}
STRIP = {"op": "footing", "name": "S", "container": "$g", "start_mm": [0, 0], "end_mm": [5000, 0], "width_mm": 600, "depth_mm": 300}


def said(*features, before=False):
    job = copy.deepcopy(JOB)
    skin = copy.deepcopy(features) + (() if before else ())
    job["features"][3:3] = [copy.deepcopy(SKIN)] if not before else []
    job["features"] += skin
    return " ".join(schema.prepare(job)[1])


def test_foundations_that_work_are_fine():
    assert said(PADS) == "" and said({k: v for k, v in PADS.items() if k != "cladding"}) == "" and said(PAD) == "" and said(STRIP) == ""
    assert said({**PAD, "direction_deg": 30, "pedestal": {"size_mm": [500, 400], "height_mm": 700}, "as": "f"}) == "" and said({**STRIP, "kind": "ground_beam"}) == ""


def test_the_hall_and_its_skin_come_first():
    assert "steel_hall" in said({**PADS, "hall": "$g"}) and "hall_cladding" in said({**PADS, "cladding": "$hall"}) and said(PADS, before=True) != ""


def test_what_cant_be_built_is_refused_with_the_reason():
    assert "narrower than the base plate" in said({**PADS, "pad": {"size_mm": [300, 2400], "depth_mm": 600}}) and "above the hall's base" in said({**PADS, "top_mm": 100})
    assert "more than 0" in said({**PAD, "depth_mm": 0}) and "wider than the pad" in said({**PAD, "pedestal": {"size_mm": [2500, 400], "height_mm": 700}})


def test_a_footing_is_a_pad_or_a_strip():
    both = said({**PAD, "start_mm": [0, 0], "end_mm": [5000, 0]})
    assert "either" in both and "either" in said({k: v for k, v in PAD.items() if k != "size_mm"}) and "either" in said({**STRIP, "pedestal": {"size_mm": [500, 400], "height_mm": 700}})
    assert "more than 0" in said({**STRIP, "end_mm": [0, 0]})
