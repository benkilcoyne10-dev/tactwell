"""Keep Basil running: start ``python -m basil serve``, restart it if it crashes, log to data/logs.

Started at sign-in by a shortcut in the Windows Startup folder that runs this with ``pythonw``
(no console window, no PowerShell, no execution-policy changes). One supervisor at a time: a second
one exits at once. A copy of Basil someone else started (a terminal) is left alone and watched from
the moment it stops.

    pythonw -m basil.supervise                 # what the shortcut runs
    python -m basil.supervise ensure           # the watchdog: start the supervisor if none is running
    python -m basil.supervise stop             # stop Basil on purpose; nothing restarts him until "start"
    python -m basil.supervise start
    python -m basil.supervise restart          # a planned restart: waits until the user isn't talking to Basil
    python -m basil.supervise wait-quiet       # only the wait, for a script that restarts Basil its own way
    python -m basil.supervise watchdog-task    # print the one command that runs "ensure" every minute
    python -m basil install-startup            # add the shortcut
    python -m basil install-startup --remove

Dec 11: the supervisor itself was gone from 10:47 (its log ends there with no "stopped" line), Basil was started
by hand with no log, and when he went down at 4 PM nothing brought him back. So: ``ensure`` restarts a missing
supervisor, every stop that wasn't asked for is kept in data/logs/crashes.log with Basil's last lines, and
``basil serve`` refuses to be a second copy (serve.lock).

Dec 14, 10:13: a builder's restart ended Basil in the middle of answering the user's typed question, and the reply was
lost. A planned restart now waits until no reply is in progress and the user hasn't said anything to Basil for two
minutes (Basil reports both on /api/ping), for ten minutes at most.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .brand import said
from .config import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ROTATE_BYTES = 5_000_000
CRASH_ROTATE_BYTES = 1_000_000
TAIL_LINES = 40
QUICK_S = 120      # a run shorter than this never got going: a broken start, not a crash hours in
GIVE_UP = 5        # that many broken starts in a row and the supervisor slows down...
SLOW_S = 600       # ...to one try every ten minutes, until a run lasts
QUIET_S = 120      # a planned restart waits until the user's last word to Basil is this old, and no reply is in progress...
MAX_WAIT_S = 600   # ...but never longer than this
# Windows' exit codes for the ways Basil has gone down (Dec 11, 19:26: 3221225477 after 268 s)
REASONS = {0xC0000005: "access violation, a crash in native code", 0xC0000409: "fail-fast, a crash in native code",
           0xC00000FD: "stack overflow", 0xC000013A: "Ctrl+C, or his console was closed",
           0xFFFFFFFF: "ended from outside (Stop-Process, Task Manager)", 3: "another copy was already running"}


def log_dir() -> Path:
    """<data dir>/logs, with BASIL_DATA_DIR read from the environment or .env the way the server reads it."""
    env = dict(os.environ)
    load_dotenv(ROOT / ".env", env)
    return ROOT / (env.get("BASIL_DATA_DIR") or "data") / "logs"  # an absolute path replaces ROOT


LOGS = log_dir()


def basil_up(port: int = 8765) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3):
            return True
    except Exception:  # noqa: BLE001
        return False


def busy(port: int = 8765) -> dict[str, Any] | None:
    """What Basil says about being mid-conversation ({"turns", "idle_s"}). None when he's down or doesn't say."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3) as r:
            state = json.loads(r.read()).get("busy")
            return state if isinstance(state, dict) else None
    except Exception:  # noqa: BLE001
        return None


def talking(state: dict[str, Any] | None) -> str:
    """Why a planned restart should wait right now, or "" when the user isn't talking to Basil."""
    if not state:
        return ""
    if int(state.get("turns") or 0) > 0:
        return "a reply to the user is in progress"
    idle = state.get("idle_s")
    if isinstance(idle, (int, float)) and idle < QUIET_S:
        return f"The user talked to Basil {int(idle)} s ago"
    return ""


def wait_quiet(read: Callable[[], dict[str, Any] | None] | None = None, max_s: float = MAX_WAIT_S,
               every_s: float = 5.0) -> str:
    """Wait until a restart would cut nobody off, ``max_s`` at most. One line: how it went."""
    waited = 0.0
    while True:
        reason = talking((read or busy)())
        if not reason:
            return "ok: quiet" + (f" after {int(waited)} s" if waited else "")
        if waited >= max_s:
            return f"ok: waited the full {int(max_s)} s ({reason}); going ahead"
        time.sleep(every_s)
        waited += every_s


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


def hold(path: Path) -> Any:
    """Take a lock that Windows drops by itself when this process ends, however it ends. None: another process
    has it. Keep what this returns for as long as the lock is wanted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("a+b")
    try:
        if sys.platform == "win32":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def held(path: Path) -> bool:
    """Does another process hold this lock right now?"""
    mine = hold(path)
    if mine is None:
        return True
    mine.close()
    return False


def stopped() -> bool:
    """Basil was stopped on purpose (``stop``): nothing starts him until ``start``."""
    return (LOGS / "basil.stopped").exists()


def why(code: int) -> str:
    code &= 0xFFFFFFFF
    known = REASONS.get(code)
    return f"exit {code}" + (f" (0x{code:08X})" if code > 255 else "") + (f": {known}" if known else "")


def last_lines(log: Path, lines: int = TAIL_LINES) -> str:
    try:
        with log.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 32_000))
            return "\n".join(fh.read().decode("utf-8", "replace").splitlines()[-lines:])
    except OSError:
        return ""


def record(text: str, tail: str = "") -> None:
    """One entry in data/logs/crashes.log (rotated at 1 MB, five kept): why Basil went down and the last he wrote."""
    path = LOGS / "crashes.log"
    rotate_if_big(path, CRASH_ROTATE_BYTES)
    try:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"==== {time.strftime('%Y-%m-%d %H:%M:%S')} {text} ====\n" + (f"{tail}\n" if tail else ""))
    except OSError:
        pass


def windows_says(at: float) -> str:
    """Windows' own crash or hang entry for Python around then, when there is one (stopcause.py)."""
    try:
        from .stopcause import cause

        return cause(at)
    except Exception:  # noqa: BLE001 - the record is kept with or without it
        return ""


def watch(child: Any, every_s: float = 2.0) -> tuple[int, bool]:
    """Wait for Basil to exit. A stop on purpose (the flag) ends him here: (exit code, was it on purpose)."""
    while True:
        try:
            return int(child.wait(timeout=every_s)), False
        except subprocess.TimeoutExpired:
            again = LOGS / "basil.restart"  # ``restart`` asked, after waiting for quiet
            if stopped() or again.exists():
                child.terminate()
                again.unlink(missing_ok=True)
                return int(child.wait()), True


def next_delay(delay: float, ran: float, quick: int) -> float:
    """Seconds before the next start. Back off on a crash loop, but never longer than 30 s: a quick restart matters
    more than a quiet log. A start that keeps failing (``quick`` broken starts in a row) is tried every ten minutes."""
    if quick >= GIVE_UP:
        return SLOW_S
    return 5 if ran > 600 else min(delay * 2, 30)


def supervise() -> int:
    mine = hold(LOGS / "supervise.lock")
    if mine is None:
        return 0  # a supervisor is already watching: never two
    log = LOGS / "basil.log"
    rotate_if_big(log, 0)
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":  # the child needs a real interpreter for its output
        python = python.with_name("python.exe")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    delay: float = 5
    quick = 0
    while True:
        # Stopped on purpose, or someone else runs Basil now (a terminal copy, a deploy's): stay and re-check, never
        # exit, so Basil is never left unwatched once that copy stops. And never a second copy beside it.
        while stopped() or held(LOGS / "serve.lock") or basil_up():
            time.sleep(5)
        started = time.time()
        rotate_if_big(log)
        with log.open("a", encoding="utf-8") as out:
            out.write(f"==== Basil starting {time.ctime()} ====\n")
            out.flush()
            child = subprocess.Popen([str(python), "-m", "basil", "serve"], stdout=out, stderr=subprocess.STDOUT,
                                     cwd=ROOT, creationflags=flags)
            code, on_purpose = watch(child)
            ran = time.time() - started
            out.write(f"==== Basil stopped after {int(ran)}s (exit {code}) ====\n")
        if on_purpose:
            delay, quick = 5, 0
            continue
        if code:
            record(f"Basil stopped after {int(ran)} s, {why(code)}. {windows_says(time.time())}".strip(),
                   last_lines(log))
        quick = quick + 1 if ran < QUICK_S else 0
        if quick == GIVE_UP:
            record(f"{GIVE_UP} starts in a row ended within {QUICK_S} s: trying once every {SLOW_S // 60} minutes "
                   "until one lasts")
        delay = next_delay(delay, ran, quick)
        time.sleep(delay)


def _pythonw() -> Path:
    return Path(sys.executable).with_name("pythonw.exe")


def ensure(start: Callable[..., Any] | None = None) -> str:
    """The watchdog, run every minute by a scheduled task: start the supervisor when none is running. It never
    starts Basil itself, so it can't make a second copy, and it leaves a stop on purpose alone."""
    if stopped():
        return "Basil is stopped on purpose: left alone."
    if held(LOGS / "supervise.lock"):
        return "The supervisor is running."
    start = start or subprocess.Popen
    cmd = [str(_pythonw()), "-m", "basil.supervise"]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:  # outside the scheduled task's own job, so the task ends now and its time limit never reaches Basil
        start(cmd, cwd=ROOT, close_fds=True, creationflags=flags | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0))
    except OSError:  # the job doesn't allow leaving it: inside it, then
        start(cmd, cwd=ROOT, close_fds=True, creationflags=flags)
    record("No supervisor was running" + ("" if basil_up() else " and Basil was down") + ": started one")
    return "Started the supervisor."


def stop() -> str:
    (LOGS / "basil.stopped").write_text(time.ctime(), encoding="utf-8")
    after = "Nothing starts him again until: python -m basil.supervise start"
    if held(LOGS / "supervise.lock"):
        return f"Stopping Basil. {after}"
    return f"No supervisor is running, so a copy of Basil started by hand has to be closed by hand. {after}"


def restart() -> str:
    """A planned restart (new code, a deploy): once the user isn't talking to Basil, the supervisor ends him and starts
    him again. One line: how it went."""
    line = wait_quiet()
    if not held(LOGS / "supervise.lock"):
        return "fail: no supervisor is running, so nothing would start Basil again (python -m basil.supervise start)"
    flag = LOGS / "basil.restart"
    flag.write_text(time.ctime(), encoding="utf-8")
    for _ in range(15):  # the supervisor looks every 2 s
        time.sleep(1)
        if not flag.exists():
            return f"{line}; Basil is restarting"
    flag.unlink(missing_ok=True)
    return "fail: the running supervisor is older than this command and didn't take it: restart the supervisor once"


def watchdog_task() -> str:
    """The one PowerShell command that runs ``ensure`` every minute. Printed, never run from here. No time limit on
    the task: with one, Windows would end the supervisor (and Basil) if it ever stayed inside the task's job."""
    return ("Register-ScheduledTask -TaskName 'Basil watchdog' "
            f"-Action (New-ScheduledTaskAction -Execute '{_pythonw()}' -Argument '-m basil.supervise ensure' "
            f"-WorkingDirectory '{ROOT}') "
            "-Trigger (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)) "
            "-Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
            "-MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero))")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    os.chdir(ROOT)
    LOGS.mkdir(parents=True, exist_ok=True)
    if not args:
        return supervise()
    if args == ["ensure"]:
        ensure()  # no output: pythonw has nowhere to print
    elif args == ["stop"]:
        print(said(stop()))
    elif args == ["start"]:
        (LOGS / "basil.stopped").unlink(missing_ok=True)
        print(said(ensure()))
    elif args == ["restart"]:
        line = restart()
        print(said(line))
        return 1 if line.startswith("fail") else 0
    elif args == ["wait-quiet"]:
        print(said(wait_quiet()))
    elif args == ["watchdog-task"]:
        print(watchdog_task())
    else:
        print("usage: python -m basil.supervise [ensure | stop | start | restart | wait-quiet | watchdog-task]")
        return 2
    return 0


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
