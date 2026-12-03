"""The command Basil starts a daytime run with is one the script accepts. Nothing is launched."""
from __future__ import annotations

from pathlib import Path

from basil import claude_runner


def test_the_launch_command_reaches_the_run(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    started: list[list[str]] = []
    ran: list[tuple[str, str, bool]] = []

    class Proc:
        pid = 7

        def __init__(self, argv, **_kw) -> None:  # type: ignore[no-untyped-def]
            started.append(argv)

    def run_request(rid, mode, *, cli=None, force_window=False):  # type: ignore[no-untyped-def]
        ran.append((rid, mode, force_window))
        return {"status": "ran"}

    script = claude_runner.ROOT / "scripts" / "claude_run.py"
    monkeypatch.setattr(claude_runner, "ROOT", tmp_path)  # the run's log goes to a temp folder
    monkeypatch.setattr(claude_runner.subprocess, "Popen", Proc)
    monkeypatch.setattr(claude_runner, "run_request", run_request)
    monkeypatch.setattr(claude_runner, "find_cli", lambda: None)
    assert claude_runner.launch_detached("req-1", "auto") == 7
    argv = started[0]
    assert Path(argv[1]) == tmp_path / "scripts" / "claude_run.py" and script.is_file()
    compile(script.read_text(encoding="utf-8"), str(script), "exec")
    assert claude_runner.cli_main(argv[2:]) == 0 and ran == [("req-1", "auto", False)]
