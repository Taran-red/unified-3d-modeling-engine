"""What a part's and an assembly's sheet have in common for the check: does its picture show it, and does its DXF say the same?"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).resolve().parent.parent / "blender"))


def files(file, root, words, lines, scale, what):
    """{"drawing_picture": (problems, {}), "drawing_dxf": (problems, {})}. file: the sheet's SVG, root: the same, read; words, lines: what must show on the picture; scale: None for a sheet without one; what: "part's", "assembly's"."""
    import drawcheck
    import dxfcheck
    import pipeplancheck
    from PIL import Image
    folder, out, gray, px, wrong = file.parent, {}, None, None, []
    if (folder / "render_error.json").is_file():
        wrong.append("rendering failed: " + json.loads((folder / "render_error.json").read_text(encoding="utf-8"))["error"])
    elif not (folder / "drawings.png").is_file() or not (folder / "drawings.pdf").is_file():
        wrong.append("drawings.png or drawings.pdf is missing")
    else:
        layout = json.loads((folder / "sheet_layout.json").read_text(encoding="utf-8"))
        gray, boxes, _ = drawcheck.stack(layout, lambda name: np.asarray(Image.open(folder / name).convert("L"), np.float32) / 255)
        (left, top, wide, _), paper = boxes[file.name], float(root.getAttribute("viewBox").split()[2])
        px = lambda q: (left + q[0] * wide / paper, top + q[1] * wide / paper)  # noqa: E731
        wrong += [f"{said!r} can't be read on the rendered sheet" for said, box in words if not 0.04 < pipeplancheck.word_ink(gray, px, box) < 0.7]
        shown = pipeplancheck.ink(gray, px, lines)
        if shown < 0.98:
            wrong.append(f"only {shown:.0%} of the {what} lines show on the rendered sheet")
    out["drawing_picture"] = (wrong, {})

    asked = json.loads((folder / "job.json").read_text(encoding="utf-8"))["outputs"] if (folder / "job.json").is_file() else {}
    for kind, dxf in (("dxf", file.with_suffix(".dxf")), *([("dwg", folder / "dwg_readback" / file.with_suffix(".dxf").name)] if asked.get("dwg") else [])):
        wrong = []  # a DWG is judged by what it says when the converter turns it back
        if (folder / f"{kind}_error.json").is_file():
            wrong.append(f"writing the {kind.upper()} failed: " + json.loads((folder / f"{kind}_error.json").read_text(encoding="utf-8"))["error"])
        elif not dxf.is_file() or not file.with_suffix(f".{kind}").is_file():
            wrong.append(f"there is no {file.with_suffix(f'.{kind}').name}")
        else:
            high = float(root.getAttribute("viewBox").split()[3])
            wrong += dxfcheck.problems(root, dxfcheck.read(dxf), (lambda p: (p[0] * scale, high - p[1] * scale)) if scale else None, 1 / scale if scale else 1.0, gray, px)
        out[f"drawing_{kind}"] = (wrong, {})
    return out
