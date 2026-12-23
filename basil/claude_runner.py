"""Daytime runs: Basil hands the user's confirmed "tell Claude" request to Claude Code right away, not at 9 PM.

The default for these runs is the **Auto** permission mode. Nothing here ever skips permissions: ``bypassPermissions``
and the dangerously-skip flags are refused in code,
and anything that would need a person's OK is refused (``--permission-prompts none``) and reported back, never
approved for the user.

    .venv\\Scripts\\python.exe scripts\\claude_run.py login           sign the Claude Code CLI in (the user authorizes it)
    .venv\\Scripts\\python.exe scripts\\claude_run.py check           signed in? plus a no-tools "reply OK" run
    .venv\\Scripts\\python.exe scripts\\claude_run.py run <id> --mode auto     what Basil starts, detached

A daytime run (``run_request``):

1. Only outside the overnight window (5:40 AM to 9 PM). At night the scheduled builder takes requests.
2. It takes the overnight run lock, so it never overlaps a builder run or another daytime run.
3. The CLI must be signed in (``claude auth status``); if it isn't, the request waits for 9 PM.
4. It claims the request and runs ``claude -p`` in the repo with the builder's brief on stdin, JSON output, the user's
   chosen mode, ``--permission-prompts none``, a name and a session id (so the run can be opened later), in a clean
   environment: none of Basil's keys or tokens and no Claude or Anthropic variables, so the CLI uses the user's sign-in.
5. One hour at most. A request the run didn't close is then closed from what happened: by its changelog entry if
   there is one, needs-you if Claude stopped for a permission nobody could give, failed on an error or the time limit,
   else done with Claude's last words. Every run leaves a record in ``data/claude_requests/runs/``.
"""
from __future__ import annotations

import ctypes
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

from .brand import said
from .claude_inbox import (MAX_SUMMARY, OPEN, WINDOW_END, WINDOW_START, ClaudeInbox, builder_brief, clean,
                           short_name)

ROOT = Path(__file__).resolve().parent.parent
MODES = frozenset({"auto", "plan", "acceptEdits", "dontAsk", "manual"})  # never bypassPermissions
NEVER = frozenset({"bypassPermissions", "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions"})
RUN_TIMEOUT_S = 60 * 60
AUTH_TIMEOUT_S = 60
STALE_S = 100 * 60  # the run lock's own limit
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
log = logging.getLogger(__name__)
# Windows needs these to run anything; everything else stays behind (Basil's keys, tokens, PIN hash, and the
# desktop app's own Claude variables, which would point the CLI at the app instead of the user's sign-in)
KEEP_ENV = frozenset({
    "ALLUSERSPROFILE", "APPDATA", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "COMPUTERNAME", "COMSPEC", "DRIVERDATA", "HOME", "HOMEDRIVE", "HOMEPATH", "LANG", "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS", "OS", "PATH", "PATHEXT", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
    "PROCESSOR_LEVEL", "PROCESSOR_REVISION", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "PSMODULEPATH", "PUBLIC", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "TZ", "USERDOMAIN",
    "USERDOMAIN_ROAMINGPROFILE", "USERNAME", "USERPROFILE", "WINDIR",
})
SECRETISH = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|COOKIE|AUTH", re.I)

DAYTIME_RULES = r"""You are Basil's daytime builder. Basil is the user's personal assistant, modeled on JARVIS: a Python aiohttp backend in basil\, a React/Vite/Tailwind HUD in hud\, pytest tests in tests\ and SQLite data in data\. The repo is C:\Users\user\basil. Basil runs 24/7 on this Windows PC under a supervisor at http://127.0.0.1:8765. The shell is Windows PowerShell 5.1 (no "&&"; use "; if ($?) { ... }"). There is no git; rollbacks use scripts\snapshot.py.

The user asked Basil, by voice or chat, to hand you the change below, and said yes when Basil read it back. Basil started this run himself. Nobody is watching it and nobody can approve anything: anything that would need permission is refused, so don't ask for it. Work within the rules, or close the request with needs-you.

You already hold the run lock, and the request is already claimed for you: skip the "claim it first" step and don't touch scripts\run_lock.py.

Before changing anything, read the header of BACKLOG.md (the rules, and any note marking files off limits right now), ARCHITECTURE.md, and the code you'll touch. If the change would touch something marked off limits, don't build it: put it on hold as the brief says.

Then do it the way the overnight builder does (its prompt is scripts\overnight_prompt.md; follow its hard rules exactly):
- snapshot first, labelled with the request id; build it completely, with unit tests on mocked payloads (no real Google, Garmin, Home Assistant or Anthropic calls);
- the whole suite must pass: .\.venv\Scripts\python.exe -m pytest -q (and if hud\ changed: cd hud; npx tsc --noEmit -p .; if ($?) { npm run build });
- if it fails and you can't fix it, roll back from your snapshot and close the request as failed;
- log it at the top of CHANGELOG_AUTO.md under its format notes, with the request id in the heading;
- if you changed Python under basil\, restart Basil once: $c = Get-NetTCPConnection -LocalPort 8765 -State Listen | Select-Object -First 1; Stop-Process -Id $c.OwningProcess -Force; then poll http://127.0.0.1:8765/ with Invoke-WebRequest -UseBasicParsing for up to 90 s. Never start "basil serve" yourself;
- if a full-screen program (a game) is running, run no tests, builds or restart. Wait ten minutes and look again; if it is still running, leave the work uncommitted and close the request as needs-you, saying so;
- never modify, print or read out .env or any credential; nothing outward-facing (no email, messages, posts, purchases, accounts or calendar changes); locks, alarms and the garage stay behind the user's yes;
- finish by closing the request with the command from the brief. Your last message is one or two plain sentences for the user on what changed."""


def _game_rule() -> str:
    name = game_exe()
    return f"- while {name} is listed by tasklist, treat it as that game;\n" if name else ""


# ---------------------------------------------------------------------- the CLI, its sign-in and environment
def clean_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """What a Claude Code child process gets: the Windows basics, nothing secret, nothing Claude- or Basil-specific."""
    src = os.environ if base is None else base
    return {k: v for k, v in src.items() if k.upper() in KEEP_ENV and not SECRETISH.search(k)}


def kill_tree(pid: int) -> None:
    """Stop a program and everything it started: killing only the parent leaves its children running."""
    if sys.platform != "win32":
        return
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(int(pid))], capture_output=True, timeout=15,
                       stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        log.warning("couldn't stop the programs under process %s", pid, exc_info=True)


def run_tree(cmd: list[str], *, input: str | None = None, timeout: float | None = None, capture_output: bool = False,
             popen: Callable[..., Any] = subprocess.Popen, kill: Callable[[int], None] = kill_tree,
             **kwargs: Any) -> "subprocess.CompletedProcess[Any]":
    """``subprocess.run``, except that a timeout takes the whole tree down and never waits on a pipe a child still
    holds."""
    if capture_output:
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc = popen(cmd, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL, **kwargs)
    try:
        out, err = proc.communicate(input, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill(proc.pid)
        proc.kill()
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        raise subprocess.TimeoutExpired(cmd, timeout or 0, output=out, stderr=err) from None
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _version(path: Path) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in path.parent.parent.name.split("."))
    except ValueError:
        return (0,)


def find_cli(env: Mapping[str, str] | None = None) -> Path | None:
    """The Claude Code CLI: BASIL_CLAUDE_CLI, else one on PATH, else the newest copy the desktop app keeps (its
    folder changes with every app update, so it's looked up each time)."""
    env = os.environ if env is None else env
    override = str(env.get("BASIL_CLAUDE_CLI") or "").strip().strip('"')
    if override and Path(override).is_file():
        return Path(override)
    found = shutil.which("claude", path=env.get("PATH"))
    if found:
        return Path(found)
    local = Path(env.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    candidates = [p for p in local.glob("Claude-Data/*/claude-code/*/*/claude.exe") if p.is_file()]
    return max(candidates, key=_version) if candidates else None


def auth_status(cli: Path, runner: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Signed in? Only the yes/no and the kind of sign-in are kept (never the account's email)."""
    try:
        out = runner([str(cli), "auth", "status", "--json"], env=clean_env(), capture_output=True, text=True,
                     encoding="utf-8", errors="replace", timeout=AUTH_TIMEOUT_S, cwd=str(ROOT), creationflags=NO_WINDOW)
        data = json.loads(out.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {"loggedIn": False, "error": type(exc).__name__}
    data = data if isinstance(data, dict) else {}
    return {"loggedIn": bool(data.get("loggedIn")), "authMethod": str(data.get("authMethod") or ""),
            "subscriptionType": str(data.get("subscriptionType") or "")}


def run_command(cli: Path, mode: str, name: str, session_id: str) -> list[str]:
    """The headless command. The prompt goes in on stdin."""
    if mode not in MODES:
        raise ValueError(f"not a permission mode Basil may start Claude Code in: {mode!r}")
    cmd = [str(cli), "-p", "--output-format", "json", "--permission-mode", mode, "--permission-prompts", "none",
           "--name", clean(name, 80, one_line=True), "--session-id", session_id]
    if NEVER & set(cmd):
        raise ValueError("Basil never skips Claude Code's permissions")
    return cmd


def parse_result(stdout: str | bytes | None) -> dict[str, Any]:
    """The JSON result ``claude -p --output-format json`` prints (the last JSON line if there's other output)."""
    text = stdout.decode("utf-8", "replace") if isinstance(stdout, bytes) else (stdout or "")
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    for chunk in [text.strip()] + lines[::-1]:
        try:
            data = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return {}


def build_prompt(rec: dict[str, Any]) -> str:
    return f"{DAYTIME_RULES}\n{_game_rule()}\n{builder_brief(rec)}\n"


# ---------------------------------------------------------------------- one daytime run
def in_overnight_window(moment: datetime) -> bool:
    t = moment.time()
    return t >= WINDOW_START or t < WINDOW_END


def _run_lock() -> Any:
    spec = importlib.util.spec_from_file_location("basil_run_lock", ROOT / "scripts" / "run_lock.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _denied(denials: list[Any]) -> str:
    names = list(dict.fromkeys(str(d.get("tool_name") or "a tool") for d in denials if isinstance(d, dict)))
    if not names:
        return "a step"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def close_after(inbox: ClaudeInbox, rid: str, data: dict[str, Any], timed_out: bool, code: int | None) -> str:
    """Close a request the run left open, from what happened. Returns its status."""
    inbox.reconcile()  # the run's changelog entry closes it, if it wrote one
    rec = inbox.get(rid)
    if rec is None or rec.get("status") not in OPEN:
        return str(rec.get("status") if rec else "gone")
    last = clean(data.get("result"), MAX_SUMMARY, one_line=True)
    denials = data.get("permission_denials") or []
    if timed_out:
        why = ("The daytime run hit its one-hour limit before it finished. Check CHANGELOG_AUTO.md before asking "
               "again.")
        return inbox.close(rid, "failed", why)["status"]
    if denials:
        why = (f"Claude stopped because it needed permission for {_denied(denials)}, which nobody can give in a "
               "background run. Open the run in Claude to finish it.")
        return inbox.close(rid, "needs-you", why)["status"]
    if not data or data.get("is_error") or code not in (0, None):
        kind = str(data.get("subtype") or (f"exit {code}" if code is not None else "no result"))
        return inbox.close(rid, "failed", clean(f"The daytime run ended with an error ({kind}). {last}",
                                                MAX_SUMMARY, one_line=True))["status"]
    return inbox.close(rid, "done", last or "Claude finished without a summary.")["status"]


def _handoff_flag(root: Path) -> Path:
    return root / "claude.running"


def handoff_running(root: Path) -> bool:
    """A headless Claude run is on this PC now. A flag left by a run that was killed stops counting after its limit."""
    try:
        return time.time() - _handoff_flag(root).stat().st_mtime < RUN_TIMEOUT_S + 300
    except OSError:
        return False


def run_request(rid: str, mode: str, *, inbox: ClaudeInbox | None = None, cli: Path | None = None,
                runner: Callable[..., Any] = subprocess.run, lock: Path | None = None, now: datetime | None = None,
                timeout_s: float = RUN_TIMEOUT_S, force_window: bool = False) -> dict[str, Any]:
    if mode not in MODES:
        return {"status": "refused", "why": f"{mode!r} isn't a mode Basil may use"}
    inbox = inbox or ClaudeInbox(ROOT / "data" / "claude_requests", ROOT / "CHANGELOG_AUTO.md")
    rec = inbox.get(rid)
    if rec is None or rec.get("status") not in OPEN or inbox.held(rec):
        return {"status": "skipped", "why": "it isn't waiting"}
    if not force_window and in_overnight_window(now or datetime.now()):
        return {"status": "skipped", "why": "the overnight builder takes it"}
    rl = _run_lock()
    lock = lock or rl.LOCK
    if rl.acquire(f"daytime {rid}", lock) != 0:
        return {"status": "busy", "why": "a run is already working"}
    try:
        cli = cli or find_cli()
        if cli is None:
            return {"status": "no_cli", "why": "the Claude Code CLI wasn't found"}
        if not auth_status(cli, runner)["loggedIn"]:
            return {"status": "signed_out", "why": "the Claude Code CLI isn't signed in"}
        rec = inbox.claim(rid, label="daytime run")
        session_id = str(uuid.uuid4())
        cmd = run_command(cli, mode, f"Basil: {short_name(rec, 60).split(': ', 1)[-1]}", session_id)
        started = time.time()
        timed_out, code, out = False, None, ""
        _handoff_flag(inbox.root).write_text(rid, encoding="utf-8")
        try:
            main = run_tree if runner is subprocess.run else runner  # a hung run's tools stop with it
            proc = main(cmd, input=build_prompt(rec), cwd=str(ROOT), env=clean_env(), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout_s, creationflags=NO_WINDOW)
            code, out = proc.returncode, proc.stdout
        except subprocess.TimeoutExpired as exc:
            timed_out, out = True, exc.stdout or ""
        finally:
            _handoff_flag(inbox.root).unlink(missing_ok=True)
        data = parse_result(out)
        record = {"request_id": rid, "attempt": rec.get("attempts"), "session_id": session_id, "mode": mode,
                  "started": datetime.fromtimestamp(started).isoformat(timespec="seconds"),
                  "seconds": round(time.time() - started), "exit_code": code, "timed_out": timed_out,
                  "subtype": data.get("subtype"), "is_error": data.get("is_error"),
                  "result": clean(data.get("result"), 2000), "total_cost_usd": data.get("total_cost_usd"),
                  "num_turns": data.get("num_turns"),
                  "permission_denials": [d.get("tool_name") for d in data.get("permission_denials") or []
                                         if isinstance(d, dict)]}
        runs = inbox.root / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        (runs / f"{rid}-{rec.get('attempts')}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1),
                                                               encoding="utf-8")
        inbox.note_run(rid, session_id)
        status = close_after(inbox, rid, data, timed_out, code)
        return {"status": "ran", "closed_as": status, "session_id": session_id}
    finally:
        rl.release(lock)


# ---------------------------------------------------------------------- Basil's side: when to start one
def launch_detached(rid: str, mode: str) -> int:
    """Start ``scripts/claude_run.py run`` on its own, so it outlives a Basil restart (the run may restart him)."""
    if mode not in MODES:
        raise ValueError(f"not a permission mode Basil may start Claude Code in: {mode!r}")
    logs = ROOT / "data" / "claude_requests" / "runs"
    logs.mkdir(parents=True, exist_ok=True)
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    with (logs / f"{rid}.log").open("a", encoding="utf-8") as out:
        proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "claude_run.py"), "run", rid, "--mode", mode],
                                cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                creationflags=flags, close_fds=True)
    return proc.pid


def game_exe() -> str:
    """A program that holds builds back while it runs, for a game that doesn't take the whole screen."""
    return os.environ.get("BASIL_GAME_EXE", "").strip()


def fullscreen_game() -> bool:
    """Windows says a Direct3D program holds the whole screen (QUNS_RUNNING_D3D_FULL_SCREEN): any game, not only
    one. shortcut: a borderless-window game doesn't report this, so name it in BASIL_GAME_EXE."""
    state = ctypes.c_int(0)
    try:
        failed = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    except (AttributeError, OSError):
        return False
    return not failed and state.value == 3


def game_running() -> bool:
    if sys.platform != "win32":
        return False
    if fullscreen_game():
        return True
    name = game_exe()
    if not name:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"], capture_output=True, text=True,
                             errors="replace", timeout=15, creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return name.lower() in out.lower()


class DaytimeRuns:
    """In the daytime, start a run for the oldest waiting request, one at a time. Off when no mode is set."""

    def __init__(self, inbox: ClaudeInbox, mode: str, now_fn: Callable[[], datetime], lock: Path,
                 launch: Callable[[str, str], Any] = launch_detached,
                 ready_fn: Callable[[], bool] | None = None, time_fn: Callable[[], float] = time.time,
                 game_fn: Callable[[], bool] = lambda: False) -> None:
        self.game_fn = game_fn
        self.inbox = inbox
        self.mode = mode if mode in MODES else ""
        self.now_fn = now_fn
        self.lock = Path(lock)
        self.launch = launch
        self.ready_fn = ready_fn or self._signed_in
        self._time = time_fn
        self._ready: tuple[float, bool] | None = None
        self._launched: dict[str, float] = {}

    @staticmethod
    def _signed_in() -> bool:
        cli = find_cli()
        return cli is not None and bool(auth_status(cli)["loggedIn"])

    @property
    def enabled(self) -> bool:
        return bool(self.mode)

    def daytime(self) -> bool:
        return not in_overnight_window(self.now_fn())

    def busy(self) -> bool:
        """A builder run or another daytime run holds the run lock."""
        try:
            held = json.loads(self.lock.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return self._time() - float(held.get("since") or 0) < STALE_S

    def ready(self) -> bool:
        """The CLI is there and signed in (asked at most every 10 minutes, every 2 while it isn't)."""
        now = self._time()
        if self._ready is not None and now - self._ready[0] < (600 if self._ready[1] else 120):
            return self._ready[1]
        try:
            ok = bool(self.ready_fn())
        except Exception:  # noqa: BLE001 - a broken CLI just means "not now"
            ok = False
        self._ready = (now, ok)
        return ok

    def would_start(self) -> bool:
        return self.enabled and self.daytime() and self.ready()

    def maybe_start(self) -> dict[str, Any] | None:
        if not (self.enabled and self.daytime()) or self.busy():
            return None
        now = self._time()
        waiting = [r for r in self.inbox.queue() if now - self._launched.get(r["id"], 0) > 300]
        if not waiting or not self.ready() or self.game_fn():
            return None
        rec = waiting[0]
        self._launched[rec["id"]] = now
        self.launch(rec["id"], self.mode)
        return rec


# ---------------------------------------------------------------------- scripts/claude_run.py
def _print(text: str) -> None:
    text = said(text)
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), flush=True)


def cli_main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="claude_run.py", description="Claude Code runs that Basil starts.")
    ap.add_argument("command", choices=["login", "check", "run"])
    ap.add_argument("id", nargs="?", default="")
    ap.add_argument("--mode", default="")
    ap.add_argument("--force-window", action="store_true", help="run even inside the overnight window")
    args = ap.parse_args(argv)
    cli = find_cli()
    if args.command == "run":
        if not args.id or not args.mode:
            _print("run needs a request id and --mode")
            return 2
        outcome = run_request(args.id, args.mode, cli=cli, force_window=args.force_window)
        _print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {json.dumps(outcome)}")
        return 0 if outcome["status"] in ("ran", "skipped", "busy") else 1
    if cli is None:
        _print("The Claude Code CLI wasn't found (not on PATH, and no copy in the Claude app's folder).")
        return 1
    _print(f"Claude Code CLI: {cli}")
    status = auth_status(cli)
    if args.command == "login":
        if status["loggedIn"]:
            _print(f"Already signed in ({status['authMethod'] or 'signed in'}). Nothing to do.")
            return 0
        _print("Opening the sign-in. Approve it in the browser with your Claude account; nothing else is needed.")
        subprocess.call([str(cli), "auth", "login"], env=clean_env(), cwd=str(ROOT))
        status = auth_status(cli)
        _print("Signed in. Basil can start daytime runs now." if status["loggedIn"]
               else "Still not signed in. Run this again to retry.")
        return 0 if status["loggedIn"] else 1
    _print(f"Signed in: {status['loggedIn']} ({status['authMethod'] or 'none'}"
           f"{', ' + status['subscriptionType'] if status['subscriptionType'] else ''})")
    if not status["loggedIn"]:
        return 1
    started = time.time()
    try:
        proc = subprocess.run([str(cli), "-p", "--output-format", "json", "--tools", "", "--no-session-persistence",
                               "--permission-prompts", "none"], input="Reply with exactly the word OK.",
                              cwd=str(ROOT), env=clean_env(), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=180, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _print(f"The test run didn't finish: {type(exc).__name__}")
        return 1
    data = parse_result(proc.stdout)
    reply = str(data.get("result") or "").strip()
    _print(f"Test run (no tools, nothing saved): {reply[:80]!r} in {time.time() - started:.0f}s, exit {proc.returncode}, "
           f"error={data.get('is_error')}")
    return 0 if "OK" in reply.upper() and not data.get("is_error") else 1
