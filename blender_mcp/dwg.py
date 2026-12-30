"""The DXF drawings of a job also as DWG, by a converter that the user has installed: ODA File Converter (free, not open source), or LibreDWG's
dxf2dwg and dwg2dxf (open source). Neither comes with Blender MCP, and nothing else needs them.

DWG has no public description, so the only check that says something is to convert each file back: the verifier compares what comes back with the
sheet as it does the DXF itself. BLENDER_MCP_DWG_CONVERTER says where the converter is when it isn't in its usual place."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import system

BACK = "dwg_readback"
VERSION = "ACAD2010"  # as the DXF files; AutoCAD 2010 and everything since opens it
LIMIT = 300  # seconds for all sheets
HELP = ("outputs.dwg needs a converter on this computer: ODA File Converter (free, from opendesign.com) or LibreDWG's dxf2dwg and dwg2dxf on the PATH. "
        "Install one, or say where it is in BLENDER_MCP_DWG_CONVERTER. The DXF files are written without it, and AutoCAD opens those too")


def _is(path) -> dict | None:
    path = Path(path)
    if path.stem.lower() == "dxf2dwg":
        back = path.with_name("dwg2dxf" + path.suffix)
        return {"kind": "libredwg", "to_dwg": [str(path)], "to_dxf": [str(back)]}
    return {"kind": "oda", "to_dwg": [str(path)], "to_dxf": [str(path)]}


def find(env=os.environ, platform=sys.platform, which=shutil.which, places=None) -> dict | None:
    """The converter to use, or None."""
    if env.get("BLENDER_MCP_DWG_CONVERTER"):
        return _is(env["BLENDER_MCP_DWG_CONVERTER"])
    if places is None:
        places = [Path(env.get("ProgramFiles", r"C:\Program Files")) / "ODA"] if platform == "win32" else []
    found = [p for base in places for p in sorted(Path(base).glob("ODAFileConverter*/ODAFileConverter.exe"))]
    if found:
        return _is(found[-1])
    if platform == "darwin" and Path("/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter").is_file():
        return _is("/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter")
    if which("ODAFileConverter"):
        return _is(which("ODAFileConverter"))
    if which("dxf2dwg") and which("dwg2dxf"):
        return {"kind": "libredwg", "to_dwg": [which("dxf2dwg")], "to_dxf": [which("dwg2dxf")]}
    return None


def problems(job) -> list[str]:
    """Why a job that asks for DWG can't have it here."""
    out = job.get("outputs") if isinstance(job, dict) else None
    if not isinstance(out, dict) or not out.get("dwg"):
        return []
    if not (out.get("drawings") or out.get("drawing")):
        return ["outputs.dwg turns the job's drawings into DWG, and it asks for no drawings"]
    return [] if find() else [HELP]


def _run(command):
    hidden = {}
    if sys.platform == "win32":  # it has a window of its own
        hidden["startupinfo"] = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0)
    done = subprocess.run(command, capture_output=True, timeout=LIMIT, stdin=subprocess.DEVNULL, creationflags=system.NO_WINDOW, **hidden)
    return (done.stdout + done.stderr).decode("utf-8", "replace").strip()[-300:]


def _convert(files, out, to, tool):
    """Every file of one kind as the other ("DWG" or "DXF") in the folder out."""
    said = ""
    with tempfile.TemporaryDirectory(prefix="blender-mcp-dwg-") as tmp:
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


def write(folder: Path, tool=None) -> list[str]:
    """A DWG beside every drawing-*.dxf of the folder, and what it says when it is turned back, in BACK. Returns the names of the DWG files."""
    folder, tool = Path(folder), tool or find()
    if tool is None:
        raise OSError(HELP)
    drawings = sorted(folder.glob("drawing-*.dxf"))
    if not drawings:
        raise OSError("there is no DXF to convert")
    _convert(drawings, folder, "DWG", tool)
    back = folder / BACK
    back.mkdir(exist_ok=True)
    _convert([f.with_suffix(".dwg") for f in drawings], back, "DXF", tool)
    return [f.with_suffix(".dwg").name for f in drawings]
