"""Draws an electrical diagram job: `python -I make_electrical.py <attempt folder>` reads job.json there and writes a drawing-*.svg for each sheet, wires.csv,
terminals.csv, cables.csv, parts.csv and native.json."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import elecnet  # noqa: E402
import elecsheet  # noqa: E402


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    try:
        net = elecnet.build(job)
        views = []
        for s in elecsheet.sheets(job, net):
            (folder / s["file"]).write_text(s["svg"], encoding="utf-8")
            views.append({k: s[k] for k in ("name", "file", "kind")})
        elecsheet.write_lists(net, folder)
        out = {"status": "PASS", "stage": "complete", "drawings": {"views": views}}
    except ValueError as exc:
        out = {"status": "ERROR", "stage": "drawing", "error": str(exc)}
    (folder / "native.json").write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
