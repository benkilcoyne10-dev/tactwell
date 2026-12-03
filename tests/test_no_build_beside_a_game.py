"""Basil never starts a daytime build while the user is in a game. Nothing is launched."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from basil import claude_runner
from basil.claude_inbox import ClaudeInbox
from basil.claude_runner import DaytimeRuns

DAY = datetime(2026, 11, 26, 13, 0, tzinfo=ZoneInfo("America/Chicago"))


def test_a_request_waits_until_the_game_is_closed(tmp_path: Path) -> None:
    box = ClaudeInbox(tmp_path / "claude_requests", None, now_fn=lambda: DAY)
    rid = box.add("make the clock bigger")["id"]
    started: list[str] = []
    playing = [True]
    runs = DaytimeRuns(box, "auto", now_fn=lambda: DAY, lock=tmp_path / "lock",
                       launch=lambda r, m: started.append(r), ready_fn=lambda: True, game_fn=lambda: playing[0])
    assert runs.maybe_start() is None and not started
    playing[0] = False
    assert runs.maybe_start()["id"] == rid and started == [rid]


def test_the_game_is_found_in_the_task_list(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    class Done:
        stdout = "SomeGame.exe              4120 Console    1  2,000,000 K\n"

    monkeypatch.setattr(claude_runner.sys, "platform", "win32")
    monkeypatch.setattr(claude_runner.subprocess, "run", lambda *a, **k: Done())
    monkeypatch.setenv("BASIL_GAME_EXE", "SomeGame.exe")
    monkeypatch.setattr(claude_runner, "fullscreen_game", lambda: False)
    assert claude_runner.game_running()
    Done.stdout = "INFO: No tasks are running which match the specified criteria.\n"
    assert not claude_runner.game_running()
    assert "SomeGame.exe" in claude_runner._game_rule()
    monkeypatch.delenv("BASIL_GAME_EXE")
    Done.stdout = "anything"
    assert not claude_runner.game_running() and claude_runner._game_rule() == ""


def test_any_fullscreen_game_counts(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(claude_runner.sys, "platform", "win32")
    monkeypatch.setattr(claude_runner, "fullscreen_game", lambda: True)
    monkeypatch.setattr(claude_runner.subprocess, "run", lambda *a, **k: 1 / 0)  # the task list isn't needed
    assert claude_runner.game_running()
