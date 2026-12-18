"""Faster first sound (BASIL_FAST_FIRST_SOUND): the start of a pruned turn's prompt (the short local system prompt,
then the tools that ride on every turn) is byte for byte the same from one turn to the next, so the model server
reuses it from its cache. The turn's own picks follow; the tools on offer are the same as with the switch off."""
from __future__ import annotations

import json

from basil.brain import prune
from basil.brain.engine import Brain, Conversation
from basil.brain.local_engine import LocalEngine
from basil.events import EventBus
from basil.skills.registry import ToolContext
from tests.first_sound_fakes import MODEL, FakeOllama, registry, user

NAMES = ("set_light", "set_timer", "list_tasks", "add_task", "get_house_state", "set_reminder", "recall", "remember",
         "write_note", "set_house_mode", "focus", "list_reminders", "cancel_reminder", "habit_log", "key_dates",
         "packages", "people_list", "set_thermostat", "set_switch", "kpi_scorecard", "staff_roster", "cancel_action")
SAID = ("Turn on the kitchen light.", "Set a timer for ten minutes.", "What's on my list today?",
        "Remember the spare key is in the blue pot.")


async def _requests() -> list[dict]:
    fake = FakeOllama()
    eng = LocalEngine(EventBus(), registry(NAMES), "http://127.0.0.1:11434/v1", MODEL, lambda: "You are Basil.",
                      session_factory=fake)
    convo = Conversation("voice:office")
    for text in SAID:
        Brain._retire_context(convo.messages)
        convo.messages.append(user(text, "now: Monday"))
        await eng.turn(convo, ToolContext(session="voice:office", source="voice", user_text=text), voice=True)
    return [c["body"] for c in fake.chats]


def _names(body: dict) -> list[str]:
    return [t["function"]["name"] for t in body["tools"]]


async def test_the_prompt_starts_the_same_every_turn(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_FAST_FIRST_SOUND", "1")
    bodies = await _requests()
    fixed = [n for n in prune.CORE if n in NAMES] + [prune.SEARCH]
    starts = {json.dumps([b["messages"][0], b["tools"][:len(fixed)]]) for b in bodies}
    assert len(starts) == 1  # byte for byte the same start on all four turns
    assert _names(bodies[0])[:len(fixed)] == fixed


async def test_the_same_tools_are_on_offer_as_with_the_switch_off(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_FAST_FIRST_SOUND", raising=False)
    off = await _requests()
    assert len({json.dumps(b["tools"][:3]) for b in off}) > 1  # switched off, the list starts with the turn's picks
    monkeypatch.setenv("BASIL_FAST_FIRST_SOUND", "1")
    on = await _requests()
    for a, b in zip(off, on):
        assert sorted(_names(a)) == sorted(_names(b))
        picks = [n for n in _names(a) if n not in prune.CORE and n != prune.SEARCH]
        assert [n for n in _names(b) if n in picks] == picks  # the picks keep their order, best first
