"""Tanks, vessels and silos as real IFC, measured with the verifier's code (blender/vesselcheck.py), and piped to. Needs IfcOpenShell 0.9 like test_shapes_ifc.py;
skipped otherwise."""
import copy
import re

import numpy as np
import pytest

from test_shapes_ifc import KINDS, model  # noqa: I001  (skips without IfcOpenShell 0.9)

import ifcopenshell.geom  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import pipecheck as pc  # noqa: E402
import pipework  # noqa: E402
import vesselcheck as vk  # noqa: E402
from common import Resolver  # noqa: E402

MADE = {}  # built once, for the tests that only ask something else of them

LEGS = {"legs": 4, "height_mm": 900}
NOZZLES = [{"name": "N1", "size": "DN100", "on": "shell", "at_mm": 2500, "angle_deg": 0}, {"name": "N2", "size": "DN80", "on": "bottom"},
           {"name": "N3", "size": "DN50", "on": "top", "off_mm": 500, "angle_deg": 90}]
VESSELS = {
    "vessel": {"kind": "vessel", "diameter_mm": 1800, "shell_mm": 3000, "wall_mm": 8, "bottom": "dished", "top": "dished", "support": LEGS, "nozzles": NOZZLES},
    "tank": {"kind": "tank", "diameter_mm": 6000, "shell_mm": 7000, "wall_mm": 8, "bottom": "flat", "top": "cone", "nozzles": [{"name": "N1", "size": "DN150", "on": "shell", "at_mm": 400, "angle_deg": 90}]},
    "silo": {"kind": "silo", "diameter_mm": 3000, "shell_mm": 8000, "wall_mm": 6, "bottom": "cone", "cone_deg": 60, "outlet_mm": 300, "top": "cone", "support": {"skirt": True, "height_mm": 3200}},
    "lying": {"kind": "vessel", "diameter_mm": 1600, "shell_mm": 4500, "wall_mm": 10, "bottom": "elliptical", "top": "elliptical", "support": {"saddles": True, "height_mm": 1500},
              "nozzles": [{"name": "N1", "size": "DN100", "on": "shell", "at_mm": 1200, "angle_deg": 90}, {"name": "N2", "size": "DN80", "on": "shell", "at_mm": 3800, "angle_deg": 270}]},
    "open": {"kind": "tank", "diameter_mm": 2000, "shell_mm": 1500, "wall_mm": 5, "bottom": "flat", "top": "open"},
}


def built(which, version="IFC4", prefix="MILLI", turn=0, **changes):
    ifc, make = model(version, prefix)
    f = {**VESSELS[which], **changes}
    el = make("vessel", "T-1", container="$g", at_mm=[5000, 4000], direction_deg=turn, **f)
    a = np.radians(turn)
    back = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    settings.set("mesher-linear-deflection", 0.0002)
    g = ifcopenshell.geom.create_shape(settings, el).geometry
    s = f.get("support")
    asked = {"diameter": f["diameter_mm"], "shell": f["shell_mm"], "wall": f["wall_mm"], "bottom": f["bottom"], "top": f["top"], "cone": f.get("cone_deg", 60), "outlet": f.get("outlet_mm", 0),
             "top_cone": 15, "lying": bool(s and "saddles" in s), "support": s and {"kind": next(k for k in ("legs", "skirt", "saddles") if k in s), "count": s.get("legs"), "height": s["height_mm"]},
             "nozzles": [{"name": n["name"], "size": n["size"], "on": n["on"], "at": n.get("at_mm", 0), "angle": n.get("angle_deg", 0), "off": n.get("off_mm", 0), "out": n.get("out_mm", 200), "flange": "PN16"}
                         for n in f.get("nozzles", [])]}
    return ifc, el, make, (np.array(g.verts).reshape(-1, 3) * 1000 - [5000, 4000, 0]) @ back, np.array(g.faces).reshape(-1, 3), asked


def once(which):
    if which not in MADE:
        MADE[which] = built(which)[3:]
    return MADE[which][0], MADE[which][1], copy.deepcopy(MADE[which][2])


@pytest.mark.parametrize("which", list(VESSELS))
def test_a_vessel_is_made_as_asked(which):
    ifc, el, _, verts, faces, asked = built(which, turn=30)
    found = vk.measure(verts, faces, asked)
    assert found["problems"] == [] and len(found["nozzles"]) == len(asked["nozzles"])
    said = ue.get_pset(el, "BlenderMCP_Vessel")
    assert said["HoldsM3"] == pytest.approx(found["holds_m3"], rel=0.01)
    assert el.is_a("IfcTank") and ue.get_predefined_type(el) == {"vessel": "PRESSUREVESSEL", "lying": "PRESSUREVESSEL"}.get(which, "STORAGE")


@pytest.mark.parametrize("version,prefix", KINDS)
def test_it_is_a_sound_file_in_every_version(version, prefix):
    ifc, el, _, verts, faces, asked = built("vessel", version, prefix)
    assert vk.measure(verts, faces, asked)["problems"] == []
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


@pytest.mark.parametrize("which,change,said", [
    ("vessel", {"diameter": 1790}, "across"), ("vessel", {"wall": 10}, "thick"), ("vessel", {"bottom": "elliptical"}, "bottom"), ("vessel", {"top": "flat"}, "top"),
    ("vessel", {"support": {"kind": "legs", "count": 3, "height": 900}}, "legs"), ("vessel", {"support": {"kind": "legs", "count": 4, "height": 950}}, "top|bottom|nozzle"),
    ("silo", {"cone": 55}, "bottom"), ("silo", {"holds": 80}, "holds"), ("lying", {"shell": 4400}, "saddle"), ("open", {"top": "flat"}, "top"), ("tank", {"top_cone": 20}, "top")])
def test_the_check_sees_what_is_different(which, change, said):
    verts, faces, asked = once(which)
    assert any(re.search(said, p) for p in vk.measure(verts, faces, {**asked, **change})["problems"])


@pytest.mark.parametrize("change,said", [({"at": 2520}, "from its place"), ({"angle": 20}, "isn't there"), ({"size": "DN80"}, "flange"), ({"out": 230}, "from its place"), ({"name": "N9", "at": 800}, "isn't there")])
def test_the_check_sees_a_nozzle_elsewhere_or_of_another_size(change, said):
    verts, faces, asked = once("vessel")
    asked["nozzles"][0] = {**asked["nozzles"][0], **change}
    assert any(said in p for p in vk.measure(verts, faces, asked)["problems"])


def test_a_pipe_joins_its_nozzle():
    ifc, el, make, verts, faces, _ = built("vessel")
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    run = pipework.pipe(ifc, Resolver(ifc, {}, {"g": el.ContainedInStructure[0].RelatingStructure, "t": el}), body,
                        {"name": "P-1", "container": "$g", "size": "DN100", "from": {"on": "$t", "facing": "+x"}, "to": {"at_mm": [9000, 4000, 1000], "facing": "-z"}})
    parts = [e for e in pipework.members(run)]
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    ends = []
    for e in parts:
        g = ifcopenshell.geom.create_shape(settings, e).geometry
        ends += pc.mouths(np.array(g.verts).reshape(-1, 3) * 1000, np.array(g.faces).reshape(-1, 3))
    nozzle = np.array([5000 + 900 + 200, 4000, 900 + 2500.0])
    assert min(np.linalg.norm(m["at"] - nozzle) for m in ends) < 1
