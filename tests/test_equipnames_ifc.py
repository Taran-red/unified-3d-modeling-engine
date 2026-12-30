"""Names of tanks, pumps and other placed equipment on the drawings of real IFC models, and the equipment list, read back with the
verifier's code. Needs IfcOpenShell 0.9 like test_pipework_ifc.py; skipped otherwise."""
import json
from xml.dom import minidom

import numpy as np
import pytest

from test_equipment import drum
from test_pipeplan_ifc import names, plant  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_pipework_ifc import fine

import drawcheck as dc  # noqa: E402
import drawings  # noqa: E402
import equipnamecheck as nc  # noqa: E402
import equipnames  # noqa: E402
import pipeplan  # noqa: E402
import pipeplancheck as pk  # noqa: E402
import ifcopenshell.api as api  # noqa: E402
import ifcopenshell.api.aggregate  # noqa: E402
import ifcopenshell.api.geometry  # noqa: E402
import ifcopenshell.api.root  # noqa: E402
import ifcopenshell.api.spatial  # noqa: E402

VERSIONS = [("IFC4", "MILLI"), ("IFC4", None), ("IFC2X3", "MILLI")]


def body(p, name, r, h, at, z=0.0, kind="IfcBuildingElementProxy", storey="g"):
    verts, faces = drum(24, r=r, h=h, at=at)
    el = api.root.create_entity(p.ifc, ifc_class=kind, name=name)
    shape = api.geometry.add_mesh_representation(p.ifc, context=p.body, vertices=[((verts + [0, 0, z]) / 1000).tolist()], faces=[[list(f) for f in faces]], force_faceted_brep=True)
    api.geometry.assign_representation(p.ifc, product=el, representation=shape)
    api.geometry.edit_object_placement(p.ifc, product=el)
    if storey:
        api.spatial.assign_container(p.ifc, products=[el], relating_structure=p.aliases[storey])
    return el


def room(version="IFC4", prefix="MILLI"):
    """The usual plant with a tank that has a box inside it, a pump of two parts, a fan upstairs and a crate that isn't this job's."""
    p = plant(version, prefix)
    tank = body(p, "Tank T-1", 700, 2000, (4500, 2400), kind="IfcTank" if version != "IFC2X3" else "IfcFlowStorageDevice")
    inside = body(p, "Heater H-1", 100, 500, (4500, 2400), z=300)
    parts = [body(p, "Pump A/Base", 350, 100, (1700, 4200), storey=None), body(p, "Pump A/Motor", 200, 500, (1700, 4200), z=100, storey=None)]
    pump = api.root.create_entity(p.ifc, ifc_class="IfcElementAssembly", name="Pump A", predefined_type="NOTDEFINED")
    api.geometry.edit_object_placement(p.ifc, product=pump)
    api.spatial.assign_container(p.ifc, products=[pump], relating_structure=p.aliases["g"])
    api.aggregate.assign_object(p.ifc, relating_object=pump, products=parts)
    fan = body(p, "Fan F-1", 400, 600, (3000, 2500), z=3000, storey="u")
    body(p, "Crate", 300, 600, (6500, 4000))
    p.placed = {e.Name: e for e in (tank, inside, pump, fan)}
    return p


def draw(p, folder, monkeypatch, *wanted, **spec):
    monkeypatch.setattr(equipnames, "PLACED", {e.GlobalId for e in p.placed.values()})
    info = drawings.make(p.ifc, folder, {"views": list(wanted), "scale": 50, **spec}, "t-r1", "t.ifc")
    return {v["name"]: minidom.parse(str(folder / v["file"])).documentElement for v in info["views"]}, info


def measured(p):
    out = {}
    for name, el in p.placed.items():
        parts = [q for r in el.IsDecomposedBy for q in r.RelatedObjects]
        verts = np.concatenate([fine(e)[0] for e in parts or [el]])
        lo, hi, up = verts.min(0), verts.max(0), name == "Fan F-1"
        out[el.GlobalId] = {"name": name, "size": tuple(hi - lo), "x": (lo[0] + hi[0]) / 2, "y": (lo[1] + hi[1]) / 2, "base": lo[2] - (3000 if up else 0),
                            "storey": p.aliases["u" if up else "g"].Name, "parts": len(parts) or None}
    return out


@pytest.mark.parametrize("version,prefix", VERSIONS)
def test_every_piece_of_equipment_that_shows_is_named_once(tmp_path, monkeypatch, version, prefix):
    drawn, _ = draw(room(version, prefix), tmp_path, monkeypatch, "plans", "sections")
    said = {n: names(r, "equipment") for n, r in drawn.items()}
    assert said["Plan Ground"] == ["Pump A", "Tank T-1"], "not what is inside the tank, nor what another job placed, nor a pump's parts"
    assert said["Plan Upper"] == ["Fan F-1"]
    east_west = next(v for n, v in said.items() if "East" in n)
    assert "Tank T-1" in east_west and "Heater H-1" not in east_west


def test_a_name_stands_in_or_beside_its_own_equipment_and_covers_nothing(tmp_path, monkeypatch):
    p = room()
    drawn, _ = draw(p, tmp_path, monkeypatch, "plans")
    root = drawn["Plan Ground"]
    group = next(g for g in root.childNodes if g.nodeType == 1 and g.getAttribute("ifc:plane"))
    plane, page = (np.array(json.loads(group.getAttribute(k))) for k in ("ifc:plane", "ifc:matrix3"))
    place = lambda q: np.array([page[0][2] + q[0] / 50, page[1][2] - q[1] / 50])  # noqa: E731
    parts = {e.id(): ((fine(e)[0] - plane[:3, 3] * 1000) @ plane[:3, :3], fine(e)[1]) for e in p.ifc.by_type("IfcElement") if e.Representation and not e.is_a("IfcOpeningElement")}
    seen, runs = pk.sight(parts, place, 0.0), {}
    for name in ("Tank T-1", "Pump A"):
        el = p.placed[name]
        tri = [seen[e.id()] for e in [q for r in el.IsDecomposedBy for q in r.RelatedObjects] or [el] if e.id() in seen]
        runs[name] = {"text": name, "seen": np.concatenate(tri), "wanted": True}
    dims = dc.dims(root)
    words = [d["box"] for d in dims] + [t["box"] for k in ("pipe", "valve", "height") for t in pk.labels(root, k)]
    found = pk.labels(root, "equipment")
    assert pk.label_problems(found, runs, None, None, None, words, [s for d in dims for s in zip(d["line"], d["line"][1:])]) == []
    tank = next(t for t in found if t["text"] == "Tank T-1")
    assert tank["points_at"] is None, "there is room for it in the tank or right beside it"


@pytest.mark.parametrize("version,prefix", VERSIONS)
def test_the_list_says_what_and_where(tmp_path, monkeypatch, version, prefix):
    p = room(version, prefix)
    drawn, info = draw(p, tmp_path, monkeypatch, "plans")
    sheets = [drawn[v["name"]] for v in info["views"] if v["kind"] == "equipment"]
    assert [v["name"] for v in info["views"] if v["kind"] == "equipment"] == ["Equipment list"]
    listed, twice = nc.read_csv(tmp_path / "equipment.csv")
    assert nc.problems(nc.printed(sheets), listed, twice, measured(p)) == []
    assert [r["Name"] for r in listed.values()] == ["Heater H-1", "Pump A", "Tank T-1", "Fan F-1"], "storey by storey, then by name"
    assert [r["Kind"] for r in listed.values()][1] == "Assembly of 2 parts"


def test_it_can_be_left_out(tmp_path, monkeypatch):
    drawn, info = draw(room(), tmp_path, monkeypatch, "plans", equipment=False)
    assert names(drawn["Plan Ground"], "equipment") == [] and "equipment" not in [v["kind"] for v in info["views"]]
    assert not (tmp_path / "equipment.csv").exists()


def test_all_the_equipment_in_the_model_when_asked(tmp_path, monkeypatch):
    p = room()
    p.placed = {}
    drawn, info = draw(p, tmp_path, monkeypatch, "plans")
    assert "equipment" not in [v["kind"] for v in info["views"]], "none of it is this job's"
    drawn, info = draw(p, tmp_path, monkeypatch, "plans", equipment=True)
    assert names(drawn["Plan Ground"], "equipment") == ["Crate", "Pump A", "Tank T-1"], "and no pipes or valves"


FAULTS = [(dict(X_mm="4510"), "X_mm says 4510"), (dict(Base_mm="100"), "Base_mm says 100"), (dict(Name="Tank T-2"), "listed as"),
          (dict(Size_z_mm="1990"), "Size_z_mm"), (dict(Storey="Upper"), "listed on"), (dict(Kind="Assembly of 2 parts"), "no parts")]


def test_the_check_finds_a_wrong_line_in_the_list(tmp_path, monkeypatch):
    p = room()
    draw(p, tmp_path, monkeypatch, "plans")
    listed, twice = nc.read_csv(tmp_path / "equipment.csv")
    tank, real = p.placed["Tank T-1"].GlobalId, measured(p)
    for wrong, said in FAULTS:
        assert any(said in x for x in nc.problems([], {**listed, tank: {**listed[tank], **wrong}}, twice, real)), said
    assert "Tank T-1 is not in the list" in nc.problems([], {g: r for g, r in listed.items() if g != tank}, twice, real)


def test_a_tall_tank_keeps_its_name_on_the_plan(tmp_path, monkeypatch):
    p = room()
    tall = body(p, "Silo S-1", 500, 9000, (6500, 2600))
    p.placed["Silo S-1"] = tall
    drawn, _ = draw(p, tmp_path, monkeypatch, "plans", views=["plans"])
    assert "Silo S-1" in names(drawn["Plan Ground"], "equipment")


def test_what_is_inside_something_cut_does_not_show():
    square = lambda a: np.array([[[-a, -a], [a, -a]], [[a, -a], [a, a]], [[a, a], [-a, a]], [[-a, a], [-a, -a]]], float)  # noqa: E731
    row = np.array([[[-2, 0], [4, 0], [4, 0.15]], [[-2, 0], [4, 0.15], [-2, 0.15]]], float)
    assert abs(pk.area(nc.uncovered(row, [], [])) - 0.9) < 1e-6
    assert abs(pk.area(nc.uncovered(row, [], [square(1.0)])) - 0.6) < 0.05, "what sticks out from under it still shows"
    assert abs(pk.area(nc.uncovered(row, [square(1.0)], [square(1.0)])) - 0.9) < 1e-6, "cut itself, so drawn on top"


@pytest.mark.parametrize("gap,problem", [(0.6, None), (4.0, "stands beside nothing")])
def test_a_long_name_is_measured_from_its_nearest_end(gap, problem):
    rows = [(y, y + 0.15) for y in np.arange(-3, 3, 0.15)]  # as sight() gives them: a row of pixels is two triangles
    frame = np.array([[[0, a], [10, a], [10, b]] for a, b in rows] + [[[0, a], [10, b], [0, b]] for a, b in rows])
    name = {"text": "Skid Frame of the pumps", "points_at": None, "box": (np.array([-11.0 - gap, 0.0]), 11.0, 0.8, np.array([1.0, 0.0]))}
    said = pk.label_problems([name], {"f": {"text": name["text"], "seen": frame, "wanted": False}}, None, None, None, [], from_words=True)
    assert (said == []) if problem is None else any(problem in s for s in said)


def test_a_name_stands_by_the_shape_not_by_the_box_around_it():
    shapely = pytest.importorskip("shapely")
    body = shapely.union(shapely.box(0, 0, 4, 20), shapely.box(0, 14, 30, 20))  # a tall stack on a low pump, y down the paper
    run = {"text": "Pump B", "guid": "b", "line": "b", "straights": [], "spots": [], "boxes": [(0, 0, 30, 20)], "on": (15.0, 17.0), "within": True, "body": body}
    line = [((-40, y), (60, y)) for y in np.arange(20.5, 40, 0.5)] + [((x, 13.9), (x, 20.1)) for x in np.arange(0, 30, 0.7)]  # nowhere better below or in it
    t = pipeplan.place([run], [], line, [])[0]
    half = pipeplan.wide("Pump B") / 2
    words = shapely.box(t["at"][0] - half, t["at"][1] - 0.8, t["at"][0] + half, t["at"][1] + 0.8)
    assert t["leader"] or words.distance(body) <= 2


def test_a_pump_in_front_of_a_drum_s_legs_isn_t_named_beside_a_leg():
    shapely = pytest.importorskip("shapely")
    drum_, leg, other = shapely.box(0, 0, 9, 9), shapely.box(0.5, 9, 2, 18), shapely.box(7, 9, 8.5, 18)
    both = {"straights": [], "spots": [], "within": True}
    pump = {**both, "text": "P-101", "guid": "p", "line": "p", "boxes": [(2.5, 12, 6.5, 18)], "on": (4.5, 15.0), "body": shapely.box(2.5, 12, 6.5, 18)}
    drum = {**both, "text": "V-101", "guid": "v", "line": "v", "boxes": [(0, 0, 9, 9)], "on": (4.5, 4.5), "body": drum_, "shape": shapely.union_all([drum_, leg, other])}
    t = pipeplan.place([pump, drum], [], [((2.5, y), (6.5, y)) for y in np.arange(12, 18, 0.4)], [])[0]
    half = pipeplan.wide("P-101") / 2
    words = shapely.box(t["at"][0] - half, t["at"][1] - 0.8, t["at"][0] + half, t["at"][1] + 0.8)
    assert t["leader"] or words.distance(pump["body"]) == 0 or words.distance(pump["body"]) < words.distance(drum["shape"]), t


def test_a_silo_s_shape_on_a_plan_ends_at_the_cut():
    """Its cone starts below the cut and widens above it: on the plan there is bare floor between the cone and the skirt it stands in."""
    shapely = pytest.importorskip("shapely")
    turn = np.arange(48) * 2 * np.pi / 48
    ring = lambda r, z: np.c_[r * np.cos(turn), r * np.sin(turn), np.full(48, z)]  # noqa: E731
    skin = lambda a, b: np.concatenate([[(a[i], a[i - 1], b[i - 1]), (a[i], b[i - 1], b[i])] for i in range(48)])  # noqa: E731
    outer, inner = ring(1500, -1200), ring(1494, -1200)
    skirt = [skin(outer, ring(1500, 2000)), skin(ring(1494, 2000), inner), skin(inner, outer)]
    silo = np.concatenate([*skirt, skin(ring(150, -600), ring(1500, 2000))])
    shape = equipnames._shape(silo, lambda q: (q[0] / 100, -q[1] / 100), 0.0)
    at_cut = 1.5 + 13.5 * 600 / 2600
    assert shape.distance(shapely.Point(0, 14.96)) < 0.05 and shape.distance(shapely.Point(0, at_cut - 0.1)) < 0.05
    assert abs(shape.distance(shapely.Point(0, 10)) - min(10 - at_cut, 14.94 - 10)) < 0.1, "nothing of it is drawn there"


def test_a_shape_wholly_below_the_cut_stays_whole():
    verts, faces = drum(24, r=500, h=1000)
    shape = equipnames._shape((verts - [0, 0, 2000])[np.array(faces)], lambda q: (q[0] / 100, q[1] / 100), 0.0)
    assert abs(shape.area - 12 * np.sin(np.pi / 12) * 25) < 0.05


def test_a_name_inside_a_hollow_skirt_is_as_near_as_the_check_wants():
    """A silo cut through its skirt, 1:100: rings of 14.2 to 15.8 mm and, in the middle, the end of its cone."""
    shapely = pytest.importorskip("shapely")
    ring = lambda a, b: shapely.Point(0, 0).buffer(b, 32).difference(shapely.Point(0, 0).buffer(a, 32))  # noqa: E731
    shape = shapely.union(ring(1.43, 3.45), ring(14.2, 15.8))
    circles = [np.array(shapely.Point(0, 0).buffer(r, 32).exterior.coords) for r in (1.43, 3.45, 14.2, 14.94, 15.0, 15.8)]
    run = {"text": "S-1", "guid": "s", "line": "s", "straights": [], "spots": [], "boxes": [(-15.33, -15.79, 15.69, 14.91)], "on": (1.71, -0.78), "within": True,
           "body": shape.intersection(shapely.box(-15.33, -15.79, 15.69, 14.91)), "shape": shape}  # the box around what shows of it, as measured on a real one
    t = pipeplan.place([run], [], [(tuple(a), tuple(b)) for c in circles for a, b in zip(c, c[1:])], [])[0]
    half = pipeplan.wide("S-1") / 2
    middle = shapely.LineString([(t["at"][0] - half, t["at"][1]), (t["at"][0] + half, t["at"][1])])
    assert t["leader"] or middle.distance(shape) <= pk.BESIDE / 2, t


@pytest.mark.parametrize("seed", range(4))
def test_names_of_silos_of_any_size_are_as_near_as_the_check_wants(seed):
    """Not one silo that the code was made to pass, but 40 a seed: sizes, what shows of them and where their point lies are random."""
    shapely = pytest.importorskip("shapely")
    rng, circle = np.random.default_rng(seed), lambda r: shapely.Point(0, 0).buffer(r, 32)
    for _ in range(40):
        name, out = str(rng.choice(["S-1", "TK-104", "V-2001", "SILO A"])), rng.uniform(5, 30)
        skirt, cone = out - rng.uniform(0.3, 2), rng.uniform(0.6, 0.45 * out)
        hole, a = rng.uniform(0.2, 0.8) * cone, rng.uniform(0, 2 * np.pi)
        shape = shapely.union(circle(cone).difference(circle(hole)), circle(out).difference(circle(skirt)))
        box = (*(-out + rng.uniform(0, 0.8, 2)), *(out - rng.uniform(0, 0.8, 2)))
        rings = [np.array(circle(r).exterior.coords) for r in (hole, cone, skirt, out)]
        run = {"text": name, "guid": "s", "line": "s", "straights": [], "spots": [], "boxes": [box], "on": ((hole + cone) / 2 * np.cos(a), (hole + cone) / 2 * np.sin(a)), "within": True,
               "body": shape.intersection(shapely.box(*box)), "shape": shape}
        t = pipeplan.place([run], [], [(tuple(p), tuple(q)) for c in rings for p, q in zip(c, c[1:])], [])[0]
        half = 0.56 * len(name)  # the words as the check measures them
        middle = shapely.LineString([(t["at"][0] - half, t["at"][1]), (t["at"][0] + half, t["at"][1])])
        assert t["leader"] or middle.distance(shape) <= pk.BESIDE / 2, (name, out, skirt, cone, hole, t["at"])
