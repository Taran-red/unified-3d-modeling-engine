"""DWG files by the project's own engine (engine/src/dwg.rs), read back by the reader that shares no code with it (dwgread.py): the sheets of the other
tests, random drawings, and files with something changed in them, which the reader has to refuse. Where LibreDWG is installed it is the referee."""
import random
import re
import subprocess
import sys
from pathlib import Path

import ezdxf
import numpy as np
import pytest

from test_dxf import ROOT, SHEET, dxf
from unified_3d_modeling_engine import dwg, dwgread, system, tools

sys.path.insert(0, str(ROOT / "blender"))
import dxfcheck  # noqa: E402

try:
    OWN = {"kind": "own", "to_dwg": [system.engine()], "to_dxf": []}
except ValueError as e:
    pytest.skip(str(e), allow_module_level=True)
WORDS = ["DN100", "Größe 5 m²", "नमस्ते", "a\\b {c}", "±0.05 Ø12", "50 %", "漢字 😀", "x"]


def alike(a, b):
    if a is None or b is None:
        return a is b
    if isinstance(a, (list, tuple, np.ndarray)):
        return len(a) == len(b) and all(alike(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float, np.number)) and isinstance(b, (int, float, np.number)):
        return abs(a - b) < 1e-6
    return a.lower() == b.lower() if isinstance(a, str) and isinstance(b, str) else a == b


def same(one, two):
    """What differs between two DXF files, in words."""
    a, b = dxfcheck.read(one), dxfcheck.read(two)
    ea, eb = ([e for p in (False, True) for e in x["entities"] if e["paper"] == p] for x in (a, b))
    out = [] if a["units"] == b["units"] and len(ea) == len(eb) else [f"{a['units']} {b['units']} {len(ea)} {len(eb)}"]
    return out + [f"{x['kind']} {k}: {x.get(k)} {y.get(k)}" for x, y in zip(ea, eb) for k in sorted(x.keys() | y.keys()) 
                  if not alike(x.get(k), y.get(k)) and (x["kind"], k) != ("VIEWPORT", "id")]  # a DWG numbers them by their order


def drawing(seed, path):
    """A random drawing of all that the sheets are made of."""
    r = random.Random(seed)
    doc = ezdxf.new("R2010", setup=False)
    doc.units = 4
    doc.styles.add("Arial", font="arial.ttf")
    doc.linetypes.add("DASHED 3", [3.0, 2.0, -1.0])
    layers = ["0"] + [f"Layer {n} é" for n in range(r.randint(1, 5))]
    for n in layers[1:]:
        doc.layers.add(n, color=r.randint(1, 255), lineweight=r.choice([-3, 13, 25, 50]))
    v = lambda: r.choice([0.0, 1.0, r.uniform(-1e5, 1e5), float(r.randint(-300, 300))])  # noqa: E731
    for space in (doc.modelspace(), doc.paperspace()):
        for _ in range(r.randint(0, 120)):
            own = {"layer": r.choice(layers), "color": r.choice([256, 7, 1, 250]), "lineweight": r.choice([-1, 18, 35]), "linetype": r.choice(["ByLayer", "DASHED 3"])}
            kind = r.choice("LLLCHTM")
            if kind == "L":
                bent = r.random() < 0.4
                space.add_lwpolyline([(v(), v(), r.uniform(-1, 1) if bent else 0.0) for _ in range(r.randint(2, 40))], format="xyb", close=r.random() < 0.5,
                                     dxfattribs=own | {"flags": r.choice([0, 128])})
            elif kind == "C":
                space.add_circle((v(), v()), r.uniform(0.1, 500), dxfattribs=own)
            elif kind == "H":
                h = space.add_hatch(color=own["color"], dxfattribs={"layer": own["layer"]})
                for n in range(r.randint(1, 3)):
                    h.paths.add_polyline_path([(v(), v()) for _ in range(r.randint(3, 9))], is_closed=True, flags=1 if n == 0 else 16)
            elif kind == "T":
                t = space.add_text(r.choice(WORDS), height=r.uniform(0.5, 300), dxfattribs=own | {
                    "style": r.choice(["Arial", "Standard"]), "rotation": r.choice([0, 90, r.uniform(0, 360)]), "oblique": r.choice([0, 15]), "width": r.choice([1.0, 0.8])})
                t.dxf.halign, t.dxf.valign = r.choice([0, 1, 2]), r.choice([0, 2])
                t.dxf.insert = t.dxf.align_point = (v(), v())
            else:
                space.add_mtext(r.choice(["A", "3500", "é 5"]), dxfattribs=own | {"style": "Arial", "char_height": r.uniform(1, 300), "attachment_point": r.randint(4, 6),
                                                                                "insert": (v(), v()), "rotation": r.choice([0, 90, 30])})
    doc.saveas(path)
    return path


@pytest.mark.parametrize("seed", range(12))
def test_random_drawings_come_back_the_same(tmp_path, seed):
    a = drawing(seed, tmp_path / "drawing-a.dxf")
    assert dwg.write(tmp_path, OWN) == ["drawing-a.dwg"]
    assert not same(a, tmp_path / dwg.BACK / a.name)


def test_a_sheet_comes_back_the_same(tmp_path):
    for n in ("drawing-plan", "drawing-section a"):
        (tmp_path / f"{n}.svg").write_text(SHEET, encoding="utf-8")
    dxf.write(tmp_path)
    assert len(dwg.write(tmp_path, OWN)) == 2
    for n in ("drawing-plan", "drawing-section a"):
        assert (tmp_path / f"{n}.dwg").read_bytes()[:6] == b"AC1015"
        assert not same(tmp_path / f"{n}.dxf", tmp_path / dwg.BACK / f"{n}.dxf")


def test_only_the_files_asked_for(tmp_path):
    drawing(1, tmp_path / "drawing-a.dxf")
    b = drawing(2, tmp_path / "other.dxf")
    assert dwg.write(tmp_path, OWN, files=[b]) == ["other.dwg"]
    assert not (tmp_path / "drawing-a.dwg").exists() and not same(b, tmp_path / dwg.BACK / "other.dxf")


def test_it_needs_no_converter(monkeypatch):
    monkeypatch.delenv("UNIFIED_3D_DWG_CONVERTER", raising=False)
    assert dwg.find({}, lambda n: None, [])["kind"] == "own"


def test_the_same_drawing_gives_the_same_file(tmp_path):
    a = drawing(3, tmp_path / "drawing-a.dxf")
    dwg.write(tmp_path, OWN)
    first = a.with_suffix(".dwg").read_bytes()
    dwg.write(tmp_path, OWN)
    assert a.with_suffix(".dwg").read_bytes() == first


def test_what_it_does_not_know_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(dwg, "installed", lambda *a, **k: None)  # a converter would step in
    doc = ezdxf.new("R2010")
    doc.modelspace().add_ray((0, 0), (5, 0))
    doc.saveas(tmp_path / "drawing-a.dxf")
    with pytest.raises(OSError, match="RAY"):
        dwg.write(tmp_path, OWN)


def test_a_changed_file_is_refused(tmp_path):
    """One bit turned over anywhere that means something is noticed."""
    a = drawing(5, tmp_path / "drawing-a.dxf")
    dwg.write(tmp_path, OWN)
    good, r, missed = a.with_suffix(".dwg").read_bytes(), random.Random(1), []
    first = dwgread.read(a.with_suffix(".dwg"))
    bad = tmp_path / "bad.dwg"
    for _ in range(150):
        i = r.randrange(len(good))
        bad.write_bytes(good[:i] + bytes([good[i] ^ 1 << r.randrange(8)]) + good[i + 1:])
        try:
            if dwgread.read(bad) != first:
                missed.append(i)
        except ValueError:
            pass
    assert not missed


def test_the_reader_notices_wrong_drawings(tmp_path):
    """The comparison the verifier makes says when a line, a word or a layer differs."""
    a = drawing(7, tmp_path / "drawing-a.dxf")
    dwg.write(tmp_path, OWN)
    back = tmp_path / dwg.BACK / a.name
    for change in (lambda d: d.modelspace().query("LWPOLYLINE")[0].translate(0.01, 0, 0), lambda d: d.modelspace().query("LWPOLYLINE")[0].destroy(),
                   lambda d: setattr(d.modelspace().query("TEXT")[0].dxf, "text", "DN80"), lambda d: setattr(d.modelspace()[0].dxf, "layer", "Other")):
        doc = ezdxf.readfile(a)
        change(doc)
        doc.modelspace().purge()
        doc.saveas(tmp_path / "other.dxf")
        assert same(tmp_path / "other.dxf", back)


REFEREE = tools.program("libredwg", "dwg2dxf")


@pytest.mark.skipif(not REFEREE, reason="LibreDWG isn't installed")
@pytest.mark.parametrize("seed", [20, 21, 22, 23])
def test_libredwg_reads_the_same(tmp_path, seed):
    a = drawing(seed, tmp_path / "drawing-a.dxf")
    dwg.write(tmp_path, OWN)
    out = tmp_path / "libre.dxf"
    said = subprocess.run([REFEREE, "-y", "-o", str(out), str(a.with_suffix(".dwg"))], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert "ERROR" not in said.stderr + said.stdout and out.is_file()
    # it writes the code page of Windows, and characters beyond it by their number
    units = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), out.read_bytes().decode("cp1252"))
    out.write_text(units.encode("utf-16", "surrogatepass").decode("utf-16"), encoding="utf-8", newline="")
    # it writes the angle of an MTEXT as a direction, which dxfcheck doesn't read
    assert not [w for w in same(a, out) if not re.match("MTEXT (angle|at)", w)]
