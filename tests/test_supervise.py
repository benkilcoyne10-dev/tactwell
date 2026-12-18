"""Basil comes back by himself after a crash, and the reason is kept. No process is started here: Popen is a fake."""
from __future__ import annotations

import argparse
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from basil import supervise
from basil.__main__ import cmd_serve

ROOT = Path(__file__).resolve().parent.parent


class Done(Exception):
    """Ends the supervisor's endless loop from a fake."""


class Child:
    def __init__(self, code: int = 0, runs_until_stopped: bool = False) -> None:
        self.code, self.forever, self.terminated = code, runs_until_stopped, False

    def wait(self, timeout: float | None = None) -> int:
        if self.forever and not self.terminated:
            raise subprocess.TimeoutExpired("basil", timeout or 0)
        return self.code

    def terminate(self) -> None:
        self.terminated = True


class World:
    """The supervisor's clock, sleeps and child processes, all fake."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, logs: Path, runs: list[tuple[float, int]],
                 writes: str = "") -> None:
        self.now, self.sleeps, self.started = 1_000_000.0, [], []  # type: ignore[var-annotated]
        self.runs, self.writes = list(runs), writes
        monkeypatch.setattr(supervise, "LOGS", logs)
        monkeypatch.setattr(supervise, "basil_up", lambda port=8765: False)
        monkeypatch.setattr(supervise, "windows_says", lambda at: "")
        monkeypatch.setattr(supervise, "time", SimpleNamespace(time=lambda: self.now, sleep=self.sleep,
                                                               ctime=time.ctime, strftime=time.strftime))
        monkeypatch.setattr(supervise.subprocess, "Popen", self.popen)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def popen(self, cmd: list[str], **kw: Any) -> Child:
        if not self.runs:
            raise Done
        self.started.append(cmd)
        ran, code = self.runs.pop(0)
        self.now += ran
        if self.writes:
            kw["stdout"].write(self.writes)
            kw["stdout"].flush()
        return Child(code)


# ------------------------------------------------------------------ the locks: never a second copy
def test_a_lock_is_held_by_one_holder_and_free_again_when_it_lets_go(tmp_path: Path) -> None:
    lock = tmp_path / "logs" / "serve.lock"
    assert not supervise.held(lock)
    mine = supervise.hold(lock)
    assert mine is not None and supervise.hold(lock) is None and supervise.held(lock)
    mine.close()  # what Windows does for a process that ended, however it ended
    assert not supervise.held(lock)


def test_windows_drops_the_lock_of_a_process_that_was_killed(tmp_path: Path) -> None:
    """The real thing, across two processes: a tiny Python holds the lock, is killed, and the lock is free."""
    import sys

    lock = tmp_path / "serve.lock"
    code = ("import sys, time; from pathlib import Path; from basil.supervise import hold; "
            "h = hold(Path(sys.argv[1])); print('held' if h else 'refused', flush=True); time.sleep(60)")
    holder = subprocess.Popen([sys.executable, "-c", code, str(lock)], stdout=subprocess.PIPE, text=True, cwd=ROOT)
    try:
        assert holder.stdout.readline().strip() == "held"
        assert supervise.held(lock) and supervise.hold(lock) is None
    finally:
        holder.kill()
        holder.wait(timeout=10)
        holder.stdout.close()
    end = time.monotonic() + 5  # the venv's python.exe is a launcher: the real Python under it ends a moment later
    while supervise.held(lock) and time.monotonic() < end:
        time.sleep(0.05)
    assert not supervise.held(lock)


def test_a_second_supervisor_exits_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(monkeypatch, tmp_path, [(700, 0)])
    first = supervise.hold(tmp_path / "supervise.lock")
    assert supervise.supervise() == 0 and world.started == []
    first.close()


def test_basil_isnt_started_beside_a_copy_someone_else_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(monkeypatch, tmp_path, [(700, 0)])
    theirs = supervise.hold(tmp_path / "serve.lock")  # a terminal copy, or the one a deploy started

    def sleep(seconds: float) -> None:
        world.sleeps.append(seconds)
        if len(world.sleeps) == 3:
            theirs.close()  # that copy stopped

    monkeypatch.setattr(supervise.time, "sleep", sleep)
    with pytest.raises(Done):
        supervise.supervise()
    assert world.sleeps[:3] == [5, 5, 5] and len(world.started) == 1  # waited, then took over: never left unwatched
    assert world.started[0][1:] == ["-m", "basil", "serve"]


def test_serve_refuses_to_be_a_second_copy(settings, capsys: pytest.CaptureFixture[str]) -> None:  # type: ignore[no-untyped-def]
    running = supervise.hold(Path(settings.data_dir) / "logs" / "serve.lock")
    try:
        assert cmd_serve(settings, argparse.Namespace(host=None, port=None)) == 3
        assert "already running" in capsys.readouterr().out
    finally:
        running.close()


# ------------------------------------------------------------------ the reason is kept
def test_exit_codes_read_as_what_happened() -> None:
    assert supervise.why(3221225477) == "exit 3221225477 (0xC0000005): access violation, a crash in native code"
    assert supervise.why(4294967295) == "exit 4294967295 (0xFFFFFFFF): ended from outside (Stop-Process, Task Manager)"
    assert supervise.why(-1) == supervise.why(4294967295)
    assert supervise.why(1) == "exit 1" and supervise.why(3) == "exit 3: another copy was already running"


def test_a_crash_is_kept_with_basils_last_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = "".join(f"line {i}\n" for i in range(60)) + "Fatal Python error: access violation\n"
    world = World(monkeypatch, tmp_path, [(268, 3221225477)], writes=said)
    monkeypatch.setattr(supervise, "windows_says", lambda at: "Windows logged that Python crashed at 7:26 PM.")
    with pytest.raises(Done):
        supervise.supervise()
    kept = (tmp_path / "crashes.log").read_text(encoding="utf-8")
    assert "Basil stopped after 268 s, exit 3221225477 (0xC0000005): access violation, a crash in native code. " \
           "Windows logged that Python crashed at 7:26 PM. ====" in kept
    assert "Fatal Python error: access violation" in kept and "line 59" in kept and "line 10\n" not in kept
    assert kept.count("\n") == supervise.TAIL_LINES + 1  # the reason, then his last 40 lines
    log = (tmp_path / "basil.log").read_text(encoding="utf-8")
    assert "==== Basil stopped after 268s (exit 3221225477) ====" in log  # the line other tools read is unchanged
    assert world.sleeps == [10]  # and he's started again seconds later


def test_a_clean_exit_isnt_called_a_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    World(monkeypatch, tmp_path, [(700, 0)])
    with pytest.raises(Done):
        supervise.supervise()
    assert not (tmp_path / "crashes.log").exists()


def test_the_crash_file_rotates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(supervise, "LOGS", tmp_path)
    monkeypatch.setattr(supervise, "CRASH_ROTATE_BYTES", 200)
    for i in range(12):
        supervise.record(f"Basil stopped, try {i}", "x" * 60)
    assert (tmp_path / "crashes.log.1").exists() and (tmp_path / "crashes.log").stat().st_size < 400
    assert supervise.last_lines(tmp_path / "missing.log") == ""


# ------------------------------------------------------------------ a limit on a broken start
def test_a_start_that_keeps_failing_is_tried_every_ten_minutes_not_in_a_loop(tmp_path: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(monkeypatch, tmp_path, [(4, 1)] * 7 + [(900, 1), (4, 1)])
    with pytest.raises(Done):
        supervise.supervise()
    assert world.sleeps == [10, 20, 30, 30, 600, 600, 600, 5, 10]  # five broken starts, then slow; a run that lasts resets it
    kept = (tmp_path / "crashes.log").read_text(encoding="utf-8")
    assert kept.count("5 starts in a row ended within 120 s: trying once every 10 minutes until one lasts") == 1


def test_the_backoff_never_passes_thirty_seconds_before_the_limit() -> None:
    assert supervise.next_delay(5, 700, 0) == 5 and supervise.next_delay(20, 30, 2) == 30
    assert supervise.next_delay(30, 3, supervise.GIVE_UP) == supervise.SLOW_S


# ------------------------------------------------------------------ a stop on purpose
def test_a_stop_on_purpose_ends_basil_and_nothing_restarts_him(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(monkeypatch, tmp_path, [])
    child = Child(1, runs_until_stopped=True)
    monkeypatch.setattr(supervise.subprocess, "Popen", lambda cmd, **kw: world.started.append(cmd) or child)

    def sleep(seconds: float) -> None:  # the supervisor only sleeps here once it's waiting on the flag
        raise Done

    monkeypatch.setattr(supervise.time, "sleep", sleep)
    assert supervise.watch(Child(7)) == (7, False)  # an exit by himself isn't "on purpose"
    assert "Stopping Basil" not in supervise.stop()  # no supervisor yet: says a hand-started copy is closed by hand
    (tmp_path / "basil.stopped").unlink()
    real_wait = child.wait

    def wait(timeout: float | None = None) -> int:
        if not child.terminated:
            (tmp_path / "basil.stopped").write_text("now", encoding="utf-8")  # the user runs "stop" while Basil is up
        return real_wait(timeout)

    child.wait = wait  # type: ignore[method-assign]
    with pytest.raises(Done):
        supervise.supervise()
    assert child.terminated and len(world.started) == 1  # ended, and not started again
    assert not (tmp_path / "crashes.log").exists()  # not a crash
    assert supervise.ensure(start=lambda *a, **k: pytest.fail("the watchdog started something")).startswith(
        "Basil is stopped on purpose")


def test_start_clears_the_stop_and_brings_the_supervisor_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    World(monkeypatch, tmp_path, [])
    monkeypatch.setattr(supervise.os, "chdir", lambda _p: None)
    started: list[Any] = []
    monkeypatch.setattr(supervise.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    assert supervise.main(["stop"]) == 0 and supervise.stopped()
    assert supervise.main(["start"]) == 0 and not supervise.stopped()
    assert len(started) == 1 and started[0][1:] == ["-m", "basil.supervise"]
    assert supervise.main(["bogus"]) == 2 and "usage" in capsys.readouterr().out


# ------------------------------------------------------------------ the watchdog
def test_the_watchdog_starts_a_missing_supervisor_and_never_basil_himself(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    World(monkeypatch, tmp_path, [])
    started: list[list[str]] = []
    assert supervise.ensure(start=lambda cmd, **kw: started.append(cmd)) == "Started the supervisor."
    assert len(started) == 1 and started[0][1:] == ["-m", "basil.supervise"] and "serve" not in started[0]
    assert "No supervisor was running and Basil was down: started one" in (tmp_path / "crashes.log").read_text("utf-8")
    watching = supervise.hold(tmp_path / "supervise.lock")  # the supervisor it started is alive
    assert supervise.ensure(start=lambda *a, **k: pytest.fail("a second supervisor")) == "The supervisor is running."
    watching.close()


def test_the_watchdog_still_starts_it_when_the_tasks_job_cant_be_left(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    World(monkeypatch, tmp_path, [])
    tries: list[int] = []

    def start(cmd: list[str], **kw: Any) -> None:
        tries.append(kw["creationflags"])
        if len(tries) == 1:
            raise PermissionError("the job doesn't allow breakaway")

    assert supervise.ensure(start=start) == "Started the supervisor." and len(tries) == 2


def test_the_install_command_is_printed_and_nothing_is_registered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(supervise.os, "chdir", lambda _p: None)
    monkeypatch.setattr(supervise, "LOGS", tmp_path)
    for name in ("run", "call", "Popen", "check_call", "check_output"):
        monkeypatch.setattr(supervise.subprocess, name, lambda *a, **k: pytest.fail("something was run"))
    assert supervise.main(["watchdog-task"]) == 0
    out = capsys.readouterr().out.strip()
    assert out.count("\n") == 0 and out.startswith("Register-ScheduledTask -TaskName 'Basil watchdog'")
    assert "-m basil.supervise ensure" in out and "New-TimeSpan -Minutes 1" in out
    assert "-ExecutionTimeLimit ([TimeSpan]::Zero)" in out  # a time limit would end Basil with the task


def test_a_deploy_restarts_basil_through_the_supervisor() -> None:
    script = (ROOT / "scripts" / "deploy.ps1").read_text(encoding="utf-8")
    assert "-ArgumentList '-m', 'basil.supervise'" in script
    assert "'-m', 'basil', 'serve'" not in script  # a bare copy: no log, nothing watching it (Dec 11)
    assert "$_.CommandLine -match '-m basil serve'" in script  # ends Basil, never his supervisor
