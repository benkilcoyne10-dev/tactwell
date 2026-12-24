"""The local model path, for models such as Qwen3-4B (tactwell-fast scores 64/66) and Llama 3.2 (4/33 or less).

* a small model copies an example out of a tool's description ("remind me to call the clerk" set "in 15 minutes"), so
  the description says to ask, and a local model's set_reminder is refused when the user's words hold no time.
* "how did I sleep" needs a tool on the compact tier: health_summary is in FAST_TOOLS.
* model-filled arguments are cleaned before registry.execute: unknown keys, null values and "null" strings go,
  and numbers meant as text become text, so the strict validator doesn't refuse an otherwise right call.
* under 16k context a model never gets the full toolbelt (Ollama would cut its prompt): compact for Qwen3, plain
  chat for the rest (a compact Llama 3.2 still scored 3/33 and turned "thanks, that's all" into a house mode).
"""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain import local_engine
from basil.brain.engine import Conversation
from basil.brain.local_engine import FAST_TOOLS, LocalEngine, coerce, said_a_time
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_fast_local import Ollama
from tests.test_local_engine import tool_call, words


def test_how_did_i_sleep_has_its_tool_on_the_compact_tier() -> None:
    assert "health_summary" in FAST_TOOLS


def test_the_reminder_description_asks_instead_of_giving_a_time_to_copy() -> None:
    from basil.tools import reminders

    text = open(reminders.__file__, encoding="utf-8").read()
    assert "'in 20 minutes'" not in text
    assert "If they gave no time, don't call this" in text


@pytest.mark.parametrize("text", [
    "remind me to call the clerk at 3", "remind me tomorrow to call", "in 20 minutes remind me", "at noon",
    "remind me to stretch tonight", "friday", "in an hour", "half an hour from now", "at five", "next week",
    "remind me this evening", "on the 12th",
])
def test_said_a_time(text: str) -> None:
    assert said_a_time(text)


@pytest.mark.parametrize("text", ["remind me to call the clerk", "remind me to take out the trash",
                                  "set a reminder to water the plants", "remind me about the oven"])
def test_said_no_time(text: str) -> None:
    assert not said_a_time(text)


def test_model_filled_arguments_are_cleaned() -> None:
    schema = obj_schema({"room": {"type": "string"}, "on": {"type": "boolean"}, "color": {"type": "string"},
                         "brightness": {"type": "integer"}}, ["room"])
    got = coerce({"room": "kitchen", "on": "true", "color": "null", "brightness": "null", "bogus": "x"}, schema)
    assert got == {"room": "kitchen", "on": True}
    assert coerce({"room": "den", "brightness": None, "on": "None"}, schema) == {"room": "den"}
    assert coerce({"room": 12, "brightness": "40"}, schema) == {"room": "12", "brightness": 40}
    # a required key is left for the validator to name, not silently dropped
    assert coerce({"room": "null"}, schema) == {"room": "null"}
    # a schema that allows any key keeps them
    assert coerce({"x": "y"}, {"type": "object", "properties": {}, "additionalProperties": True}) == {"x": "y"}


def _reminder_registry() -> tuple[ToolRegistry, list[dict[str, Any]]]:
    reg, ran = ToolRegistry(), []

    async def run(a: dict[str, Any], c: Any) -> Any:
        ran.append(a)
        return {"id": 1, "due": "later"}

    for name in FAST_TOOLS:
        reg.register(Tool(name, f"{name} tool", obj_schema(
            {"text": {"type": "string"}, "when": {"type": "string"}}), run))
    return reg, ran


async def test_a_reminder_with_no_time_said_is_asked_not_invented(bus) -> None:  # type: ignore[no-untyped-def]
    ask = "remind me to call the clerk"
    reg, ran = _reminder_registry()
    async with Ollama([tool_call("set_reminder", {"text": "call the clerk", "when": "in 15 minutes"}),
                       words("Done, I'll remind you in 15 minutes.")], "tactwell-fast", "qwen3", 4096) as fake:
        eng = LocalEngine(bus, reg, fake.url, "tactwell-fast", lambda: "You are Basil.")
        convo = Conversation("v", messages=[{"role": "user", "content": [{"type": "text", "text": ask}]}])
        out = await eng.turn(convo, ToolContext(session="v", source="voice", user_text=ask), voice=True)
    assert ran == []
    assert out["text"] == local_engine.ASK_WHEN
    told = fake.requests[1]["messages"][-1]
    assert told["role"] == "tool" and "ask" in told["content"].lower()



async def test_offline_a_reminder_with_no_time_said_is_still_asked(bus) -> None:  # type: ignore[no-untyped-def]
    # offline, actions are said from the tool calls (brain/receipts.py); the refused reminder isn't one to report
    ask = "remind me to water the plants"
    reg, ran = _reminder_registry()
    async with Ollama([tool_call("set_reminder", {"text": "water the plants", "when": "in 20 minutes"}),
                       words("Done, I'll remind you in 20 minutes.")], "tactwell-fast", "qwen3", 4096) as fake:
        eng = LocalEngine(bus, reg, fake.url, "tactwell-fast", lambda: "You are Basil.")
        eng.offline_fn = lambda: True
        convo = Conversation("v", messages=[{"role": "user", "content": [{"type": "text", "text": ask}]}])
        out = await eng.turn(convo, ToolContext(session="v", source="voice", user_text=ask), voice=True)
    assert ran == []
    assert out["text"] == local_engine.ASK_WHEN

async def test_a_reminder_with_a_time_said_is_set(bus) -> None:  # type: ignore[no-untyped-def]
    ask = "remind me to call the clerk at 3 pm"
    reg, ran = _reminder_registry()
    async with Ollama([tool_call("set_reminder", {"text": "call the clerk", "when": "at 3 pm"}),
                       words("Set for 3 PM.")], "tactwell-fast", "qwen3", 4096) as fake:
        eng = LocalEngine(bus, reg, fake.url, "tactwell-fast", lambda: "You are Basil.")
        convo = Conversation("v", messages=[{"role": "user", "content": [{"type": "text", "text": ask}]}])
        out = await eng.turn(convo, ToolContext(session="v", source="voice", user_text=ask), voice=True)
    assert ran == [{"text": "call the clerk", "when": "at 3 pm"}]
    assert out["text"] == "Set for 3 PM."


# 0.2.0 has no "small" tier: a tool-using model made with under 16k gets the compact turn, whatever its family
@pytest.mark.parametrize("family,ctx,want", [("llama", 4096, "compact"), ("llama", 8192, "compact"),
                                             ("qwen3", 4096, "compact"), ("qwen3", 8192, "compact"),
                                             ("mistral", 12000, "compact"), ("llama", 16384, "full")])
async def test_under_16k_never_gets_the_full_toolbelt(bus, family: str, ctx: int, want: str) -> None:  # type: ignore[no-untyped-def]
    async with Ollama([], "m", family, ctx) as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, "m", lambda: "S")
        assert await eng.tier("m") == want
