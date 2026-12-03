"""Open the Basil app when the user signs in to Windows.

A shortcut in the Startup folder ("Basil app.lnk") runs ``pythonw -m basil.autostart``. That waits
for Basil's server to answer (the supervisor starts it from its own Startup shortcut, "Basil.lnk",
which this never touches), then opens the installed Basil app, so the first thing on screen is
Basil himself rather than the "out of reach" page. If Basil hasn't answered after four minutes the
app opens anyway: its own screen keeps retrying and shows that something is wrong.

Turn it on or off in Systems > This computer, or: ``python -m basil.autostart on|off|status``.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
NAME = "Basil app.lnk"
WAIT_S = 240.0
DESCRIPTION = "Opens the Basil app once Basil is running"


def _programs(appdata: str | None = None) -> Path:
    return Path(appdata or os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def shortcut(appdata: str | None = None) -> Path:
    """Our Startup-folder shortcut (the only file this module ever writes or removes)."""
    return _programs(appdata) / "Startup" / NAME


def app_shortcut(appdata: str | None = None) -> Path:
    """The Basil app Chrome installed (Start menu > Chrome Apps > Basil)."""
    return _programs(appdata) / "Chrome Apps" / "Basil.lnk"


def port() -> int:
    try:
        from .config import Settings

        return int(Settings.from_env().port)
    except Exception:  # noqa: BLE001 - the launcher must never fail on config
        return 8765


def status(appdata: str | None = None) -> dict[str, Any]:
    return {
        "enabled": shortcut(appdata).exists(),
        "supported": sys.platform == "win32",
        "app_installed": app_shortcut(appdata).exists(),
    }


def _ps_quote(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _pythonw() -> Path:
    venv = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    return venv if venv.exists() else Path(sys.executable).with_name("pythonw.exe")


def enable(appdata: str | None = None, run: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Write the Startup shortcut (through Windows' own shortcut maker, no extra packages)."""
    path = shortcut(appdata)
    script = (
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(path)});"
        f"$s.TargetPath={_ps_quote(_pythonw())};$s.Arguments='-m basil.autostart';"
        f"$s.WorkingDirectory={_ps_quote(ROOT)};$s.WindowStyle=7;"
        f"$s.Description={_ps_quote(DESCRIPTION)};$s.Save()"
    )
    run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return status(appdata)


def disable(appdata: str | None = None) -> dict[str, Any]:
    shortcut(appdata).unlink(missing_ok=True)
    return status(appdata)


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as reply:  # noqa: S310 - our own localhost server
            return reply.status == 200
    except Exception:  # noqa: BLE001 - not up yet
        return False


def wait_for(url: str, timeout_s: float = WAIT_S, *, answers: Callable[[str], bool] = _answers,
             sleep: Callable[[float], Any] = time.sleep, clock: Callable[[], float] = time.monotonic) -> bool:
    """True as soon as Basil answers; False once ``timeout_s`` has passed without an answer."""
    end = clock() + timeout_s
    while True:
        if answers(url):
            return True
        if clock() >= end:
            return False
        sleep(2.0)


def open_app(appdata: str | None = None, start: Callable[[str], Any] | None = None, url: str = "") -> str:
    """Open the installed app; if it was uninstalled, Basil in the browser instead."""
    start = start or os.startfile  # type: ignore[attr-defined]  # Windows only
    target = app_shortcut(appdata)
    if target.exists():
        start(str(target))
        return "app"
    start(url or f"http://127.0.0.1:{port()}/")
    return "browser"


def _log(line: str) -> None:
    try:
        from .supervise import log_dir

        logs = log_dir()
        logs.mkdir(parents=True, exist_ok=True)
        with (logs / "autostart.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["on"]:
        print(enable())
        return 0
    if args[:1] == ["off"]:
        print(disable())
        return 0
    if args[:1] == ["status"]:
        print(status())
        return 0
    base = f"http://127.0.0.1:{port()}"
    up = wait_for(f"{base}/api/ping")
    how = open_app(url=f"{base}/")
    _log(f"opened the Basil {how}; " + ("Basil was up" if up else "Basil hadn't answered after 4 minutes"))
    if how == "app":
        _log(f"full screen: {_full_screen()}")
    return 0


def _full_screen() -> str:
    try:
        from .appwindow import fill_screen

        return fill_screen()
    except Exception as exc:  # noqa: BLE001 - Basil is open either way
        return f"failed ({type(exc).__name__})"


if __name__ == "__main__":
    raise SystemExit(main())
