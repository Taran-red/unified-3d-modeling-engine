"""A Clearance shape is space to keep free, not a solid: real models carry them for doors and machines. Nothing may draw, measure or
bump into one. Needs IfcOpenShell 0.9 in the test's Python, like test_drawings_ifc.py."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_drawings_ifc import build  # noqa: E402  (skips this file as well when IfcOpenShell is too old)

import ifcopenshell.api as api  # noqa: E402
import ifcopenshell.geom  # noqa: E402
import numpy as np  # noqa: E402

import common  # noqa: E402
import engine  # noqa: E402
import seen  # noqa: E402


def room(clear=True):
    ifc, _, made = build(doors=[{"name": "D", "op": "SINGLE_SWING_LEFT", "side": "left", "offset": 1000}])
    if clear:
        model = next(c for c in ifc.by_type("IfcGeometricRepresentationContext", include_subtypes=False) if c.ContextType == "Model")
        context = api.context.add_context(ifc, context_type="Model", context_identifier="Clearance", target_view="MODEL_VIEW", parent=model)
        shape = api.geometry.add_wall_representation(ifc, context=context, length=6, height=9, thickness=3)
        api.geometry.assign_representation(ifc, product=made[0][0], representation=shape)
    return ifc, made[0][0]


def test_views_and_drawings_leave_it_out():
    ifc, _ = room()
    parts = seen.Beyond(ifc).parts
    assert max(v[:, 2].max() for v, *_ in parts) == pytest.approx(2700, abs=1)
    one = engine.Engine(ifc, ["plans"], [p[:2] for p in parts], [])
    one.read()
    assert len(one.shapes) == len({s.guid for s in one.shapes})


def test_nothing_bumps_into_it():
    ifc, door = room()
    old = {e.GlobalId: {"kind": "part", "host": None} for e in ifc.by_type("IfcElement") if not e.is_a("IfcOpeningElement")}
    names = lambda pairs: {ifc.by_guid(g).Name for p in pairs for g in p if g != door.GlobalId}  # noqa: E731
    assert names(common.meetings(ifc, {door.GlobalId}, old)["near"]) == {"W0"}


def test_a_model_without_one_keeps_the_usual_settings():
    ifc, _ = room(clear=False)
    settings = ifcopenshell.geom.settings()
    assert common.solids_only(settings, ifc) is settings
    with pytest.raises(Exception):
        settings.get("context-ids")
