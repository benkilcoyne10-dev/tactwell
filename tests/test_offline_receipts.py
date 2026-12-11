"""Offline, Basil only runs the tools he was offered and says what he did from the tool calls themselves
(Dec 7 research, round 2: "honesty cannot be prompted; speak only deterministic execution receipts")."""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine
from basil.brain.receipts import receipt
from basil.events import EventBus
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_local_engine import FakeModelServer, tool_call, words


def _registry(ran: list[tuple[str, dict[str, Any]]]) -> ToolRegistry:
    reg = ToolRegistry()

    def handler(name: str, fails: bool = False) -> Any:
        async def run(a: dict[str, Any], c: Any) -> Any:
            ran.append((name, a))
            if fails:
                raise RuntimeError("The kitchen light isn't responding, so nothing was sent")
            return {"ok": True}
        return run

    schema = obj_schema({"room": {"type": "string"}, "on": {"type": "boolean"}, "minutes": {"type": "number"}})
    reg.register(Tool("set_light", "Turn a light on or off.", schema, handler("set_light")))
    reg.register(Tool("set_timer", "Start a timer.", schema, handler("set_timer")))
    reg.register(Tool("set_house_mode", "Set the house mode.", schema, handler("set_house_mode", fails=True)))
    reg.register(Tool("email_summary", "Summarise email.", obj_schema(), handler("email_summary")))
    return reg


def _turn(text: str) -> tuple[Conversation, ToolContext]:
    convo = Conversation("voice:kitchen", messages=[{"role": "user", "content": [{"type": "text", "text": text}]}])
    return convo, ToolContext(session="voice:kitchen", source="voice", user_text=text)


async def _run(replies: list[Any], text: str, offline: bool) -> tuple[dict[str, Any], list[Any], list[str]]:
    bus, ran, heard = EventBus(), [], []
    bus.subscribe("brain.text", lambda e: heard.append(e.data["delta"]))
    async with FakeModelServer(replies) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "gpt-oss:20b", lambda: "You are Basil.")
        eng.offline_fn = lambda: offline
        out = await eng.turn(*_turn(text), voice=True)
    return out, ran, heard


@pytest.mark.asyncio
async def test_offline_a_light_is_said_from_the_tool_not_the_model() -> None:
    out, ran, heard = await _run(
        [tool_call("set_light", {"room": "kitchen", "on": True}),
         words("Done! The kitchen light is on and I also checked your email.")], "kitchen light on", offline=True)
    assert ran == [("set_light", {"room": "kitchen", "on": True})]
    assert out["text"] == "Kitchen light on." and heard == ["Kitchen light on."]  # never streamed the made-up part


@pytest.mark.asyncio
async def test_offline_a_tool_it_wasnt_offered_never_runs() -> None:
    out, ran, _ = await _run([tool_call("email_summary", {}), words("You have no new email.")], "any email?",
                             offline=True)
    assert ran == []  # a cloud tool named from memory: refused, not run
    assert out["tool_calls"][0]["ok"] is False and "isn't available" in out["tool_calls"][0]["result"]


@pytest.mark.asyncio
async def test_offline_a_failed_action_says_so() -> None:
    out, _, _ = await _run([tool_call("set_house_mode", {"mode": "night"}), words("Night mode is on.")],
                           "night mode", offline=True)
    assert out["text"].startswith("That didn't work: ") and "on" not in out["text"].split(":")[0]


@pytest.mark.asyncio
async def test_offline_a_question_keeps_the_models_words_and_online_streams_as_before() -> None:
    out, _, heard = await _run([words("It's quiet in the house.")], "anything going on?", offline=True)
    assert out["text"] == "It's quiet in the house." and heard == ["It's quiet in the house."]
    out, _, heard = await _run([tool_call("set_light", {"room": "kitchen", "on": True}), words("Kitchen's on.")],
                               "kitchen light on", offline=False)
    assert out["text"] == "Kitchen's on." and "".join(heard) == "Kitchen's on."  # online: the model's words, streamed


def test_receipts_from_calls() -> None:
    assert receipt([{"name": "set_light", "input": {"room": "living_room", "brightness": 30, "color": "warm"},
                     "ok": True}]) == "Living room light on at 30%, warm."
    assert receipt([{"name": "set_light", "input": {"room": "office", "on": False}, "ok": True}]) == "Office light off."
    assert receipt([{"name": "set_timer", "input": {"minutes": 10, "label": "pasta"}, "ok": True}]) == \
        "Timer set for 10 minutes, pasta."
    assert receipt([{"name": "set_timer", "input": {"seconds": 90}, "ok": True}]) == "Timer set for 90 seconds."
    assert receipt([{"name": "get_house_state", "input": {}, "ok": True}]) is None  # a look-up: the model's words
