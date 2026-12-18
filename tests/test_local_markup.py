"""The local model's control tags never reach the user's screen or ears, and a tool call written as words never runs."""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain.engine import Brain
from basil.brain.local_engine import LocalEngine, strip_markup
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic
from tests.test_local_engine import FakeModelServer

LEAK = ('<|channel|>analysis<|message|>He wants the door.<|end|><|start|>assistant<|channel|>commentary '
        'to=functions.unlock_door <|constrain|>json<|message|>{"door": "front"}<|call|>'
        '<|start|>assistant<|channel|>final<|message|>The front door is locked.<|return|>')


@pytest.mark.parametrize("raw, said", [
    (LEAK, "The front door is locked."),
    ("Lights are off.<|im_end|>", "Lights are off."),
    ("It's 40 < 50, so yes.", "It's 40 < 50, so yes."),
    ('<|channel|>commentary to=functions.unlock_door<|message|>{"door": "front"}<|call|>', ""),
])
def test_strip_markup(raw: str, said: str) -> None:
    assert strip_markup(raw) == said


@pytest.mark.parametrize("size", [1, 3, 7, 500])
async def test_a_leaked_reply_streams_only_the_words(settings, bus, size: int) -> None:  # type: ignore[no-untyped-def]
    chunks: list[dict[str, Any]] = [{"choices": [{"delta": {"content": LEAK[i:i + size]}}]}
                                    for i in range(0, len(LEAK), size)]
    heard: list[str] = []
    publish = bus.publish

    async def spy(topic: str, data: Any = None, *a: Any, **kw: Any) -> Any:
        if topic == "brain.text":
            heard.append(data["delta"])
        return await publish(topic, data, *a, **kw)

    bus.publish = spy
    async with FakeModelServer([chunks]) as fake:
        b = Brain(settings, ToolRegistry(), bus, client=FakeAnthropic())
        b.local = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S")
        b.mode_fn = lambda: "local"
        reply = await b.ask("is the door locked?", session="zz-test", source="chat")
    assert reply.text == "The front door is locked."
    assert "".join(heard) == "The front door is locked."
    assert reply.tool_calls == []


async def test_a_trailing_less_than_is_not_swallowed(settings, bus) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([[{"choices": [{"delta": {"content": "Type <"}}]}]]) as fake:
        engine = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S")
        content, calls, _ = await engine._stream([], [], "zz-test")
    assert content == "Type <" and calls == []
