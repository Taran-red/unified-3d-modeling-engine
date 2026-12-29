"""Pumps, exchangers and equipment from simple shapes as real IFC, measured with the verifier's code (blender/machinecheck.py), and piped to. Needs IfcOpenShell 0.9
like test_shapes_ifc.py; skipped otherwise."""
import copy

import numpy as np
import pytest

from test_shapes_ifc import model  # noqa: I001  (skips without IfcOpenShell 0.9)

import ifcopenshell.geom  # noqa: E402
import ifcopenshell.validate  # noqa: E402
import machinecheck as mk  # noqa: E402
import pipecheck as pc  # noqa: E402
import pipework  # noqa: E402
from common import Resolver  # noqa: E402

PUMP = {"pump": {"suction": "DN100", "discharge": "DN80", "shaft_mm": 400, "suction_face_mm": 250, "discharge_face_mm": 350, "base_mm": [1400, 550, 120], "motor_mm": [320, 480]}}
EXCHANGER = {"exchanger": {"shell_mm": 600, "length_mm": 3000, "centre_mm": 1100, "channel_mm": 500, "shell_in": "DN150", "shell_out": "DN100", "tube_in": "DN100", "tube_out": "DN100", "face_mm": 550}}
FILTER = {"kind": "filter", "shapes": [{"box_mm": [900, 900, 200], "at_mm": [0, 0, 0]}, {"cylinder_mm": [700, 1200], "at_mm": [0, 0, 200]}, {"cone_mm": [700, 300, 250], "at_mm": [0, 0, 1400]}],
          "nozzles": [{"name": "In", "size": "DN80", "at_mm": [-600, 0, 1100], "facing": "-x"}, {"name": "Out", "size": "DN80", "at_mm": [0, 600, 500], "facing": "+y"}]}
RELIEF = {"relief": {"orifice": "H", "set_barg": 10}}
ALL = {"pump": PUMP, "exchanger": EXCHANGER, "filter": FILTER, "relief": RELIEF}
MADE = {}


def built(which, version="IFC4", prefix="MILLI", turn=0, **changes):
    key = (which, version, prefix, turn, str(changes))
    if key not in MADE:
        ifc, make = model(version, prefix)
        el = make("equipment", "X-1", container="$g", at_mm=[5000, 4000], direction_deg=turn, **{**ALL[which], **changes})
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        settings.set("mesher-linear-deflection", 0.0002)
        g = ifcopenshell.geom.create_shape(settings, el).geometry
        a = np.radians(turn)
        back = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        MADE[key] = ifc, make, el, (np.array(g.verts).reshape(-1, 3) * 1000 - [5000, 4000, 0]) @ back, np.array(g.faces).reshape(-1, 3)
    return MADE[key]


def problems(which, step=None, **how):
    *_, verts, faces = built(which, **how)
    return mk.measure(verts, faces, mk.asked(float, step or ALL[which]))["problems"]


@pytest.mark.parametrize("which", ALL)
def test_equipment_measures_as_asked(which):
    assert problems(which) == []


def test_a_turned_pump_in_an_old_file_in_metres_measures_the_same():
    assert problems("pump", version="IFC2X3", prefix=None, turn=35) == []


@pytest.mark.parametrize("which, cls, old", [("pump", "IfcPump", "IfcFlowMovingDevice"), ("exchanger", "IfcHeatExchanger", "IfcEnergyConversionDevice"), ("filter", "IfcFilter", "IfcFlowTreatmentDevice"), ("relief", "IfcValve", "IfcFlowController")])
def test_equipment_is_what_ifc_calls_it(which, cls, old):
    assert built(which)[2].is_a() == cls
    assert built(which, version="IFC2X3")[2].is_a() == old
    for v in ("IFC4", "IFC2X3"):
        log = ifcopenshell.validate.json_logger()
        ifcopenshell.validate.validate(built(which, version=v)[0], log)
        assert [s for s in log.statements if "X-1" in str(s)] == []


def step(which, path, v):
    s = copy.deepcopy(ALL[which])
    at = s
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = v
    return s


@pytest.mark.parametrize("which, path, v, says", [
    ("pump", ("pump", "suction"), "DN80", "Suction"), ("pump", ("pump", "discharge_face_mm"), 380, "Discharge"), ("pump", ("pump", "shaft_mm"), 420, "Suction"),
    ("pump", ("pump", "base_mm", 0), 1500, "base"), ("pump", ("pump", "base_mm", 2), 140, "base"), ("pump", ("pump", "motor_mm", 0), 280, "motor"), ("pump", ("pump", "motor_mm", 1), 420, "motor"),
    ("exchanger", ("exchanger", "shell_mm"), 560, "shell"), ("exchanger", ("exchanger", "length_mm"), 3100, "shell"), ("exchanger", ("exchanger", "tube_out"), "DN80", "Tube out"),
    ("exchanger", ("exchanger", "channel_mm"), 600, "channel"),
    ("relief", ("relief", "orifice"), "J", "Inlet"), ("relief", ("relief", "orifice"), "G", "high"), ("relief", ("relief", "inlet_flange"), "CLASS300", "Inlet"),
    ("filter", ("shapes", 1, "cylinder_mm", 0), 650, "shape 2"), ("filter", ("shapes", 2, "cone_mm", 1), 400, "shape 3"), ("filter", ("shapes", 0, "box_mm", 1), 800, "shape 1"),
    ("filter", ("nozzles", 1, "facing"), "-y", "Out"), ("filter", ("nozzles", 0, "at_mm", 2), 1000, "In")])
def test_the_check_sees_what_is_not_as_asked(which, path, v, says):
    assert any(says in p for p in problems(which, step(which, path, v)))


def test_the_check_sees_something_extra():
    more = copy.deepcopy(FILTER)
    more["shapes"].append({"box_mm": [200, 200, 300], "at_mm": [300, 300, 200]})
    assert any("isn't in the job" in p for p in problems("filter", FILTER, shapes=more["shapes"]))


def test_a_pipe_starts_at_a_pumps_discharge():
    ifc, _, el, *_ = built("pump")
    body = next(c for c in ifc.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    run = pipework.pipe(ifc, Resolver(ifc, {}, {"g": el.ContainedInStructure[0].RelatingStructure, "p": el}), body,
                        {"name": "P-1", "container": "$g", "size": "DN80", "from": {"on": "$p", "facing": "+z"}, "to": {"at_mm": [5000, 6000, 2000], "facing": "-y"}})
    settings, ends = ifcopenshell.geom.settings(), []
    settings.set("use-world-coords", True)
    for e in pipework.members(run):
        g = ifcopenshell.geom.create_shape(settings, e).geometry
        ends += pc.mouths(np.array(g.verts).reshape(-1, 3) * 1000, np.array(g.faces).reshape(-1, 3))
    assert min(np.linalg.norm(m["at"] - [5000, 4000, 750]) for m in ends) < 1


def test_drawings_measure_equipment_on_a_mesh_as_fine_as_paper_needs():
    """A curved wall's mesh, 0.05 between facets, gives this exchanger 40,000 points: its drawings took minutes."""
    import dimensions
    ifc, _, el, *_ = built("exchanger")
    verts, faces = dimensions.Model(ifc).mesh(el)
    v = np.array(verts)
    assert len(faces) and len(v) < 12000
    off = lambda p: np.abs(np.hypot(p[..., 1] - 4000, p[..., 2] - 1100) - 300)  # noqa: E731
    tri = v[np.array(faces)]
    shell = tri[(off(tri) < 0.01).all(1) & (np.ptp(tri[..., 0], axis=1) > 100)]
    assert len(shell) > 20 and off(shell.mean(1)).max() < 0.5
