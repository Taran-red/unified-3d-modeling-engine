"""Grid lines as real IFC, measured with the verifier's code, and on the plans, sections and elevations. Needs IfcOpenShell 0.9 (Bonsai's
version) like test_shapes_ifc.py; skipped otherwise."""
import json
from xml.dom import minidom

import numpy as np
import pytest

from test_pipework_ifc import Plant  # noqa: I001  (skips without IfcOpenShell 0.9)
from test_shapes_ifc import KINDS, model

import drawings  # noqa: E402
import elements  # noqa: E402
import gridcheck as gc  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.validate  # noqa: E402
from common import Resolver  # noqa: E402

X, Y = {"names": ["1", "2", "3"], "at_mm": [0, 6000, 12000]}, {"names": ["A", "B"], "at_mm": [0, 8000]}


@pytest.mark.parametrize("version,prefix", KINDS)
def test_a_grid(version, prefix):
    ifc, make = model(version, prefix)
    grid = make("grid_lines", "lines", x=X, y=Y, container="$u")
    assert grid.is_a("IfcGrid") and ue.get_container(grid).Name == "Upper"
    assert gc.model_problems(gc.measure(ifc), X, Y) == []
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(ifc, log)
    assert not log.statements, log.statements[:2]


def test_the_check_sees_a_wrong_model():
    ifc, make = model()
    make("grid_lines", "lines", x=X, y=Y, container="$g")
    found = gc.measure(ifc)
    assert "'2'" in " ".join(gc.model_problems(found, {**X, "at_mm": [0, 6100, 12000]}, Y))
    assert "'C'" in " ".join(gc.model_problems(found, X, {"names": ["A", "B", "C"], "at_mm": [0, 8000, 9000]}))
    assert "'B'" in " ".join(gc.model_problems(found, X, {"names": ["A"], "at_mm": [0]}))


def test_columns_are_told_by_their_crossing():
    lines = [{"name": n, "a": np.array([v, -1000.0]), "b": np.array([v, 9000.0])} for n, v in zip("123", (0, 6000, 12000))]
    lines += [{"name": n, "a": np.array([-1000.0, v]), "b": np.array([13000.0, v])} for n, v in zip("AB", (0, 8000))]
    on, off = gc.columns({"C1": (6000.2, 8000), "C2": (12030, 0), "C3": (3000, 0), "C4": (3000, 4000)}, lines)
    assert on == {"C1": "B/2"} and list(off) == ["C2"] and "A/3" in off["C2"] and "30" in off["C2"]


def hall(version="IFC4", prefix="MILLI", grid=True):
    p = Plant(version, prefix)
    res = Resolver(p.ifc, {}, p.aliases)
    for i, x in enumerate(X["at_mm"]):
        for j, y in enumerate(Y["at_mm"]):
            elements.column(p.ifc, res, p.body, {"name": f"C{i}{j}", "container": "$g", "at_mm": [x, y], "height_mm": 2700, "profile": "HEA200"})
    if grid:
        elements.grid_lines(p.ifc, res, p.body, {"name": "Grid", "container": "$g", "x": X, "y": Y})
    return p


def views(p, folder, **spec):
    info = drawings.make(p.ifc, folder, {"views": ["plans", "elevations", "sections"], "scale": 100, **spec}, "t-g1", "t.ifc")
    out = []
    for v in info["views"]:
        root = minidom.parse(str(folder / v["file"])).documentElement
        group = next((g for g in root.childNodes if g.nodeType == 1 and g.getAttribute("class") in ("IfcBuildingStorey", "section")), None)
        if group:
            out.append((v, root, group))
    return out


@pytest.mark.parametrize("version,prefix", KINDS)
def test_every_view_shows_the_lines_it_can(tmp_path, version, prefix):
    p = hall(version, prefix)
    lines, seen = gc.measure(p.ifc), {}
    for v, root, group in views(p, tmp_path):
        plane, page = (np.array(json.loads(group.getAttribute(k))) for k in ("ifc:plane", "ifc:matrix3"))
        assert gc.problems(root, gc.on_paper(lines, v["kind"], plane, page, 100), 100, gc.bare(group), []) == [], v["name"]
        seen[v["name"]] = {n["name"] for n in gc.read(root)}
    assert all(names == {"1", "2", "3", "A", "B"} for n, names in seen.items() if n.startswith("Plan"))
    assert seen["South elevation"] == seen["North elevation"] == {"1", "2", "3"} and seen["East elevation"] == {"A", "B"}


def test_the_sheet_holds_all_of_the_grid(tmp_path):
    for v, root, _ in views(hall(), tmp_path):
        x0, y0, w, h = (float(t) for t in root.getAttribute("viewBox").split())
        for n in gc.read(root):
            x, y, r = n["circle"]
            assert x0 + 5 < x - r and y0 + 5 < y - r and x + r < x0 + w - 5 and y + r < y0 + h - 5, (v["name"], n["name"])


def test_without_a_grid_nothing_is_drawn(tmp_path):
    assert not any(gc.read(root) for _, root, _ in views(hall(grid=False), tmp_path))


def written(root):
    return sorted(float(t.firstChild.data) for c in ("blender-mcp-dim", "blender-mcp-grid-dim") for g in root.getElementsByTagName("g") if g.getAttribute("class") == c
                  for t in g.getElementsByTagName("text"))


def test_bays_are_written_once(tmp_path):
    """Columns on the lines of a grid need no sizes of their own between them, only the size over all of them."""
    plan = next(root for v, root, _ in views(hall(), tmp_path) if v["kind"] == "plan")
    assert written(plan) == [6000, 6000, 8000, 8190, 12000, 12200]  # HEA 200: 190 x 200
    assert "between the grid lines" in "".join(t.firstChild.data for t in plan.getElementsByTagName("text") if t.getAttribute("class") == "blender-mcp-note")


def test_a_column_off_the_lines_keeps_the_columns_own_sizes(tmp_path):
    p = hall()
    elements.column(p.ifc, Resolver(p.ifc, {}, p.aliases), p.body, {"name": "Post", "container": "$g", "at_mm": [3000, 0], "height_mm": 2700, "profile": "HEA200"})
    plan = next(root for v, root, _ in views(p, tmp_path) if v["kind"] == "plan")
    assert written(plan).count(3000) == 2
