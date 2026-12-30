"""Draws a flow diagram job: `python -I make_flow.py <attempt folder>` reads job.json there and writes drawing-flow.svg, streams.csv and native.json."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowsheet  # noqa: E402


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    try:
        (folder / "drawing-flow.svg").write_text(flowsheet.sheet(job), encoding="utf-8")
        flowsheet.write_table(job, folder / "streams.csv")
        out = {"status": "PASS", "stage": "complete", "drawings": {"views": [{"name": job["diagram"]["name"], "file": "drawing-flow.svg", "kind": "flow"}]}}
    except ValueError as exc:
        out = {"status": "ERROR", "stage": "drawing", "error": str(exc)}
    (folder / "native.json").write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
