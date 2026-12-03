"""Keep Basil running: start ``python -m basil serve``, restart it if it crashes, log to data/logs.

Started at sign-in by a shortcut in the Windows Startup folder that runs this with ``pythonw``
(no console window, no PowerShell, no execution-policy changes). Exits quietly if Basil is
already running, for example because you started it from a terminal.

    pythonw -m basil.supervise          # what the shortcut runs
    python -m basil install-startup     # add the shortcut
    python -m basil install-startup --remove
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from .config import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ROTATE_BYTES = 5_000_000


def log_dir() -> Path:
    """<data dir>/logs, with BASIL_DATA_DIR read from the environment or .env the way the server reads it."""
    env = dict(os.environ)
    load_dotenv(ROOT / ".env", env)
    return ROOT / (env.get("BASIL_DATA_DIR") or "data") / "logs"  # an absolute path replaces ROOT


def basil_up(port: int = 8765) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3):
            return True
    except Exception:  # noqa: BLE001
        return False


def rotate(log: Path, keep: int = 5) -> None:
    for i in range(keep - 1, 0, -1):
        older = log.with_name(f"{log.name}.{i}")
        if older.exists():
            older.replace(log.with_name(f"{log.name}.{i + 1}"))
    if log.exists():
        log.replace(log.with_name(f"{log.name}.1"))


def rotate_if_big(log: Path, limit: int = ROTATE_BYTES) -> None:
    """Between child runs. A file something else still holds is left for next time."""
    try:
        if log.exists() and log.stat().st_size > limit:
            rotate(log)
    except OSError:
        pass


def main() -> int:
    os.chdir(ROOT)
    if basil_up():
        return 0
    logs = log_dir()
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / "basil.log"
    rotate_if_big(log, 0)
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":  # the child needs a real interpreter for its output
        python = python.with_name("python.exe")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    delay = 5
    while True:
        started = time.time()
        rotate_if_big(log)
        with log.open("a", encoding="utf-8") as out:
            out.write(f"==== Basil starting {time.ctime()} ====\n")
            out.flush()
            code = subprocess.call([str(python), "-m", "basil", "serve"], stdout=out, stderr=subprocess.STDOUT,
                                   cwd=ROOT, creationflags=flags)
            ran = time.time() - started
            out.write(f"==== Basil stopped after {int(ran)}s (exit {code}) ====\n")
        if basil_up():
            return 0  # someone else is running Basil now
        # back off on a crash loop, but never longer than 30 s: a quick restart matters more than a quiet log
        delay = 5 if ran > 600 else min(delay * 2, 30)
        time.sleep(delay)


def startup_shortcut() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Basil.lnk"


def install(remove: bool = False) -> str:
    link = startup_shortcut()
    if remove:
        link.unlink(missing_ok=True)
        return "Basil will no longer start at sign-in."
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    # A .lnk is written through the Windows Shell; PowerShell is used only to call that COM object once.
    script = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{link}');"
              f"$s.TargetPath='{pythonw}';$s.Arguments='-m basil.supervise';$s.WorkingDirectory='{ROOT}';"
              f"$s.WindowStyle=7;$s.Description='Starts Basil (local home assistant)';"
              f"$s.IconLocation='{pythonw},0';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    return f"Basil will start at sign-in (shortcut: {link})."


if __name__ == "__main__":
    raise SystemExit(main())
