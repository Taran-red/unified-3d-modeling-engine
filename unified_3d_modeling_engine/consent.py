"""UNIFIED_3D_MODE: whether the server may build at all, and whether it needs its owner's yes for each job.

    full (default)   builds what it is asked
    approve          a job waits until the owner has said yes to it: the client asks them, or they run `approve <job_id>` in a terminal
    read_only        checks jobs and reads models, builds and renders nothing

A yes is kept with the fingerprint of the job and of its input files: change either and it needs a new one. This holds the server and this project's command line. It is no
lock against a program that can write to the project's folder or start Blender itself."""
import os
from collections import Counter

from . import state

MODES = ("full", "approve", "read_only")
WORDS = {"ifc_new": "a new IFC model", "ifc_edit": "a changed copy of an IFC model (the original stays as it is)", "part": "a machine part", "assembly": "an assembly"}


def mode() -> str:
    said = os.environ.get("UNIFIED_3D_MODE", "").strip() or "full"
    if said not in MODES:
        raise ValueError(f"UNIFIED_3D_MODE is {said!r}; it must be one of {', '.join(MODES)}. Nothing is built until it is.")
    return said


def refused(what) -> dict:
    return {"status": "refused", "problems": [f"UNIFIED_3D_MODE is read_only: this server checks jobs and reads models, it {what}. Only its owner can change that, in the server's settings."]}


def _folder():
    return state.RUNS / ".approvals"


def _line(text, most=80) -> str:
    """A name out of a job, on one line and not endless: it stands in a question to a person."""
    text = " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())
    return text if len(text) <= most else text[:most - 3] + "..."


def question(job: dict) -> str:
    """What the owner reads before saying yes."""
    steps = Counter(f.get("op", "?") for f in job.get("features", []))
    out = [f"Build job {job['job_id']}: {WORDS.get(job['document_type'], job['document_type'].replace('_', ' '))}."]
    if steps:
        more = len(steps) - 12
        out.append("Steps: " + ", ".join(f"{n} x {_line(op, 40)}" for op, n in steps.most_common(12)) + (f" and {more} more kinds" if more > 0 else "") + ".")
    files = [f"{_line(d.get('path') or 'the result of job ' + str(d.get('job')), 160)}" for d in job.get("dependencies", {}).values()]
    if files:
        out.append("Reads: " + "; ".join(files[:6]) + (f" and {len(files) - 6} more" if len(files) > 6 else "") + ".")
    out.append(f"Writes only to {state.RUNS / job['job_id']}.")
    return "\n".join(out)


def finished(job_id, fingerprint) -> bool:
    """The job is built already: running it again only returns it."""
    file = state.RUNS / job_id / "job_state.json"
    said = state.read(file) if file.is_file() else {}
    return said.get("status") == "verified" and said.get("input_hash") == fingerprint


def given(job_id, fingerprint) -> bool:
    file = _folder() / f"{job_id}.yes.json"
    return file.is_file() and fingerprint in state.read(file)["fingerprints"]


def wait(job, fingerprint) -> dict:
    """Keep the question for `approve <job_id>`, and say so."""
    _folder().mkdir(parents=True, exist_ok=True)
    asks = question(job)
    state.atomic(_folder() / f"{job['job_id']}.waiting.json", {"job_id": job["job_id"], "fingerprint": fingerprint, "asks_for": asks})
    return {"job_id": job["job_id"], "status": "waiting_for_approval", "asks_for": asks,
            "how": f"The owner of this server wants to say yes to each job. Ask them to run this in a terminal, in {state.ROOT}: python -m unified_3d_modeling_engine approve {job['job_id']}  "
                   "Then run the same job again. A changed job or input file needs a new yes. Don't try to give it for them."}


def declined(job) -> dict:
    return {"job_id": job["job_id"], "status": "declined", "problems": ["the owner said no to this job. Ask them what should be different before you send another."]}


def waiting(job_id) -> dict | None:
    file = _folder() / f"{job_id}.waiting.json"
    return state.read(file) if state.LABEL.match(job_id) and file.is_file() else None


def give(job_id, fingerprint=None) -> None:
    """The owner's yes, to what waits under that name."""
    asked = waiting(job_id)
    fingerprint = fingerprint or asked["fingerprint"]
    _folder().mkdir(parents=True, exist_ok=True)
    file = _folder() / f"{job_id}.yes.json"
    before = state.read(file)["fingerprints"] if file.is_file() else []
    state.atomic(file, {"fingerprints": [*(f for f in before if f != fingerprint), fingerprint]})
    if asked and asked["fingerprint"] == fingerprint:
        (_folder() / f"{job_id}.waiting.json").unlink()


def held(job) -> dict | None:
    """What keeps a job from being built here, or None."""
    from . import supervisor
    said = mode()
    if said == "read_only":
        return {"job_id": job.get("job_id"), **refused("builds nothing")}
    if said == "approve":
        try:
            pinned, _, fingerprint = supervisor.pin(job)
        except supervisor.Rejected as exc:
            return {"job_id": job.get("job_id"), "status": "rejected", "problems": exc.problems}
        if not given(pinned["job_id"], fingerprint) and not finished(pinned["job_id"], fingerprint):
            return wait(pinned, fingerprint)
    return None
