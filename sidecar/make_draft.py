"""Makes a drafting job's DXF file: `python -I make_draft.py <attempt folder>` reads job.json there (and inputs/<base>.dxf when the job changes a drawing) and writes
the DXF, a drawing-*.svg for each page, changes.csv when something was changed, and native.json."""
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import draftnew  # noqa: E402
import draftpicture  # noqa: E402
import dxfedit  # noqa: E402
import ezdxf  # noqa: E402
from ezdxf import recover  # noqa: E402


def _open(data, what):
    try:
        return recover.read(io.BytesIO(data))[0]
    except (ezdxf.DXFError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"{what} can't be read as DXF: {type(exc).__name__}: {str(exc)[:200]}") from None


def main(folder):
    job, stage = json.loads((folder / "job.json").read_text(encoding="utf-8")), "drawing"
    try:
        if "base" in job:
            stage = "changes"
            old = (folder / "inputs" / f"{job['base']}.dxf").read_bytes()
            was = _open(old, "the base file")
            data, _ = dxfedit.apply(old, job)
            now = _open(data, "the changed file")
            found = draftpicture.differences(was, now, dxfedit.Drawing(old).handles, {f["from"]: f["to"] for f in job["features"] if f["op"] == "rename_layer"})
            draftpicture.write_list(folder / "changes.csv", found)
        else:
            data, was, found = draftnew.write(job), None, ()
            now = _open(data, "the new file")
        (folder / job["outputs"]["model"]).write_bytes(data)
        stage = "picture"
        views = draftpicture.draw(folder, now, was, found)
        out = {"status": "PASS", "stage": "complete", "drawings": {"views": views}} if views else {"status": "ERROR", "stage": stage, "error": "nothing is left on the drawing"}
    except ValueError as exc:  # EditError is one
        out = {"status": "ERROR", "stage": stage, "error": str(exc)}
    (folder / "native.json").write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
