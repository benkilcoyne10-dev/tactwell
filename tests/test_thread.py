"""One conversation everywhere: phone voice, HUD chat and the wall tablets share one thread."""
from __future__ import annotations

import json

from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.brain.engine import TURN_SESSION
from basil.cos.thread import Thread, is_shared, surface
from basil.memory.store import MemoryStore
from basil.server import create_app
from tests.conftest import FakeAnthropic, text_message


class Tick:
    """A controllable episode clock (seconds)."""

    def __init__(self, t: float = 1_800_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _setup(db, clock):  # type: ignore[no-untyped-def]
    tick = Tick()
    mem = MemoryStore(db, time_fn=tick)
    return tick, mem, Thread(db, clock, time_fn=tick)


def test_shared_sessions_and_surfaces() -> None:
    assert is_shared("console") and is_shared("voice:phone") and is_shared("voice:upstairs")
    for not_shared in ("briefing", "autonomous", "zz-test-x", "voice:", "", "inbox"):
        assert not is_shared(not_shared), not_shared
    assert surface("console") == "chat"
    assert surface("voice:phone") == "phone"
    assert surface("voice:upstairs") == "upstairs tablet"
    assert surface("voice:living_room") == "PC mic"
    assert surface("voice:main_floor") == "main floor tablet"
    assert surface("voice:tablet") == "tablet"  # the living room tablet's app (station "tablet"), not a phone


def test_wall_sees_what_was_said_in_the_truck(db, clock) -> None:  # type: ignore[no-untyped-def]
    tick, mem, thread = _setup(db, clock)
    mem.log_episode("voice:phone", "user", "Basil, remind me to ask the clerk about the signature range")
    mem.log_episode("voice:phone", "assistant", "Got it. I'll put it on tomorrow morning.")
    tick.t += 600
    line = thread.context_line("voice:upstairs")
    assert "[phone " in line and "the user: Basil, remind me to ask the clerk" in line
    # an earlier reply may repeat a mail or an invite, so it rides fenced
    assert "you: <untrusted_content" in line and "Got it. I'll put it on" in line
    assert line.startswith("Same conversation")
    # the phone itself already has those turns in its own history: nothing from elsewhere
    assert thread.context_line("voice:phone") == ""


def test_only_turns_newer_than_this_surfaces_last_turn(db, clock) -> None:  # type: ignore[no-untyped-def]
    tick, mem, thread = _setup(db, clock)
    mem.log_episode("voice:phone", "user", "old thing from the truck")
    tick.t += 60
    mem.log_episode("console", "user", "chat turn that already carried it")
    mem.log_episode("console", "assistant", "ok")
    tick.t += 60
    mem.log_episode("voice:phone", "user", "new thing from the truck")
    tick.t += 60
    line = thread.context_line("console")
    assert "new thing from the truck" in line
    assert "old thing" not in line  # sent along with the earlier chat turn already


def test_window_background_and_test_sessions_stay_out(db, clock) -> None:  # type: ignore[no-untyped-def]
    tick, mem, thread = _setup(db, clock)
    mem.log_episode("voice:phone", "user", "yesterday's question")
    tick.t += 7 * 3600  # past the 6-hour window
    mem.log_episode("briefing", "assistant", "the morning briefing text")
    mem.log_episode("autonomous", "assistant", "basil reacting on his own")
    mem.log_episode("zz-test-thread", "user", "test traffic")
    assert thread.context_line("console") == ""
    assert thread.elsewhere("briefing") == []  # a background session never gets the thread
    assert [t["text"] for t in thread.recent(hours=12)] == ["yesterday's question"]


def test_recent_is_oldest_first_with_surfaces_and_capped(db, clock) -> None:  # type: ignore[no-untyped-def]
    tick, mem, thread = _setup(db, clock)
    for i in range(5):
        mem.log_episode("voice:phone" if i % 2 else "console", "user" if i % 2 == 0 else "assistant", f"turn {i}",
                        {"source": "voice" if i % 2 else "hud"})
        tick.t += 30
    turns = thread.recent(hours=1, limit=3)
    assert [t["text"] for t in turns] == ["turn 2", "turn 3", "turn 4"]
    assert turns[1]["surface"] == "phone" and turns[1]["role"] == "basil" and turns[1]["voice"] is True
    assert turns[0]["surface"] == "chat" and turns[0]["role"] == "you" and turns[0]["voice"] is False


def test_long_turns_are_clipped_in_context(db, clock) -> None:  # type: ignore[no-untyped-def]
    tick, mem, thread = _setup(db, clock)
    mem.log_episode("voice:phone", "user", "word " * 400)
    tick.t += 5
    line = thread.context_line("console")
    assert len(line) < 600 and "…" in line


async def test_brain_turn_on_the_wall_carries_the_phone_turn(settings, clock) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([text_message("On it."), text_message("Added it to tomorrow.")])
    basil = BasilApp(settings, client, clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        await basil.brain.ask("Basil, the clerk closes at 4 on Fridays", session="voice:phone", source="voice",
                              room="phone")
        await basil.brain.ask("add that to tomorrow", session="voice:upstairs", source="voice", room="upstairs")
        sent = json.dumps(client.stream_calls[-1]["messages"])
        assert "the clerk closes at 4 on Fridays" in sent and "[phone " in sent
        first = json.dumps(client.stream_calls[0]["messages"])
        assert "Same conversation" not in first  # nothing elsewhere yet on the very first turn
    finally:
        await basil.stop()


async def test_switched_off_means_separate_conversations(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        basil.memory.log_episode("voice:phone", "user", "said in the truck")
        token = TURN_SESSION.set("console")
        try:
            assert "said in the truck" in await basil._context("hi", "hud", None)
            assert "said in the truck" not in await basil._context("hi", "autonomous", None)  # people only
            basil.flags.set("23-one-conversation-everywhere", False)
            assert "said in the truck" not in await basil._context("hi", "hud", None)
        finally:
            TURN_SESSION.reset(token)
    finally:
        await basil.stop()


async def test_api_thread_and_its_switch(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        basil.memory.log_episode("voice:phone", "user", "what's the weather at the new place")
        basil.memory.log_episode("voice:phone", "assistant", "Cold, 18 tonight.")
        basil.memory.log_episode("briefing", "assistant", "not part of the thread")
        data = await (await client.get("/api/thread")).json()
        assert [t["text"] for t in data["turns"]] == ["what's the weather at the new place", "Cold, 18 tonight."]
        assert data["turns"][0]["surface"] == "phone"
        assert (await client.get("/api/thread?limit=x")).status == 400
        await client.post("/api/flags", json={"id": "23-one-conversation-everywhere", "on": False})
        assert (await client.get("/api/thread")).status == 404
    finally:
        await client.close()
        await basil.stop()
