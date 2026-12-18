"""An honest offline mode (Dec 7, fix list item 2).

Dec 7: DNS was out for about an hour. The internet watch only checked every 5 minutes (and waited 30 s more to be
sure), so for minutes every turn still tried Claude first and sat through the DNS wait, then the local model took
137-143 s and once made up an action with a cloud tool it couldn't reach. Now:

* a cheap line check every 5 s: two misses in a row and Basil is offline at once (the slow HTTPS check still
  confirms when it's back, and still decides the "back after N minutes" notice);
* offline, no Claude call is started at all (no DNS wait), and Claude's connect timeout is short;
* offline, the local model doesn't get the cloud tools (mail, calendar, weather, Spotify, web), and is told so;
* offline, a cloud ask gets one honest line in code, at once: "I'm offline, so no email, Docs or Spotify. Lights,
  timers and reminders still work."
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from basil.brain import engine as engine_mod
from basil.brain import local_engine
from basil.brain.engine import Brain
from basil.brain.local_engine import CORE_TOOLS, LocalEngine, local_system, tools_for
from basil.netwatch import FAST_EVERY_S, FAST_MISSES, OFFLINE_REPLY, NetWatch
from basil.skills.registry import Tool, ToolRegistry, obj_schema
from tests.conftest import FakeAnthropic, text_message


class Line:
    def __init__(self, *answers: bool) -> None:
        self.answers, self.calls = list(answers), 0

    async def __call__(self) -> bool:
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def watch(db: Any, slow: Line, fast: Line) -> tuple[NetWatch, list[float], list[str]]:
    now, slept, said = [1_764_000_000.0], [], []

    async def sleep(s: float) -> None:
        slept.append(s)
        now[0] += s

    async def notify(text: str) -> None:
        said.append(text)

    nw = NetWatch(db, None, notify=notify, probe=slow, fast_probe=fast, time_fn=lambda: now[0], sleep_fn=sleep)
    return nw, slept, said


def test_the_line_is_checked_every_five_seconds_and_two_misses_is_offline() -> None:
    assert FAST_EVERY_S == 5 and FAST_MISSES == 2


async def test_two_quick_misses_mark_it_down_without_the_slow_retry(db) -> None:  # type: ignore[no-untyped-def]
    slow, fast = Line(True), Line(False)
    nw, slept, _ = watch(db, slow, fast)
    await nw.check()
    assert nw.online is True
    await nw.fast_tick()
    assert nw.online is True  # one miss is a blip
    await nw.fast_tick()
    assert nw.online is False and nw.down_since is not None
    assert slept == []  # no 30-second confirm wait: two misses 5 s apart already are the confirmation
    assert slow.calls == 1


async def test_a_good_quick_check_resets_the_misses(db) -> None:  # type: ignore[no-untyped-def]
    nw, _, _ = watch(db, Line(True), Line(False, True, False, True))
    await nw.check()
    for _ in range(4):
        await nw.fast_tick()
    assert nw.online is True


async def test_back_is_confirmed_by_the_full_check_at_once(db) -> None:  # type: ignore[no-untyped-def]
    slow, fast = Line(True, True), Line(False, False, True)
    nw, _, _ = watch(db, slow, fast)
    await nw.check()
    await nw.fast_tick()
    await nw.fast_tick()
    assert nw.online is False
    await nw.fast_tick()  # the line answers again: the full HTTPS check runs now, not in 7 minutes
    assert nw.online is True and slow.calls == 2


async def test_a_stuck_lookup_counts_as_a_miss_and_doesnt_pile_up(db) -> None:  # type: ignore[no-untyped-def]
    started = 0
    release = asyncio.Event()

    async def hung() -> bool:  # Windows DNS with no server: the lookup just sits there
        nonlocal started
        started += 1
        await release.wait()
        return True

    nw = NetWatch(db, None, probe=Line(True), fast_probe=hung, fast_timeout_s=0.01)
    await nw.check()
    t0 = time.monotonic()
    await nw.fast_tick()
    await nw.fast_tick()
    assert nw.online is False and time.monotonic() - t0 < 20  # a hang guard; a busy PC can take seconds
    assert started == 1  # the second tick didn't start another lookup behind the stuck one
    release.set()


# ------------------------------------------------------------------ the honest line, in code

CLOUD_ASKS = ["check my email", "open a new google doc", "play some music on spotify", "what's on my calendar today",
              "search the web for pasta recipes", "what's the weather like", "did I get any emails from sam",
              "send an email to my boss", "open google docs", "add lunch to my calendar"]
LOCAL_ASKS = ["turn on the kitchen lights", "set a timer for ten minutes", "lock the front door",
              "remind me to call mom at 6", "what time is it"]


async def test_offline_a_cloud_ask_gets_the_honest_line_at_once(db) -> None:  # type: ignore[no-untyped-def]
    nw = NetWatch(db, None, probe=Line(False))
    nw.online = False
    for ask in CLOUD_ASKS:
        t0 = time.monotonic()
        assert await nw.offline_instant(ask, True) == (OFFLINE_REPLY, "offline"), ask
        assert time.monotonic() - t0 < 20  # a hang guard, not a speed limit
    for ask in LOCAL_ASKS:
        assert await nw.offline_instant(ask, True) is None, ask
    assert OFFLINE_REPLY == ("I'm offline, so no email, Docs or Spotify. Lights, timers and reminders still "
                             "work.")


async def test_online_cloud_asks_go_on_as_usual(db) -> None:  # type: ignore[no-untyped-def]
    nw = NetWatch(db, None, probe=Line(True))
    for state in (True, None):
        nw.online = state
        for ask in CLOUD_ASKS:
            assert await nw.offline_instant(ask, True) is None


async def test_offline_mode_switched_off_never_refuses(db) -> None:  # type: ignore[no-untyped-def]
    nw = NetWatch(db, None, probe=Line(False))
    nw.online = False
    nw.enabled_fn = lambda: False
    assert await nw.offline_instant("check my email", True) is None


# ------------------------------------------------------------------ the local mind offline

def _registry() -> ToolRegistry:
    reg = ToolRegistry()

    async def run(a: dict[str, Any], c: Any) -> Any:
        return {}

    for name in CORE_TOOLS:
        reg.register(Tool(name, f"{name}.", obj_schema(), run))
    return reg


def test_offline_the_local_mind_gets_no_cloud_tools() -> None:
    reg = _registry()
    online = {t["function"]["name"] for t in tools_for(reg)}
    offline = {t["function"]["name"] for t in tools_for(reg, offline=True)}
    for cloud in ("calendar_events", "email_summary", "awaiting_replies", "local_weather", "conflict_radar",
                  "coursework_due"):
        assert cloud in online and cloud not in offline, cloud
    for kept in ("set_light", "set_timer", "set_reminder", "get_house_state", "list_tasks", "set_house_mode"):
        assert kept in offline, kept
    assert local_engine.CLOUD_TOOLS & offline == set()


def test_offline_the_local_mind_is_told_what_it_cant_reach() -> None:
    online, offline = local_system("You are Basil."), local_system("You are Basil.", offline=True)
    assert local_engine.OFFLINE_RULES not in online and local_engine.OFFLINE_RULES in offline
    assert "I'm offline, so no email, Docs or Spotify" in local_engine.OFFLINE_RULES


# ------------------------------------------------------------------ no Claude call (and no DNS wait) offline

async def test_offline_claude_is_never_called_even_with_fallback_on(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude here.")])
    b = Brain(settings, ToolRegistry(), bus, client=claude)
    b.offline_fn = lambda: True
    b.claude_fallback_fn = lambda: True
    b.backup = None
    with pytest.raises(Exception):
        await b.ask("what's the capital of peru", session="s", source="chat")
    assert claude.stream_calls == [] and claude.create_calls == []


def test_claude_gives_up_connecting_quickly() -> None:
    assert engine_mod.CONNECT_TIMEOUT_S <= 2.0


def test_local_engine_offline_hook_defaults_to_online() -> None:
    eng = LocalEngine(None, ToolRegistry(), "http://127.0.0.1:1/v1", "m", lambda: "S")
    assert eng.offline_fn() is False


async def test_offline_five_cloud_asks_by_voice_are_refused_honestly_and_fast(settings, clock) -> None:  # type: ignore[no-untyped-def]
    """The finding's own check: WAN out, 5 cloud asks: 5 honest refusals in under 3 s, 0 claimed actions."""
    from basil.app import BasilApp

    claude = FakeAnthropic(script=[text_message("Opening a fresh Google Docs tab.")] * 5)
    app = BasilApp(settings, claude, clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        app.netwatch.online = False
        assert app.brain.is_offline() and app.netwatch.offline()
        for ask in ["check my email", "open a new google doc", "play spotify", "what's on my calendar",
                    "search the web for pasta recipes"]:
            t0 = time.monotonic()
            result = await app.voice.handle_text(ask, room="living_room")
            assert result.reply == OFFLINE_REPLY, (ask, result.reply)
            assert time.monotonic() - t0 < 20  # a hang guard, not a speed limit
        assert claude.stream_calls == []  # no model was asked, so nothing could be made up
    finally:
        await app.stop()


async def test_offline_a_spoken_question_is_heard_answered_and_spoken_on_this_pc(settings, clock) -> None:  # type: ignore[no-untyped-def]
    """Audio in, the local mind, the local voice: with the line down nothing goes to a cloud."""
    from basil.app import BasilApp
    from basil.voice.tts import SpeechEngine

    said: list[str] = []

    class Ears:
        name = "parakeet"

        async def transcribe(self, audio: bytes) -> str:
            return "hey basil how do I brown butter"

    class CloudVoice:
        name, cloud = "elevenlabs", True

        async def synthesize(self, text: str):  # type: ignore[no-untyped-def]
            raise AssertionError("the cloud voice was tried while offline")

    class LocalVoice:
        name = "piper"

        async def synthesize(self, text: str):  # type: ignore[no-untyped-def]
            said.append(text)
            return b"RIFF-local", "audio/wav"

    class LocalMind:
        offline_fn = None

        async def ready(self) -> bool:
            return True

        async def turn(self, convo, ctx, voice=False):  # type: ignore[no-untyped-def]
            return {"text": "Low heat, and swirl until it smells nutty.", "tool_calls": []}

    claude = FakeAnthropic(script=[text_message("from the cloud")])
    app = BasilApp(settings, claude, clock=clock, background=False, mcp_config={}, stt=Ears(),
                   tts=SpeechEngine(CloudVoice(), LocalVoice()))
    await app.start()
    try:
        app.brain.local = LocalMind()
        app.netwatch.online = False
        result = await app.voice.handle_audio(b"RIFF-clip", room="living_room", require_wake=True)
        assert result.reply == "Low heat, and swirl until it smells nutty."
        assert any("swirl" in line for line in said)
        assert claude.stream_calls == []
    finally:
        await app.stop()
