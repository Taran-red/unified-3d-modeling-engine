"""What the check sees on a flow diagram's picture and in its DXF: words or lines that are in the file but can't be seen are found."""
import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "sidecar"), str(ROOT / "blender"), str(ROOT / "tests")]
import check_flow  # noqa: E402
import make_flow  # noqa: E402
from test_flow_rules import JOB  # noqa: E402

from unified_3d_modeling_engine import dxf, render, schema  # noqa: E402


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    folder = tmp_path_factory.mktemp("flow")
    job, problems = schema.prepare(JOB)
    assert problems == []
    (folder / "job.json").write_text(json.dumps(job), encoding="utf-8")
    assert make_flow.main(folder) == 0
    render.render(folder)
    dxf.write(folder)
    return folder


def failed(folder):
    check_flow.main(folder)
    return json.loads((folder / "evidence.json").read_text(encoding="utf-8"))["failed"]


def test_a_sheet_as_made_passes(made):
    assert failed(made) == []


def cover(at, half, colour, wide):
    def fault(folder):
        im = Image.open(folder / "drawings.png").convert("RGB")
        left, top, across, _ = json.loads((folder / "sheet_layout.json").read_text(encoding="utf-8"))[0]["views"]["drawing-flow.svg"]
        scale = across / wide
        x, y = left + at[0] * scale, top + at[1] * scale
        ImageDraw.Draw(im).rectangle((x - half * scale, y - half * scale, x + half * scale, y + half * scale), fill=colour)
        im.save(folder / "drawings.png")
    return fault


def words(folder, old, new):
    text = (folder / "drawing-flow.dxf").read_text(encoding="utf-8")
    assert old in text
    (folder / "drawing-flow.dxf").write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize("which, colour, check", [("4470", "white", "drawing_picture"), ("4470", "black", "drawing_picture"), ("4", "black", "drawing_picture"), ("P-101", "white", "drawing_picture")])
def test_a_word_that_is_hidden_on_the_picture_is_found(made, tmp_path, which, colour, check):
    from xml.dom import minidom

    import flowcheck
    folder = tmp_path / "a"
    shutil.copytree(made, folder)
    root = minidom.parse(str(folder / "drawing-flow.svg")).documentElement
    at, half, *_ = next(b for w, b in flowcheck.on_paper(root)[0] if w == which)
    cover(at, half + 0.5, colour, float(root.getAttribute("viewBox").split()[2]))(folder)
    assert check in failed(folder)


@pytest.mark.parametrize("fault, check", [
    (lambda d: words(d, "4470", "4407"), "drawing_dxf"), (lambda d: (d / "drawings.pdf").unlink(), "drawing_picture"),
    (lambda d: (d / "streams.csv").write_text((d / "streams.csv").read_text(encoding="utf-8").replace("4470", "4407"), encoding="utf-8"), "list"),
    (lambda d: (d / "streams.csv").write_text((d / "streams.csv").read_text(encoding="utf-8").replace("Effluent", "Storage"), encoding="utf-8"), "list")], ids=["dxf", "pdf", "list", "list end"])
def test_a_fault_in_the_other_files_is_found(made, tmp_path, fault, check):
    folder = tmp_path / "a"
    shutil.copytree(made, folder)
    fault(folder)
    assert failed(folder) == [check]
