"""The DXF drawings of a job also as DWG, by the project's own engine (engine/src/dwg.rs), as files of AutoCAD 2000, which it and everything since opens.

Each file is read back by a reader that shares no code with the engine (dwgread.py), and the verifier compares what comes back with the sheet as it
does the DXF itself. An installed converter can take the engine's place: ODA File Converter (free, not open source) or LibreDWG's dxf2dwg and dwg2dxf
(open source), named in UNIFIED_3D_DWG_CONVERTER, or found by itself on a system that the engine hasn't been built for."""
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from . import dwgread, system, tools

BACK = "dwg_readback"
VERSION = "ACAD2010"  # what ODA File Converter is asked for, as the DXF files
LIMIT = 300  # seconds for all sheets
HELP = ("outputs.dwg needs the project's engine, which comes built for Windows; on another system install Rust, then `cargo build --release` in engine/. "
        f"A converter works too: {tools.INSTALL} libredwg, or ODA File Converter. The DXF files are written without any of them, and AutoCAD opens those")


def _is(path) -> dict | None:
    path = Path(path)
    if path.stem.lower() == "dxf2dwg":
        back = path.with_name("dwg2dxf" + path.suffix)
        return {"kind": "libredwg", "to_dwg": [str(path)], "to_dxf": [str(back)]}
    return {"kind": "oda", "to_dwg": [str(path)], "to_dxf": [str(path)]}


def find(env=os.environ, which=shutil.which, places=None, engine=system.engine) -> dict | None:
    """What makes the files: a converter that was asked for, the project's own engine, a converter that is there, or None."""
    if env.get("UNIFIED_3D_DWG_CONVERTER"):
        return _is(env["UNIFIED_3D_DWG_CONVERTER"])
    try:
        return {"kind": "own", "to_dwg": [engine()], "to_dxf": []}
    except ValueError:
        return installed(env, which, places)  # not built for this system


def installed(env=os.environ, which=shutil.which, places=None) -> dict | None:
    """A converter that is on this computer, or None."""
    found = system.dwg_converters(env=env) if places is None else places
    if found:
        return _is(found[0])
    if which("ODAFileConverter"):
        return _is(which("ODAFileConverter"))
    both = [tools.program("libredwg", e, which) for e in ("dxf2dwg", "dwg2dxf")]
    if all(both):
        return {"kind": "libredwg", "to_dwg": both[:1], "to_dxf": both[1:]}
    return None


def problems(job) -> list[str]:
    """Why a job that asks for DWG can't have it here."""
    out = job.get("outputs") if isinstance(job, dict) else None
    if not isinstance(out, dict) or not out.get("dwg"):
        return []
    if not (out.get("drawings") or out.get("drawing") or job.get("document_type") == "drafting"):
        return ["outputs.dwg turns the job's drawings into DWG, and it asks for no drawings"]
    return [] if find() else [HELP]


def _run(command):
    done = subprocess.run(command, capture_output=True, timeout=LIMIT, stdin=subprocess.DEVNULL, creationflags=system.NO_WINDOW, **system.hidden())
    return (done.stdout + done.stderr).decode("utf-8", "replace").strip()[-300:]


def _convert(files, out, to, tool):
    """Every file of one kind as the other ("DWG" or "DXF") in the folder out."""
    said = ""
    with tempfile.TemporaryDirectory(prefix="unified-3d-dwg-") as tmp:
        if tool["kind"] == "oda":  # it takes folders
            src, made = Path(tmp) / "in", Path(tmp) / "out"
            src.mkdir()
            made.mkdir()
            for f in files:
                shutil.copy(f, src / f.name)
            said = _run([*tool["to_dwg" if to == "DWG" else "to_dxf"], str(src), str(made), VERSION, to, "0", "1", f"*{files[0].suffix}"])
        else:
            made = Path(tmp)
            for f in files:
                said = _run([*tool["to_dwg" if to == "DWG" else "to_dxf"], "-y", "-o", str(made / f"{f.stem}.{to.lower()}"), str(f)]) or said
        for f in files:
            got = made / f"{f.stem}.{to.lower()}"
            if not got.is_file() or not got.stat().st_size:
                raise OSError(f"the converter made no {got.name}" + (f": {said}" if said else ""))
            shutil.copy(got, out / got.name)


def _whole(source, out):
    """Any 2D drawing as the engine takes it: a DXF of 2010, with the tables and layouts that old files leave out."""
    from ezdxf import recover
    doc, _ = recover.readfile(source)
    doc.dxfversion = "R2010"
    for sheet in (p for p in doc.layouts if not p.is_modelspace):
        ports = list(sheet.query("VIEWPORT"))
        itself = next((v for v in ports if v.dxf.get("id") == 1), None)
        if ports and itself is None:  # the first in a DWG stands for the sheet itself, and would hide what it shows
            itself = sheet.add_viewport((210, 148.5), (462, 326.7), (210, 148.5), 326.7)
            itself.dxf.id, itself.dxf.status = 1, 1
        if itself is not None:
            sheet.entity_space.entities.sort(key=lambda e: e is not itself)
    doc.saveas(out)


def write(folder: Path, tool=None, files=None) -> list[str]:
    """A DWG beside every drawing-*.dxf of the folder (or beside `files`), and what it says when it is turned back, in BACK. Returns the names of the DWG files."""
    folder, tool = Path(folder), tool or find()
    if tool is None:
        raise OSError(HELP)
    drawings = files or sorted(folder.glob("drawing-*.dxf"))
    if not drawings:
        raise OSError("there is no DXF to convert")
    back = folder / BACK
    back.mkdir(exist_ok=True)
    if tool["kind"] == "own":
        for f in drawings:
            made = f.with_suffix(".dwg")
            made.unlink(missing_ok=True)
            with tempfile.TemporaryDirectory(prefix="unified-3d-dwg-") as tmp:
                source = f
                if files:  # a drawing that may be someone else's
                    source = Path(tmp) / f.name
                    _whole(f, source)
                said = _run([*tool["to_dwg"], "dwg", str(source), str(made)]).replace(tmp + os.sep, "")
            if said or not made.is_file():
                if other := installed():
                    return write(folder, other, files)
                raise OSError(f"the engine made no {made.name}: {said}")
            try:
                dwgread.to_dxf(made, back / f.name)
            except (ValueError, IndexError, struct.error) as e:
                raise OSError(f"{made.name} can't be read back: {e}") from e
        return [f.with_suffix(".dwg").name for f in drawings]
    _convert(drawings, folder, "DWG", tool)
    _convert([f.with_suffix(".dwg") for f in drawings], back, "DXF", tool)
    return [f.with_suffix(".dwg").name for f in drawings]
