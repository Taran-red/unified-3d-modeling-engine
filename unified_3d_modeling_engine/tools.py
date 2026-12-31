"""Extra programs: LibreDWG for DWG, CalculiX and Gmsh to compare our own strength solver with (tests/engine/referee.py).

They aren't in the repository: they have licences of their own (GPL, AGPL) and over 100 MB. `python -m unified_3d_modeling_engine tools install`
fetches them from their makers, on Windows, into tools/ (or UNIFIED_3D_TOOLS). Each file is compared with the size and SHA-256 below before anything
is unpacked. They run as programs of their own. Nothing is fetched without that command, and everything else works without them."""
import hashlib
import io
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from . import system
from .state import ROOT

TOOLS = {
    "libredwg": {"version": "0.15", "url": "https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15-win64.zip",
                 "sha256": "d1470a554df855d6adc6423e6e6dc564ff1ac64506d552c34816ce6b454e23da", "bytes": 13193849,
                 "licence": "GPL-3.0-or-later", "page": "https://github.com/LibreDWG/libredwg", "for": "outputs.dwg: drawings as DWG",
                 "programs": {"dxf2dwg": "dxf2dwg.exe", "dwg2dxf": "dwg2dxf.exe"}, "elsewhere": ["dxf2dwg", "dwg2dxf"]},
    "calculix": {"version": "2.24", "url": "https://www.dhondt.de/calculix_2.24_4win.zip",
                 "sha256": "8c22c627a2e134b988121a9028a4b0c20fa9aa834448c94040c5cefadee49905", "bytes": 46507937,
                 "licence": "GPL-2.0-or-later", "page": "https://www.calculix.de", "for": "development: comparing our own strength solver with it",
                 "programs": {"ccx": "calculix_2.24_4win/ccx_i4_static.exe"}, "elsewhere": ["ccx"]},
    "gmsh": {"version": "5.0.0", "url": "https://gmsh.info/bin/Windows/gmsh-5.0.0-Windows64.zip",
             "sha256": "4e6736340f574497f443704a580425a03613108f22ed5ad2649decb360d9044c", "bytes": 44935303,
             "licence": "AGPL-3.0-or-later", "page": "https://gmsh.info", "for": "development: the mesh for CalculiX",
             "programs": {"gmsh": "gmsh-5.0.0-Windows64/gmsh.exe"}, "elsewhere": ["gmsh"]},
}
INSTALL = "python -m unified_3d_modeling_engine tools install"


def folder() -> Path:
    return Path(os.environ.get("UNIFIED_3D_TOOLS") or ROOT / "tools")


def _home(name) -> Path:
    return folder() / f"{name}-{TOOLS[name]['version']}"


def program(name, exe, which=None) -> str | None:
    """Where one program of a tool is: the installed one, or one on the PATH."""
    here = _home(name) / TOOLS[name]["programs"][exe]
    return str(here) if here.is_file() else (which or shutil.which)(exe)


def status() -> dict:
    """For blender_environment: where each is, or how to get it."""
    out = {}
    for name, t in TOOLS.items():
        found = [program(name, e) for e in t["programs"]]
        out[name] = found[0] if all(found) else f"not installed ({t['for']}). With the user's OK: {INSTALL} {name}"
    return out


def listing() -> str:
    lines = []
    for name, t in TOOLS.items():
        there = all(program(name, e) for e in t["programs"])
        lines += [f"{name} {t['version']}: {t['for']}. {t['licence']}, {t['bytes'] / 1e6:.1f} MB, {'installed' if there else 'not installed'}", f"  {t['url']}"]
    return "\n".join([*lines, f"To fetch them: {INSTALL} [name ...]"])


def _fetch(url) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def _unpack(data, into):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():
            p = PurePosixPath(n.replace("\\", "/"))
            if p.is_absolute() or ".." in p.parts or ":" in n:
                raise OSError(f"the archive would write outside its folder: {n}")
        z.extractall(into)


def install(names=(), fetch=None, platform=None) -> list[str]:
    """Fetch, check and unpack. Returns the names that are there now."""
    names = list(names) or list(TOOLS)
    unknown = [n for n in names if n not in TOOLS]
    if unknown:
        raise OSError(f"no such program: {', '.join(unknown)}. There are {', '.join(TOOLS)}")
    if (platform or system.HERE) != "win32":
        raise OSError("on this system take them from its package manager, so that these are on the PATH: "
                      + ", ".join(e for n in names for e in TOOLS[n]["elsewhere"]))
    for n in names:
        t = TOOLS[n]
        if all((_home(n) / p).is_file() for p in t["programs"].values()):
            continue
        data = (fetch or _fetch)(t["url"])
        if len(data) != t["bytes"] or hashlib.sha256(data).hexdigest() != t["sha256"]:
            raise OSError(f"what {t['url']} gave isn't the file this project knows (size or SHA-256 differs), so nothing was unpacked")
        folder().parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder().parent, prefix="unified-3d-tools-") as tmp:
            _unpack(data, Path(tmp) / n)
            folder().mkdir(exist_ok=True)
            if _home(n).exists():
                raise OSError(f"{_home(n)} is there but incomplete: delete it and try again")
            shutil.move(str(Path(tmp) / n), str(_home(n)))
    return names
