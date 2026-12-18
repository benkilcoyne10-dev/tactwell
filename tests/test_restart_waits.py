"""Dec 14, 10:13: a planned restart ended Basil in the middle of answering the user's typed question, and the reply was
lost. Basil now says when the user is talking to him, and a planned restart waits for that to be over (ten minutes at
most). No process is started or stopped here."""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import supervise
from basil.busy import Busy
from basil.server import create_app
from tests.test_supervise import Child

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ Basil knows when the user is talking to him
def test_a_turn_is_counted_while_it_runs_and_timed_after() -> None:
    now = [100.0]
    busy = Busy(clock=lambda: now[0])
    assert busy.state() == {"turns": 0, "idle_s": None}  # nobody has talked to him since he started
    with busy.turn():
        now[0] += 30
        assert busy.state() == {"turns": 1, "idle_s": 30.0}
    now[0] += 45
    assert busy.state() == {"turns": 0, "idle_s": 45.0}  # counted from the end of the reply
    with pytest.raises(ValueError):
        with busy.turn():
            raise ValueError("the reply failed")
    assert busy.state()["turns"] == 0


@pytest.fixture
async def app(settings, fake_client):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    basil = BasilApp(settings, client=fake_client, background=False)
    yield basil
    basil.db.close()


async def test_a_typed_question_is_a_turn_until_its_answered(app, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    seen: list[int] = []

    async def chat(text: str, session: str, source: str, images: Any, room: Any) -> dict[str, Any]:
        seen.append(app.busy.turns)
        return {"reply": "ok", "handled_by": "test"}

    monkeypatch.setattr(app, "_chat", chat)
    await app.chat("what about github scout idea 3", session="console", source="hud")
    assert seen == [1] and app.busy.state()["turns"] == 0 and app.busy.state()["idle_s"] is not None
    quiet = Busy()
    app.busy = quiet
    await app.chat("a sensor's own report", session="x", source="automation")
    assert seen == [1, 0] and quiet.state()["idle_s"] is None  # only the user's own turns hold a restart


async def test_a_spoken_question_is_a_turn_too(app) -> None:  # type: ignore[no-untyped-def]
    assert app.voice.busy is app.busy
    assert (await app.voice.handle_text("what time is it", require_wake=True)).handled_by == "ignored"
    assert app.busy.state()["idle_s"] is None  # room talk that wasn't for him
    await app.voice.handle_text("hey basil what time is it", require_wake=True)
    assert app.busy.state() == {"turns": 0, "idle_s": pytest.approx(0, abs=5)}


async def test_ping_says_whether_the_user_is_talking(app) -> None:  # type: ignore[no-untyped-def]
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        with app.busy.turn():
            ping = await (await client.get("/api/ping")).json()
        assert ping["ok"] and ping["busy"]["turns"] == 1
    finally:
        await client.close()


# ------------------------------------------------------------------ the restart waits
def test_when_a_restart_should_wait() -> None:
    assert supervise.talking(None) == ""  # Basil is down, or an older Basil that doesn't say: nothing to wait for
    assert supervise.talking({"turns": 0, "idle_s": None}) == ""
    assert supervise.talking({"turns": 1, "idle_s": 900.0}) == "a reply to the user is in progress"
    assert supervise.talking({"turns": 0, "idle_s": 119.0}) == "The user talked to Basil 119 s ago"
    assert supervise.talking({"turns": 0, "idle_s": 120.0}) == ""


class Fake:
    """The supervisor's clock and sleeps; Basil's answers to "are you busy?", one per look."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, logs: Path, answers: list[dict[str, Any] | None]) -> None:
        self.slept: list[float] = []
        self.answers = list(answers)
        monkeypatch.setattr(supervise, "LOGS", logs)
        monkeypatch.setattr(supervise, "time", SimpleNamespace(time=time.time, sleep=self.slept.append,
                                                               ctime=time.ctime, strftime=time.strftime))

    def read(self) -> dict[str, Any] | None:
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def test_it_waits_for_the_reply_and_two_quiet_minutes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = Fake(monkeypatch, tmp_path, [{"turns": 1, "idle_s": 0.0}, {"turns": 1, "idle_s": 5.0},
                                         {"turns": 0, "idle_s": 60.0}, {"turns": 0, "idle_s": 121.0}])
    assert supervise.wait_quiet(world.read) == "ok: quiet after 15 s"
    assert world.slept == [5.0, 5.0, 5.0]
    assert supervise.wait_quiet(lambda: None) == "ok: quiet"  # nobody talking: no wait at all
    assert world.slept == [5.0, 5.0, 5.0]


def test_it_never_waits_longer_than_ten_minutes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = Fake(monkeypatch, tmp_path, [{"turns": 1, "idle_s": 0.0}])  # a reply that never ends
    assert supervise.wait_quiet(world.read) == "ok: waited the full 600 s (a reply to the user is in progress); going ahead"
    assert sum(world.slept) == supervise.MAX_WAIT_S == 600 and supervise.QUIET_S == 120


def test_the_supervisor_restarts_basil_when_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(supervise, "LOGS", tmp_path)
    child = Child(runs_until_stopped=True)
    (tmp_path / "basil.restart").write_text("now", encoding="utf-8")
    assert supervise.watch(child, every_s=0.01) == (0, True) and child.terminated
    assert not (tmp_path / "basil.restart").exists() and not supervise.stopped()  # taken once; he comes straight back


def test_restart_waits_then_asks_the_supervisor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = Fake(monkeypatch, tmp_path, [{"turns": 1, "idle_s": 0.0}, None])
    monkeypatch.setattr(supervise, "busy", world.read)
    flag = tmp_path / "basil.restart"
    assert supervise.restart().startswith("fail: no supervisor is running") and not flag.exists()

    watching = supervise.hold(tmp_path / "supervise.lock")
    try:
        took: list[float] = []

        def sleep(seconds: float) -> None:  # the supervisor's 2 s look: it takes the flag
            took.append(seconds)
            flag.unlink(missing_ok=True)

        monkeypatch.setattr(supervise.time, "sleep", sleep)
        assert supervise.restart() == "ok: quiet; Basil is restarting" and took == [1]
        assert world.slept == [5.0]  # the first try waited out the reply before it looked for a supervisor
        monkeypatch.setattr(supervise.time, "sleep", took.append)  # a supervisor from before this change: it never looks
        assert supervise.restart().startswith("fail: the running supervisor is older") and not flag.exists()
    finally:
        watching.close()


def test_the_restart_scripts_wait_first() -> None:
    deploy = (ROOT / "scripts" / "deploy.ps1").read_text(encoding="utf-8")
    assert deploy.index("basil.supervise wait-quiet") < deploy.index("'-m basil serve'")
    prompt = ROOT / "scripts" / "overnight_prompt.md"
    if prompt.is_file():  # the overnight builder is the private build's; the export leaves it out
        assert "basil.supervise wait-quiet" in prompt.read_text(encoding="utf-8")


def test_the_commands_print_one_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(supervise, "LOGS", tmp_path)
    monkeypatch.setattr(supervise, "busy", lambda port=8765: None)
    monkeypatch.setattr(supervise.os, "chdir", lambda path: None)
    assert supervise.main(["wait-quiet"]) == 0 and capsys.readouterr().out == "ok: quiet\n"
    assert supervise.main(["restart"]) == 1 and capsys.readouterr().out.startswith("fail: no supervisor")
