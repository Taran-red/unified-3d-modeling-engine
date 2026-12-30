"""What check_job says of a steel_hall step before anything runs."""
import copy

from unified_3d_modeling_engine import schema

JOB = {"schema_version": 1, "job_id": "t-hall", "document_type": "ifc_new", "units": "mm", "description": "", "parameters": {"bay": 6000}, "dependencies": {},
       "outputs": {"model": "t.ifc"}, "features": [
           {"op": "new_project", "name": "t", "storeys": [{"name": "G", "elevation_mm": 0, "as": "g"}]},
           {"op": "grid_lines", "name": "Grid", "x": {"count": 6, "spacing_mm": 6000}, "y": {"at_mm": [0, 24000]}},
           {"op": "steel_hall", "name": "Hall", "container": "$g", "at_mm": {"grid": "A/1"}, "span_mm": 24000, "bay_mm": {"param": "bay"}, "bays": 5, "eaves_mm": 7000,
            "column": "HEA400", "rafter": "IPE450", "eaves_beam": "HEA160", "brace": {"shape": "pipe", "diameter_mm": 114.3, "wall_mm": 5}, "as": "hall"}],
       "validation": {}}


def said(drop=(), **changes):
    job = copy.deepcopy(JOB)
    hall = job["features"][2]
    for k in drop:
        hall.pop(k)
    hall.update(changes)
    return " ".join(schema.prepare(job)[1])


def test_a_hall_on_a_grid_is_fine():
    assert said() == "" and said(drop=["bays", "bay_mm"], bays_mm=[5000, 7000, 6000]) == ""


def test_impossible_halls_are_refused_with_the_reason():
    assert "too low" in said(eaves_mm=800) and "haunch" in said(haunch_length_mm=20000) and "bay 9" in said(braced_bays=[9])
    assert "HEA410" in said(column="HEA410") and "round" in said(brace="HEA100") and "I sections" in said(rafter={"shape": "rectangle", "width_mm": 100, "depth_mm": 400})


def test_bays_are_given_one_way():
    assert "bays_mm" in said(bays_mm=[6000]) and "bays_mm" in said(drop=["bays"]) and "whole number" in said(bays=2.5)
