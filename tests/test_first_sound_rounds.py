"""Faster first sound (BASIL_FAST_FIRST_SOUND): once a turn's first step has cut a long conversation to fit the
compact model's 4,096 tokens, its next step (after a tool ran) keeps the same cut, so the model server reads only the
tool's call and result, not the whole conversation again."""
from __future__ import annotations

from typing import Any

from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine
from basil.events import EventBus
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.first_sound_fakes import MODEL, FakeOllama, said, user


def _reply(body: dict[str, Any]) -> dict[str, Any]:
    if body["messages"][-1]["role"] == "tool":
        return {"role": "assistant", "content": "Three things are on your list."}
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "list_tasks", "arguments": {}}}]}


def _registry() -> ToolRegistry:
    reg = ToolRegistry()

    async def tasks(a: dict[str, Any], c: ToolContext) -> Any:
        return {"tasks": [f"placeholder task {i}: " + "details " * 12 for i in range(6)]}

    reg.register(Tool("list_tasks", "List the user's open tasks.", obj_schema({}), tasks))
    return reg


async def _two_steps() -> list[list[dict]]:
    fake = FakeOllama(_reply)
    eng = LocalEngine(EventBus(), _registry(), "http://127.0.0.1:11434/v1", MODEL, lambda: "You are Basil.",
                      session_factory=fake)
    history: list[dict[str, Any]] = []
    for i in range(30):  # a long morning of talk: cut to fit 4k
        history += [user(f"question {i} " + "words " * 60),
                    {"role": "assistant", "content": [{"type": "text", "text": f"answer {i} " + "words " * 60}]}]
    convo = Conversation("voice:office", messages=[*history, user("What's on my list?")])
    await eng.turn(convo, ToolContext(session="voice:office", source="voice", user_text="What's on my list?"),
                   voice=True)
    steps = [c["body"]["messages"] for c in fake.chats]
    assert len(steps) == 2 and said(steps[1]) == "What's on my list?"
    return steps


async def test_the_second_step_keeps_the_first_steps_cut(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_FAST_FIRST_SOUND", raising=False)
    first, second = await _two_steps()
    assert first[1] != second[1]  # switched off: the tool result pushed the start along, all of it read again
    monkeypatch.setenv("BASIL_FAST_FIRST_SOUND", "1")
    first, second = await _two_steps()
    assert second[:len(first)] == first  # the first step's whole request, then only the call and its result
    assert [m["role"] for m in second[len(first):]] == ["assistant", "tool"]
