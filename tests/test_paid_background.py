"""A new install spends nothing nobody asked for; opted in, it stops at the daily cap. Every paid client is faked."""
from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import paid, server
from basil.app import BasilApp
from basil.clock import Clock
from basil.config import Settings
from basil.db import Database
from basil.voice.tts import ElevenLabsTTS

from tests.conftest import CHICAGO, FakeAnthropic, text_message
from tests.test_local_engine import FakeModelServer

# a Monday that is the 1st, then a Sunday evening and a quarter's last days: every schedule has a window
SCHEDULE = [datetime(2027, 2, 1, h, 5, tzinfo=CHICAGO) for h in (0, 2, 6, 8, 9, 12, 18, 22)] + [
    datetime(2027, 2, 7, 18, 5, tzinfo=CHICAGO), datetime(2027, 3, 29, 9, 5, tzinfo=CHICAGO)]


def calls(claude: FakeAnthropic) -> int:
    return len(claude.stream_calls) + len(claude.create_calls)


def fresh_settings(tmp_path: Path) -> Settings:
    s = Settings(data_dir=tmp_path / "data", workspace_dir=tmp_path / "data" / "workspace",
                 skills_dir=tmp_path / "data" / "skills", seed_profile=str(tmp_path / "none.yaml"),
                 mcp_config=str(tmp_path / "none.json"), mindmap_seed=str(tmp_path / "none.json"),
                 home_layout=str(tmp_path / "none.json"), google_token=str(tmp_path / "data" / "g.json"),
                 google_credentials=str(tmp_path / "none.json"), ha_entity_map=str(tmp_path / "none.json"),
                 garmin_tokenstore=str(tmp_path / "data" / "garmin"), tts_backend="browser", stt_backend="none")
    s.ensure_dirs()
    return s


async def run_schedules(clock: Clock, times: list[datetime], real_sleep: Any) -> None:
    for at in times:
        clock.freeze(at)
        await real_sleep(0.6)


async def test_fresh_store_pays_for_nothing_until_asked_then_stops_at_the_cap(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_sleep = asyncio.sleep

    async def fast(delay: float, result: Any = None) -> Any:
        return await real_sleep(min(delay, 0.05), result)

    monkeypatch.setattr(asyncio, "sleep", fast)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-a-key")
    s = fresh_settings(tmp_path)
    assert s.daily_budget_usd > 0  # the shipped default has a cap
    claude = FakeAnthropic()
    clock = Clock("America/Chicago")
    clock.freeze(SCHEDULE[0])

    for _restart in range(2):  # off survives a restart
        app = BasilApp(s, claude, clock=clock, background=True, mcp_config={})
        await app.start()
        try:
            assert paid.state(app.db) == "off"
            await run_schedules(clock, SCHEDULE, real_sleep)
            assert calls(claude) == 0, claude.stream_calls[:1] or claude.create_calls[:1]
        finally:
            await app.stop()

    app = BasilApp(s, claude, clock=clock, background=True, mcp_config={})
    await app.start()
    try:
        clock.freeze(datetime(2027, 4, 5, 14, 0, tzinfo=CHICAGO))
        await app.briefing.run(speak=False)  # asked for: works with the switch off
        asked_for = calls(claude)
        assert asked_for >= 1
        with paid.unattended():
            with pytest.raises(paid.Refused):
                app.brain.client.messages.create(model="x")

        app.switchboard.set("paid_background", "on")
        clock.freeze(datetime(2027, 4, 6, 8, 5, tzinfo=CHICAGO))
        await real_sleep(1.5)
        assert calls(claude) > asked_for  # opted in: the timed briefing is written by the model
        opted_in = calls(claude)

        day = datetime(2027, 4, 12, 2, 5, tzinfo=CHICAGO)
        clock.freeze(day)
        app.usage.record(s.model, {"input_tokens": 50_000_000}, "chat")  # far past any cap
        assert app.brain.over_budget()
        await run_schedules(clock, [day + timedelta(hours=h) for h in (0, 4, 6, 7, 10, 16, 20)], real_sleep)
        assert calls(claude) == opted_in
        with paid.unattended():
            for client in (app.brain.client, app.vision.analyzer.client):
                with pytest.raises(paid.Refused):
                    client.messages.create(model="x")
        reply = await app.brain.ask("brief", session="briefing", source="staff")
        assert reply.stop_reason == "budget" and calls(claude) == opted_in
        await app.brain.ask("hello", session="chat", source="chat")  # the user can still talk
        assert calls(claude) > opted_in
    finally:
        await app.stop()


class Billed:
    def __init__(self) -> None:
        self.made: list[str] = []
        made = self.made

        class Batches:
            def create(self, **k: Any) -> None:
                made.append("batch")

        class Messages:
            batches = Batches()

            def create(self, **k: Any) -> None:
                made.append("create")

            def stream(self, **k: Any) -> None:
                made.append("stream")

        self.messages = Messages()
        self.beta = type("Beta", (), {"messages": Messages()})()

    def with_options(self, **k: Any) -> "Billed":
        return self


def test_every_billed_method_asks_the_guard(tmp_path: Path) -> None:
    db = Database(tmp_path / "d.db")
    cap = [0.0]
    guard = paid.Guard(db, lambda: False, lambda: cap[0])
    client = Billed()
    assert paid.gate(client, guard) is client  # a store from before the switch: as before
    db.set_setting(paid.KEY, "off")
    gated = paid.gate(client, guard)
    tries = [lambda: gated.messages.create(), lambda: gated.messages.batches.create(),
             lambda: gated.beta.messages.stream(), lambda: gated.with_options(max_retries=0).messages.create()]
    for attempt in tries:
        with pytest.raises(paid.Refused, match="off"):
            attempt()
    assert client.made == []
    with paid.asked():
        for attempt in tries:
            attempt()
    assert len(client.made) == 4
    db.set_setting(paid.KEY, "on")
    with pytest.raises(paid.Refused, match="need a daily spend cap"):
        gated.messages.create()
    cap[0] = 5.0
    gated.messages.create()
    with paid.unattended(), paid.asked():  # a timed briefing calls the brain as "voice": still unattended
        assert paid.ASKED.get() is False


async def test_the_cloud_voice_is_not_billed_unasked(tmp_path: Path) -> None:
    db = Database(tmp_path / "d.db")
    db.set_setting(paid.KEY, "off")

    class NoNetwork:
        def post(self, *a: Any, **k: Any) -> None:
            raise AssertionError("billed")

    tts = ElevenLabsTTS("dummy", "voice", session=NoNetwork())  # type: ignore[arg-type]
    tts.guard = paid.Guard(db, lambda: False, lambda: 5.0)
    with pytest.raises(paid.Refused):
        await tts.synthesize("hello")


@pytest.mark.parametrize("method,path,asked", [
    ("POST", "/api/chat", True), ("GET", "/api/today", None), ("POST", "/api/inbox/ingest", False),
    ("POST", "/api/cameras/porch/upload", False), ("POST", "/api/cameras/porch/analyze", True)])
async def test_only_a_screen_press_counts_as_asking(method: str, path: str, asked: bool | None) -> None:
    async def handler(request: Any) -> Any:
        return paid.ASKED.get()

    request = dataclasses.make_dataclass("R", ["method", "path"])(method, path)
    assert await server.asked_middleware(request, handler) is asked


async def test_room_speech_costs_nothing_while_paid_jobs_are_off(settings: Settings, clock: Clock) -> None:
    """Nobody has said who an overheard line is for yet, so judging it is not a request the user made."""
    class Heard:
        async def transcribe(self, audio: bytes) -> str:
            return audio.decode()

    claude = FakeAnthropic()
    basil = BasilApp(settings, claude, clock=clock, background=False, mcp_config={})
    await basil.start()
    voice = basil.voice
    voice.stt = Heard()
    basil.db.set_setting(paid.KEY, "off")
    before = calls(claude)
    for words, kw in ((b"did you feed the dog yet", {"implicit": True}),
                      (b"hey baby come on over", {"wake_check": True})):
        assert (await voice.handle_audio(words, **kw)).handled_by == "ignored", words
    assert calls(claude) == before
    await basil.stop()


async def test_background_local_with_the_model_gone_and_fallback_on_pays_only_after_opt_in(
        settings: Settings, clock: Clock) -> None:
    """Fresh store, background=Local, Claude fallback on: with paid background jobs off that is zero Claude calls."""
    async with FakeModelServer([], model="gpt-oss:20b-preview") as other:  # a similar name is not the model
        settings = dataclasses.replace(settings, local_llm_url=other.url, local_llm_model="gpt-oss:20b")
        claude = FakeAnthropic(script=[text_message("Claude here.")])
        for restart in (False, True):
            basil = BasilApp(settings, claude, clock=clock, background=False, mcp_config={})
            await basil.start()
            try:
                if not restart:
                    basil.db.set_setting(paid.KEY, "off")
                    basil.db.set_setting("brain.background", "local")
                    basil.db.set_setting("brain.claude_fallback", "on")
                    continue
                brain = basil.brain
                assert (paid.state(basil.db), brain.mode(), brain.background_mode(), brain.claude_fallback()) == (
                    "off", "claude", "local", True)
                with pytest.raises(paid.Refused, match="paid background jobs are off"):  # an error, never a reply
                    await brain.ask("nightly note", session="zz-test-a", source="scheduler")
                assert calls(claude) == 0
                basil.db.set_setting(paid.KEY, "on")
                reply = await brain.ask("nightly note", session="zz-test-b", source="scheduler")
                assert reply.engine == "claude" and calls(claude) == 1
            finally:
                await basil.stop()


async def test_saved_through_the_screen_then_restarted_nothing_is_paid_until_opted_in(
        tmp_path: Path, clock: Clock) -> None:
    """The shipped default, the choices saved by the routes a screen uses, a restart, then an explicit opt-in."""
    async with FakeModelServer([], model="gpt-oss:20b-preview") as other:  # a similar name is not the model
        s = dataclasses.replace(fresh_settings(tmp_path), local_llm_url=other.url, local_llm_model="gpt-oss:20b")
        claude = FakeAnthropic(script=[text_message("Claude here.")])

        async def start() -> tuple[BasilApp, TestClient]:
            basil = BasilApp(s, claude, clock=clock, background=False, mcp_config={})
            await basil.start()
            web = TestClient(TestServer(server.create_app(basil)))
            await web.start_server()
            return basil, web

        basil, web = await start()
        try:
            assert paid.state(basil.db) == "off"  # before anything has written a setting
            resp = await web.post("/api/brain", json={"background": "local", "claude_fallback": True})
            assert resp.status == 200, await resp.text()
        finally:
            await web.close()
            await basil.stop()

        basil, web = await start()
        done: list[dict[str, Any]] = []
        basil.bus.subscribe("brain.done", lambda event: _keep(done, event.data))
        try:
            brain = basil.brain
            assert (paid.state(basil.db), brain.background_mode(), brain.claude_fallback()) == ("off", "local", True)
            with pytest.raises(paid.Refused, match="paid background jobs are off"):
                await brain.ask("nightly note", session="zz-test-a", source="scheduler")
            await asyncio.sleep(0.05)
            assert calls(claude) == 0 and done == []

            resp = await web.post("/api/settings", json={"key": "paid_background", "value": "on"})
            assert resp.status == 200, await resp.text()
            reply = await brain.ask("nightly note", session="zz-test-b", source="scheduler")
            await asyncio.sleep(0.05)
            assert calls(claude) == 1
            assert reply.engine == "claude" and [d["engine"] for d in done] == [reply.engine]
        finally:
            await web.close()
            await basil.stop()


async def _keep(into: list[dict[str, Any]], data: dict[str, Any]) -> None:
    into.append(data)
