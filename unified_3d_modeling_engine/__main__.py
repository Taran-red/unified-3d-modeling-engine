"""CLI: python -m unified_3d_modeling_engine env | check <job.json> | run <job.json> | status <job_id> | approve <job_id> | tools [install [name ...]]"""
import json
import sys
from pathlib import Path

from . import consent, host, schema, supervisor, tools


def main(argv):
    if not argv or argv[0] not in ("env", "check", "run", "status", "approve", "tools"):
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "tools":
        try:
            print("installed: " + ", ".join(tools.install(argv[2:])) if argv[1:2] == ["install"] else tools.listing())
        except OSError as exc:
            print(exc)
            return 1
        return 0
    if cmd == "approve":
        return approve(argv[1] if argv[1:] else "")
    if cmd == "env":
        out = host.environment()
    elif cmd == "status":
        out = supervisor.summary(argv[1], supervisor.inspect(argv[1]))
    else:
        job_path = Path(argv[1]).resolve()
        job = json.loads(job_path.read_text(encoding="utf-8"))
        for dep in job.get("dependencies", {}).values():  # CLI convenience: paths relative to the job file
            if isinstance(dep, dict) and "path" in dep and not Path(dep["path"]).is_absolute():
                dep["path"] = str((job_path.parent / dep["path"]).resolve())
        out = schema.report(job) if cmd == "check" else consent.held(job) or supervisor.run_job(job)
    print(json.dumps(out, indent=1))
    ok = (cmd == "check" and not out["problems"]) or out.get("status") in ("PASS", "verified")
    return 0 if ok else 1


def approve(job_id):
    """The owner's yes to a job that waits (UNIFIED_3D_MODE=approve). Only typed at a terminal, so nothing says it for them by the way."""
    asked = consent.waiting(job_id)
    if asked is None:
        print(f"no job {job_id!r} waits for approval")
        return 1
    if not sys.stdin.isatty():
        print("a person has to type this answer in a terminal")
        return 1
    print(asked["asks_for"])
    if input("Build it? Type yes: ").strip().lower() != "yes":
        print("not approved")
        return 1
    consent.give(job_id)
    print(f"approved: {job_id} can be run now")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
