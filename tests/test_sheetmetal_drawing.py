"""The drawing of a bent part: its flat pattern with sizes and numbered bends, the bend table, and views of the part when it is bent."""
import copy
import json
import re
from xml.dom import minidom

import pytest
from test_sheetmetal import ALL, BOX, job, made, random_job, ready, refused

import bentcheck
import sheetcheck  # noqa: F401  puts the folder of drawcheck on the path
import drawcheck
import drawingcheck


def drawn(asked, folder, drawing=True):
    asked = copy.deepcopy(asked)
    asked["outputs"]["drawing"] = drawing
    folder = made(asked, folder)
    return folder, ready(asked)


def body(folder):
    from build123d import import_step
    return drawingcheck.Body(import_step(str(folder / "part.step")).solids()[0])


def wrong(folder, asked, svg=None, part=None):
    import check_sheet
    svg = svg or (folder / "drawing-part.svg").read_text(encoding="utf-8")
    found = bentcheck.check(svg, part or body(folder), asked, check_sheet.unfold(asked))
    return {"problems": found["problems"] + drawcheck.sheet_problems(minidom.parseString(svg.encode("utf-8")).documentElement, None)}


@pytest.mark.parametrize("name", ALL)
def test_sheets_are_right(name, tmp_path):
    folder, asked = drawn(job(ALL[name]), tmp_path / "a", {"title_block": {"drawn_by": "T"}, "general_tolerance": "ISO 2768-m"})
    assert wrong(folder, asked)["problems"] == []
    svg = (folder / "drawing-part.svg").read_text(encoding="utf-8")
    assert svg.count('class="u3d-bend-row"') == len(ALL[name]) - 1 and "DIN 6935" in svg and "part-flat.dxf" in svg


@pytest.mark.parametrize("seed", (3, 8))
def test_sheets_of_random_parts(seed, tmp_path):
    assert wrong(*drawn(random_job(seed), tmp_path / "a", {"projection": "third"}))["problems"] == []


@pytest.mark.parametrize("seed", (7007, 9106, 33303))
def test_numbers_and_names_have_their_place(seed, tmp_path):
    assert wrong(*drawn(random_job(seed), tmp_path / "a"))["problems"] == []


def test_a_long_file_name_fits_the_table(tmp_path):
    asked = job(BOX)
    asked["outputs"] = {"model": "lower-left-corner-bracket-for-the-outdoor-cabinet.step", "drawing": True}
    asked["sheet"]["k_factor"] = 0.4
    (tmp_path / "job.json").write_text(json.dumps(ready(asked)), encoding="utf-8")
    import make_sheet
    from build123d import import_step
    assert make_sheet.main(tmp_path) == 0
    solid = import_step(str(tmp_path / asked["outputs"]["model"])).solids()[0]
    assert wrong(tmp_path, ready(asked), part=drawingcheck.Body(solid))["problems"] == []


def test_anything_left_out_is_noticed(tmp_path):
    """On a part nobody looked at: every size, mark, bend, outline, row and heading in turn, and each of their lines."""
    folder, asked = drawn(random_job(6), tmp_path / "a")
    svg, part = (folder / "drawing-part.svg").read_text(encoding="utf-8"), body(folder)
    kinds = ("u3d-part-dim", "u3d-bend-number", "u3d-bend-up", "u3d-bend-down", "u3d-flat-cut", "u3d-bend-row", "u3d-bend-list", "u3d-part-names")
    count, missed = 0, []
    while True:
        root = minidom.parseString(svg.encode("utf-8")).documentElement
        things = [e for g in root.getElementsByTagName("g") if g.getAttribute("class") in kinds for e in g.childNodes if e.nodeName in ("path", "text")]
        if count == len(things):
            break
        e = things[count]
        said = f"{e.parentNode.getAttribute('class')} {e.nodeName} {e.getAttribute('d')[:40]}"
        e.parentNode.removeChild(e)
        count += 1
        if not wrong(folder, asked, root.toxml(), part)["problems"]:
            missed.append(said)
    assert count > 60 and missed == []


def test_a_scale_that_doesnt_fit_is_refused(tmp_path):
    asked = job(BOX)
    asked["outputs"]["drawing"] = {"paper": "A4", "scale": "10:1"}
    (tmp_path / "job.json").write_text(json.dumps(ready(asked)), encoding="utf-8")
    import make_sheet
    assert make_sheet.main(tmp_path) == 1 and "A4" in json.loads((tmp_path / "native.json").read_text(encoding="utf-8"))["error"]
    asked["outputs"]["drawing"] = {"paper": "A9"}
    refused(asked, "drawing")


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    folder, asked = drawn(job(BOX), tmp_path_factory.mktemp("box") / "a")
    return folder, asked, (folder / "drawing-part.svg").read_text(encoding="utf-8"), body(folder)


def group(svg, cls, change, n=0):
    """The sheet with the n-th thing of this class changed."""
    at = [m.start() for m in re.finditer(f'<g class="{cls}"', svg)][n]
    end = svg.index("</g>", at) + 4
    return svg[:at] + change(svg[at:end]) + svg[end:]


def shift(markup, by=1.5):
    return re.sub(r'(\d+\.\d+),(\d+\.\d+)', lambda m: f"{float(m[1]) + by:.3f},{float(m[2]):.3f}", markup)


FAULTS = {"a size says something else": lambda s: re.sub(r'(<g class="u3d-part-dim">.*?<text[^>]*>)[\d.]+', r"\g<1>77", s, count=1),
          "a size is left out": lambda s: group(s, "u3d-part-dim", lambda g: ""), "the last size is left out": lambda s: group(s, "u3d-part-dim", lambda g: "", -1),
          "a bend line moved": lambda s: group(s, "u3d-bend-up", shift), "a bend line left out": lambda s: group(s, "u3d-bend-up", lambda g: ""),
          "a bend the other way": lambda s: s.replace('class="u3d-bend-up"', 'class="u3d-bend-down"', 1), "a number left out": lambda s: group(s, "u3d-bend-number", lambda g: ""),
          "a wrong number": lambda s: group(s, "u3d-bend-number", lambda g: g.replace(">1 ", ">2 ")), "a wrong angle at a bend": lambda s: group(s, "u3d-bend-number", lambda g: g.replace("90°", "80°")),
          "a row left out": lambda s: group(s, "u3d-bend-row", lambda g: ""), "a wrong row": lambda s: group(s, "u3d-bend-row", lambda g: g.replace(">90<", ">45<")),
          "a hole left out": lambda s: group(s, "u3d-flat-cut", lambda g: "", 1), "a hole moved": lambda s: group(s, "u3d-flat-cut", shift, 1),
          "a line of the bent part left out": lambda s: re.sub(r'(<g class="u3d-part-lines">)<path[^>]*/>', r"\1", s, count=1), "another rule named": lambda s: s.replace("DIN 6935", "K = 0.4"),
          # found by random changes on other parts
          "a hidden line left out": lambda s: re.sub(r'(<g class="u3d-part-hidden">)<path[^>]*/>', r"\1", s), "a heading left out": lambda s: re.sub(r'<text class="label"[^>]*>Length</text>', "", s),
          "two headings changed": lambda s: s.replace(">Length<", ">Q<").replace(">Allowance<", ">Length<").replace(">Q<", ">Allowance<"), "a cell in the next column": lambda s: cell(s, "angle", 17),
          "a cell in the next row": lambda s: cell(s, "angle", 0, 5), "a ruled line left out": lambda s: re.sub(r'(<g class="u3d-bend-list">.*?)<path d="[^"]*"/>', r"\1", s, count=1),
          "a size without its line": lambda s: re.sub(r'<path class="l"[^>]*/>', "", s, count=1), "a size without a thin line": lambda s: re.sub(r'<path class="w"[^>]*/>', "", s, count=1),
          "a size without its number": lambda s: group(s, "u3d-part-dim", lambda g: re.sub(r"<text.*?</text>", "", g)), "a slanting size line": lambda s: re.sub(r'(<path class="l" d="M[\d.]+,)([\d.]+)', lambda m: f"{m[1]}{float(m[2]) + 2:.3f}", s, count=1),
          "a bent arrow": lambda s: re.sub(r'(<path class="a" d="M[\d.,]+ L)([\d.]+)', lambda m: f"{m[1]}{float(m[2]) + 1:.3f}", s, count=1),
          "no outline at all": lambda s: re.sub(r'<g class="u3d-flat-cut">.*?</g>', "", s), "a short dashed line that means nothing": lambda s: s.replace('<g class="u3d-part-hidden">', '<g class="u3d-part-hidden"><path d="M250.000,60.000 L250.000,60.600"/>', 1),
          "a view named wrongly": lambda s: s.replace(">Front<", ">Q<").replace(">Top<", ">Front<").replace(">Q<", ">Top<")}


def cell(s, col, dx, dy=0):
    return re.sub(rf'(data-col="{col}"[^>]*x=")([\d.]+)(" y=")([\d.]+)', lambda m: f"{m[1]}{float(m[2]) + dx:.2f}{m[3]}{float(m[4]) - dy:.2f}", s, count=1)


@pytest.mark.parametrize("name", FAULTS)
def test_a_wrong_sheet_is_noticed(name, box):
    folder, asked, svg, part = box
    changed = FAULTS[name](svg)
    assert changed != svg
    assert wrong(folder, asked, changed, part)["problems"]
