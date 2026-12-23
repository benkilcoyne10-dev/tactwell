"""Faster first sound (BASIL_FAST_FIRST_SOUND): while the person is still talking, the model server reads the start of
the next voice turn's prompt (the short system prompt and the tools that ride on every turn), writing one token, so a
cache another job emptied is full again before the words arrive. Switched off, nothing is sent."""
from __future__ import annotations

from typing import Any

from basil.brain import prune
from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine
from basil.events import EventBus
from basil.skills.registry import ToolContext
from tests.first_sound_fakes import MODEL, FakeOllama, registry, user

NAMES = ("set_light", "set_timer", "list_tasks", "recall", "remember", "cancel_action")


def _engine(fake: FakeOllama) -> LocalEngine:
    return LocalEngine(EventBus(), registry(NAMES), "http://127.0.0.1:11434/v1", MODEL, lambda: "You are Basil.",
                       session_factory=fake)


async def test_the_prompts_start_is_read_while_the_person_talks(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_FAST_FIRST_SOUND", "1")
    fake = FakeOllama()
    eng = _engine(fake)
    assert await eng.prefill() is True
    assert await eng.prefill() is False  # the wake word and the finished clip: read once
    convo = Conversation("voice:office", messages=[user("Turn on the kitchen light.", "now: Monday")])
    await eng.turn(convo, ToolContext(session="voice:office", source="voice", called=True, user_text="Turn on the kitchen light."),
                   voice=True)
    ahead, turn = fake.chats[0]["body"], fake.chats[1]["body"]
    assert ahead["options"]["num_predict"] == 1 and ahead["stream"] is False
    assert ahead["options"]["num_ctx"] == turn["options"]["num_ctx"]  # the same context: no reload
    assert ahead["keep_alive"] == -1  # the compact model's own stay, never shortened
    assert ahead["messages"] == turn["messages"][:1]  # the very system prompt the turn sends
    names = [t["function"]["name"] for t in ahead["tools"]]
    assert names == [*(n for n in prune.CORE if n in NAMES), prune.SEARCH, *(n for n in prune.EVERYDAY if n in NAMES)]
    assert set(names) <= {t["function"]["name"] for t in turn["tools"]}  # they ride on the turn too


async def test_switched_off_nothing_is_read_ahead(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_FAST_FIRST_SOUND", raising=False)
    fake = FakeOllama()
    assert await _engine(fake).prefill() is False
    assert fake.chats == []


async def test_the_wake_word_reads_ahead_even_with_no_hardware_plan(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import dataclasses

    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    monkeypatch.setenv("BASIL_FAST_FIRST_SOUND", "1")
    monkeypatch.setattr("basil.claude_runner.game_running", lambda: False)
    asked: list[Any] = []

    async def prefill() -> bool:
        asked.append(1)
        return True

    s = dataclasses.replace(settings, local_llm_url="http://127.0.0.1:9/v1", local_llm_model="basil")
    app = BasilApp(s, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        app.local_mind.prefill = prefill
        app.brain.mode_fn = lambda: "local"
        assert app.local_mind.hw is None
        app._warm_local_mind()
        await app.bus.drain()
        assert asked == [1]
        app.brain.mode_fn = lambda: "claude"  # Claude answers voice: nothing to read ahead
        app._warm_local_mind()
        await app.bus.drain()
        assert asked == [1]
    finally:
        app.db.close()
