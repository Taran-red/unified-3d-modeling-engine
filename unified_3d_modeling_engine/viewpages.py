"""The viewers' pages: viewer_drawing.html for DWG and DXF, viewer_model.html for 3D files. Each shows its file inside the chat, where the app knows MCP Apps
(https://github.com/modelcontextprotocol/ext-apps), fetching it in parts, or as a file of its own with everything in it.

What a file says is data: it goes to the page as JSON, and the pages set it as plain text only."""
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

from . import drawview, modelview, render

HERE = Path(__file__).parent
PART = 300_000  # characters in one answer to the page
READ = {".dwg": drawview.build, ".dxf": drawview.build, **{k: modelview.load for k in modelview.KINDS}}


def shell(kind) -> str:
    """The page without a file in it."""
    return (HERE / f"viewer_{kind}.html").read_text(encoding="utf-8").replace("<!--chat-->", f"<script>\nconst KIND = \"{kind}\";\n{(HERE / 'viewer_chat.js').read_text(encoding='utf-8')}</script>", 1)


def page(kind, data: dict) -> str:
    """The page with the file in it, which needs nothing else."""
    said = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return shell(kind).replace('id="data">', f'id="data">{said}', 1)


def ours(path) -> bool:
    """Is this file a page that page() made?"""
    try:
        said = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return any(f'const KIND = "{kind}";' in said for kind in ("drawing", "model")) and 'id="data">' in said


@lru_cache(maxsize=3)
def _text(path, changed, size):
    return json.dumps(READ[Path(path).suffix.lower()](path), ensure_ascii=False, separators=(",", ":"))


def text(path) -> str:
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"there is no file {path}")
    s = path.stat()
    return _text(str(path), s.st_mtime_ns, s.st_size)


def part(path, n=0) -> dict:
    """One part of the file as JSON text, for the page inside the chat."""
    whole = text(path)
    parts = max(1, math.ceil(len(whole) / PART))
    if not 0 <= n < parts:
        raise ValueError(f"part {n} of {parts}")
    return {"part": n, "parts": parts, "text": whole[n * PART:(n + 1) * PART]}


def _drawing(d):
    return {"units": d["units"] or "not said in the file",
            "layouts": [{"name": p["name"], "paper": p["paper"], "size": [round(v, 2) for v in p["size"]], "texts": len(p["texts"])} for p in d["layouts"]],
            "layers": [n["name"] + ("" if n["on"] else " (off)") for n in d["layers"]][:100]}


def _model(d):
    groups = {}
    for t in d["things"]:
        groups.setdefault(t["group"], []).append(t["name"])
    return {"size_mm": [round(v, 1) for v in d["size"]], "triangles": d["triangles"], "things": len(d["things"]),
            "groups": {k: {"count": len(v), "names": v[:8]} for k, v in list(groups.items())[:40]}}


def save(path, folder, out=None) -> dict:
    """Writes the page (to `out`, or into the folder) and a picture of it. Returns what there is to see, and the files."""
    path, folder = Path(path), Path(folder)
    d = json.loads(text(path))
    kind = "model" if path.suffix.lower() in modelview.KINDS else "drawing"
    name = f"{path.stem}-{hashlib.sha256(str(path.resolve()).lower().encode()).hexdigest()[:8]}"
    html = Path(out) if out else folder / f"{name}.html"
    folder.mkdir(parents=True, exist_ok=True)
    html.parent.mkdir(parents=True, exist_ok=True)
    html.write_text(page(kind, d), encoding="utf-8")
    said = {"file": str(path), "page": str(html), **(_model(d) if kind == "model" else _drawing(d))}
    if d["not_shown"]:
        said["not_shown"] = d["not_shown"]
    picture = folder / f"{name}.png"
    try:
        render._headless(["--window-size=1400,900", "--enable-unsafe-swiftshader", f"--screenshot={picture}", html.resolve().as_uri() + "#picture"], picture, 60)
        said["picture"] = str(picture)
    except (OSError, TimeoutError) as e:
        said["no_picture"] = str(e)
    return said
