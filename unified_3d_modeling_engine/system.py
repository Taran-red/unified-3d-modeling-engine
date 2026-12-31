"""What differs between Windows, macOS and Linux: where Blender and the browser are, file locks, links, crashes and processes.

Everything takes the platform (as sys.platform names it), so each system's branch can be tried on another."""
import os
import shutil
import signal
import stat
import subprocess
import sys
from pathlib import Path

HERE = sys.platform
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)

BLENDER = {"win32": [r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"],
           "darwin": ["/Applications/Blender.app/Contents/MacOS/Blender", "/Applications/Blender 5.2.app/Contents/MacOS/Blender"],
           "linux": ["/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender"]}
CRASHES = {0xC0000005}  # Windows: access violation
CRASH_SIGNALS = {4, 6, 7, 8, 10, 11}  # illegal instruction, abort, bus error (Linux 7, macOS 10), arithmetic, segmentation fault


def _family(platform) -> str:
    return platform if platform in ("win32", "darwin") else "linux"


def blender_default(platform=HERE, which=shutil.which, exists=os.path.isfile) -> str:
    """Where Blender is when UNIFIED_3D_BLENDER doesn't say: its usual place, or the one on the PATH outside Windows."""
    usual = BLENDER[_family(platform)]
    found = None if platform == "win32" else which("blender")
    return found or next((p for p in usual if exists(p)), usual[0])


def browsers(platform=HERE, which=shutil.which) -> list[str]:
    """Where a browser that can draw pages without a window may be, best first."""
    if platform == "win32":
        bases = (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("LOCALAPPDATA", ""))
        return [rf"{b}\{p}" for b in bases for p in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe")]
    if platform == "darwin":
        return [f"/Applications/{n}.app/Contents/MacOS/{n}" for n in ("Google Chrome", "Microsoft Edge", "Chromium")]
    names = ("google-chrome", "google-chrome-stable", "microsoft-edge", "microsoft-edge-stable", "chromium", "chromium-browser")
    return [p for p in map(which, names) if p]


def dwg_converters(platform=HERE, env=os.environ, exists=os.path.isfile) -> list[str]:
    """Where ODA File Converter puts itself, the newest first; elsewhere it is on the PATH."""
    if platform == "win32":
        return [str(p) for p in sorted((Path(env.get("ProgramFiles", r"C:\Program Files")) / "ODA").glob("ODAFileConverter*/ODAFileConverter.exe"), reverse=True)]
    return [p for p in ["/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter"] if platform == "darwin" and exists(p)]


def engine(platform=HERE, exists=os.path.isfile) -> str:
    """The project's own engine: the program that comes with it, or on another system the one built there with `cargo build --release` in engine/."""
    home = Path(__file__).resolve().parent.parent / "engine"
    name = "u3d-engine.exe" if platform == "win32" else "u3d-engine"
    places = [os.environ.get("UNIFIED_3D_ENGINE"), home / "target" / "release" / name, *([home / "bin" / "windows-x64" / name] if platform == "win32" else [])]
    found = next((str(p) for p in places if p and exists(p)), None)
    if not found:
        raise ValueError("this needs the project's engine built for this system: install Rust, then `cargo build --release` in engine/")
    return found


def hidden(platform=HERE) -> dict:
    """For subprocess.run: a program with a window of its own doesn't show it."""
    if platform != "win32":
        return {}
    return {"startupinfo": subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0)}


def crashed(code: int, platform=HERE) -> bool:
    """Did a program end by crashing, rather than by saying that something is wrong?"""
    if platform == "win32":
        return (code & 0xFFFFFFFF) in CRASHES
    return -code in CRASH_SIGNALS or code - 128 in CRASH_SIGNALS  # the second as a shell script in between reports it


def is_link(info) -> bool:
    """A symbolic link, or on Windows any reparse point (junctions too). info: what lstat() gave."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def lock(file, platform=HERE) -> None:
    """Lock an open file for this process; OSError when another has it."""
    if platform == "win32":
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(file, platform=HERE) -> None:
    if platform == "win32":
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def alive(pid: int, platform=HERE) -> bool:
    if platform != "win32":
        try:
            return os.waitpid(pid, os.WNOHANG)[0] == 0  # our own child: asking also lets a finished one go
        except ChildProcessError:
            pass
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        return True
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    handle, code = ctypes.c_void_p(handle), ctypes.c_ulong()
    try:
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        kernel.CloseHandle(handle)


def give_way(proc: subprocess.Popen) -> None:
    """Outside Windows (where LOW_PRIORITY does it at the start): let a program we started run behind the others."""
    if hasattr(os, "setpriority"):
        try:
            os.setpriority(os.PRIO_PROCESS, proc.pid, 10)
        except OSError:
            pass


def stop_tree(proc: subprocess.Popen) -> None:
    """End a program that we started in a session of its own (start_new_session), with what it started itself."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
    proc.wait(10)
