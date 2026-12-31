"""Draws a hydraulic or pneumatic diagram job: `python -I make_fluid.py <attempt folder>` reads job.json there and writes a drawing-*.svg for each sheet,
components.csv, axes.csv and native.json."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fluidnet  # noqa: E402
import fluidsheet  # noqa: E402


def draw(job, folder):
    net = fluidnet.build(job)
    views = []
    for s in fluidsheet.sheets(job, net):
        (folder / s["file"]).write_text(s["svg"], encoding="utf-8")
        views.append({k: s[k] for k in ("name", "file", "kind")})
    fluidsheet.write_lists(job, net, folder)
    return views


def main(folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    (folder / "native.json").write_text(json.dumps({"status": "PASS", "stage": "complete", "drawings": {"views": draw(job, folder)}}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
