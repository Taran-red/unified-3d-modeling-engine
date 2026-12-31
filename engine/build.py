"""Builds the engine for this Windows PC into engine/bin/windows-x64, and notes which source it was made from (a test compares the two)."""
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

HOME = Path(__file__).resolve().parent
NOTE = HOME / "bin" / "windows-x64" / "SOURCE.sha256"


def source() -> str:
    """One checksum over the source, the same whatever line endings git writes."""
    all_ = hashlib.sha256()
    for f in sorted([HOME / "Cargo.toml", HOME / "Cargo.lock", *(HOME / "src").glob("*.rs")]):
        all_.update(f.name.encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return all_.hexdigest()


if __name__ == "__main__":
    subprocess.run(["cargo", "build", "--release"], cwd=HOME, check=True)
    NOTE.parent.mkdir(parents=True, exist_ok=True)
    built = Path(os.environ.get("CARGO_TARGET_DIR") or HOME / "target") / "release" / "u3d-engine.exe"
    shutil.copy2(built, NOTE.parent / built.name)
    NOTE.write_text(source() + "\n")
    print(f"{built.stat().st_size} bytes, from source {source()[:12]}")
