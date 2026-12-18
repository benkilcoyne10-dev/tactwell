"""Basil's character: written once in persona.py, the wit setting, and the rules that must never drift."""
from __future__ import annotations

import pytest

from basil.brain.persona import (PERSONA, WIT_LEVELS, build_system_prompt, set_wit, wit_level, wit_line)
from basil.memory.insights import InsightEngine, register_insight_tools
from basil.memory.learning import LearningMemory
from basil.memory.store import MemoryStore
from basil.skills.registry import ToolContext, ToolRegistry


def test_character_traits_are_in_the_prompt() -> None:
    prompt = build_system_prompt("the user").lower()
    for trait in ("unflappable", "dry understatement", "anticipate instead of asking", "brief for tasks",
                  "warm because you know them and you're on their side"):
        assert trait in prompt, trait


def test_conversation_not_calendar_recaps() -> None:
    """The user: "it only talks and goes back to my calendar...", and it kept repeating itself."""
    prompt = build_system_prompt("the user")
    assert "Don't turn small talk into a briefing" in prompt
    assert "Never repeat yourself" in prompt


def test_practical_first_and_nothing_embarrassing_out_loud() -> None:
    """The user: "Focus on practical use for BASIL... It's getting embarrising talking to BASIL". In a day of
    transcripts Basil brought up the air mattress about ten times, asked about church the user skipped and a visit that
    was already over, mentioned his license out loud twice, answered his mom talking about her pastor ("I didn't
    know you had a son"), teased him ("about a hundred and ten yeses"), and ended nearly every reply on a question."""
    prompt = build_system_prompt("the user")
    assert "Practical first" in prompt and "no follow-up question" in prompt
    assert "ask him something real back" not in prompt and "a question back to him is welcome" not in prompt
    assert "Don't end on a question unless you need their answer" in prompt
    assert "Don't make a running topic of what's going on in their life" in prompt
    assert "Remembered plans go stale" in prompt
    assert "Speakers are shared" in prompt and "their license or driving" in prompt
    assert "If the words you heard weren't meant for you" in prompt
    assert "Never tease them" in prompt
    assert "only when they ask how you are" in prompt  # the mood isn't announced unasked
    assert "only in typed chat and never out loud" in PERSONA  # running jokes
    assert "Never save a rule from a half-heard or garbled sentence" in prompt



def test_the_rules_that_must_never_drift() -> None:
    prompt = build_system_prompt("the user")
    assert "No guilt trips, ever" in prompt
    assert "never guilt-trip" in prompt
    assert "No financial or investment advice" in prompt
    assert "Smarter, not naggy" in prompt and "Never generic reminders" in prompt
    assert "never invent one for effect" in prompt  # moods come from real data
    assert "be honest and warm" in prompt  # "do you really feel things?"
    assert "Never unlock or open anything on your own" in prompt
    assert "one to three short sentences" in prompt  # brevity by voice


def test_running_jokes_are_sparing_and_opinions_consistent() -> None:
    assert "at most one per conversation" in PERSONA
    assert "never when something's wrong" in PERSONA
    assert "A plan isn't real until it has a first physical step." in PERSONA


def test_prompt_is_static_so_the_cache_holds() -> None:
    assert build_system_prompt("the user") == build_system_prompt("the user")
    assert "Wit: " not in build_system_prompt("the user")  # the setting rides in the per-turn context instead


def test_wit_setting(db) -> None:  # type: ignore[no-untyped-def]
    assert wit_level(db) == "light"
    assert set_wit(db, " FULL ") == "full" and wit_level(db) == "full"
    with pytest.raises(ValueError):
        set_wit(db, "maximum")
    db.set_setting("persona.wit", "weird")
    assert wit_level(db) == "light"
    assert set(WIT_LEVELS) == {"off", "light", "full"}
    assert "no jokes" in wit_line("off") and "never when something is wrong" in wit_line("full")


async def test_wit_tool_only_for_owner(db) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_insight_tools(registry, InsightEngine(LearningMemory(MemoryStore(db))))
    tool = registry.get("set_wit").handler
    assert "error" in await tool({"level": "full"}, ToolContext(source="autonomous"))
    assert (await tool({"level": "off"}, ToolContext(source="voice")))["wit"] == "off"
    assert wit_level(db) == "off"


async def test_wit_reaches_the_live_context_and_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await (await client.get("/api/persona")).json())["wit"] == "light"
        assert "Wit: none this turn" in await basil._context("hi", "chat", None)  # light, and no fact today (wit.py)
        assert (await client.post("/api/persona", json={"wit": "off"})).status == 200
        assert "Wit: off" in await basil._context("hi", "chat", None)
        assert (await client.post("/api/persona", json={"wit": "loud"})).status == 400
    finally:
        await client.close()
        await basil.stop()
