"""Checks a drawn flow diagram in a fresh process: `python -I check_flow.py <attempt folder>`. Reads the sheet, its picture, its DXF and streams.csv back and
writes evidence.json."""
import csv
import json
import sys
from pathlib import Path
from xml.dom import minidom

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowcheck  # noqa: E402
import sheetcheck  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parent.parent / "blender"))
import drawcheck  # noqa: E402

MOST = 12


def stream_list(folder, said, job):
    """streams.csv says what the table on the sheet says, and where each stream comes from and goes to."""
    file = folder / "streams.csv"
    if not file.is_file():
        return ["there is no streams.csv"]
    with open(file, encoding="utf-8", newline="") as f:
        rows = {r.pop("Stream"): r for r in csv.DictReader(f)}
    out = [f"streams.csv {'lacks' if n in said else 'has'} stream {n}, unlike the table" for n in said.keys() ^ rows.keys()]
    for s in job["streams"]:
        row = dict(rows.get(s["number"], {}))
        ends = [row.pop(k, None) for k in ("From", "To")]
        if row and ends != [s[w].get("equipment", s[w].get("sheet")) for w in ("from", "to")]:
            out.append(f"streams.csv: stream {s['number']} runs from {ends[0]} to {ends[1]}")
        if row and row != said.get(s["number"]):
            out.append(f"streams.csv and the table say different things about stream {s['number']}")
    return out


def check(folder, job):
    file, out = folder / "drawing-flow.svg", {}
    if not file.is_file():
        return {"diagram": (["there is no drawing-flow.svg"], {})}
    root = minidom.parse(str(file)).documentElement
    asked = job["outputs"]["drawing"] if isinstance(job["outputs"]["drawing"], dict) else {}
    out = {k: (v, {}) for k, v in flowcheck.problems(root, job).items()}
    said = flowcheck.table(root)[0]
    done, left = flowcheck.balance(said, job)[1], flowcheck.left_open(said, job)
    out["balance"] = (out["balance"][0], {"added_up": done, **({"warnings": left} if left else {})})
    size = asked.get("paper")
    named = drawcheck.paper_name(root)
    small = [f"the sheet is {named}, smaller than {size}"] if size and int(named[1]) > int(size[1]) else []
    out["sheet"] = (drawcheck.sheet_problems(root, None) + small, {"paper": named})
    out |= sheetcheck.files(file, root, *flowcheck.on_paper(root), None, "diagram's")
    out["list"] = (stream_list(folder, said, job), {"streams": len(said)})
    return out


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    checks = {k: {"ok": not problems, "problems": problems[:MOST], **({"found": len(problems)} if len(problems) > MOST else {}), **more} for k, (problems, more) in check(folder, job).items()}
    failed = [k for k, c in checks.items() if not c["ok"]]
    (folder / "evidence.json").write_text(json.dumps({"status": "FAIL" if failed else "PASS", "checks": checks, "failed": failed}, indent=1), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
