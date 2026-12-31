"""Checks a drawn electrical diagram in a fresh process: `python -I check_electrical.py <attempt folder>`. Reads the sheets, their picture, their DXF files and
the four lists back, operates the circuits as they are drawn, and writes evidence.json."""
import json
import math
import sys
from pathlib import Path
from xml.dom import minidom

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import elecdrawing  # noqa: E402
import sheetcheck  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parent.parent / "blender"))
import drawcheck  # noqa: E402

MOST = 12
EDGE = 0.3  # mm of paper round a word that is measured with it


def _along(pts):
    return [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(pts, pts[1:]) for n in [max(1, int(math.dist(a, b)))] for t in np.linspace(0, 1, n + 1)]


def on_paper(s):
    """The words and the points of lines that must show on a sheet's picture."""
    flat = np.array([1.0, 0.0])
    words = [(w.said, (np.array([(w.box[0] + w.box[2]) / 2, w.y]), (w.box[2] - w.box[0]) / 2 + EDGE, 0.36 * w.size + EDGE, flat)) for w in s.words]
    points = [p for q in [*s.wires, *s.rules] for p in _along(q)] + [p for q in s.symbols for line in q.lines for p in _along(line)]
    points += [(x + r * math.cos(k / 5), y + r * math.sin(k / 5)) for q in s.symbols for x, y, r in q.rings for k in range(31)]
    return words, np.array(points)


def check(folder, job, reader=elecdrawing):
    out = reader.check(folder, job)
    asked = job["outputs"]["drawing"].get("title_block", {}) if isinstance(job["outputs"]["drawing"], dict) else {}
    block, sheet, files, titles = [], [], {}, {}
    for file in sorted(folder.glob("drawing-*.svg")):
        root = minidom.parse(str(file)).documentElement
        s = reader.Sheet(file.name, root)
        block += [f"sheet {s.number}: the title block says {k} {s.fields.get(k) or 'nothing'}, not {v}" for k, v in asked.items() if s.fields.get(k) != v]
        title = s.fields.get("title")
        if not title or title in titles:
            block.append(f"sheet {s.number}: " + (f"it has the title of sheet {titles[title]}" if title else "it has no title"))
        titles[title] = s.number
        sheet += [f"sheet {s.number}: {p}" for p in drawcheck.sheet_problems(root, "A3")]
        got = sheetcheck.files(file, root, *on_paper(s), None, "diagram's")
        for k, (problems, _) in got.items():  # drawing_picture, drawing_dxf, and drawing_dwg when it is asked for
            files.setdefault(k, ([], {}))[0].extend(f"sheet {s.number}: {p}" for p in problems)
    return out | {"title_block": (block, {}), "sheet": (sheet, {"paper": "A3"})} | files


def main(folder, check=check):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    checks = {k: {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **more} for k, (problems, more) in check(folder, job).items()}
    failed = [k for k, c in checks.items() if not c["ok"]]
    (folder / "evidence.json").write_text(json.dumps({"status": "FAIL" if failed else "PASS", "checks": checks, "failed": failed}, indent=1), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
