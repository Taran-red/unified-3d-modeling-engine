"""What check_job says of floor_joints steps before anything runs."""
from test_pits_job import said, without

JOINTS = {"op": "floor_joints", "name": "Joints", "floor": "$floor", "largest_bay_mm": 6000}


def test_joints_by_bay_or_by_place_are_fine():
    assert said(JOINTS) == "" and said({**without(JOINTS, "largest_bay_mm"), "x_mm": [6000, 12000], "depth_mm": 60, "width_mm": 4}) == ""


def test_it_is_one_way_or_the_other():
    assert "either" in said({**JOINTS, "x_mm": [6000]}) and "either" in said(without(JOINTS, "largest_bay_mm"))


def test_what_makes_no_sense_is_refused_with_the_reason():
    assert "at least 1000" in said({**JOINTS, "largest_bay_mm": 500}) and "more than 0" in said({**JOINTS, "depth_mm": 0})
    assert "closer than" in said({**without(JOINTS, "largest_bay_mm"), "x_mm": [6000, 6010]})
