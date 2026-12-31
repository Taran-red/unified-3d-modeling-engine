"""Checks a drawn hydraulic or pneumatic diagram in a fresh process: `python -I check_fluid.py <attempt folder>`. Reads the sheets, their picture, their DXF files
and the two lists back, operates the circuit as it is drawn, and writes evidence.json."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_electrical  # noqa: E402
import fluiddrawing  # noqa: E402


def check(folder, job):
    return check_electrical.check(folder, job, fluiddrawing)


if __name__ == "__main__":
    raise SystemExit(check_electrical.main(Path(sys.argv[1]), check))
