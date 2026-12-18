"""A tool the local model named but wasn't given is refused, and the reply says so, online as well as offline
(BASIL issue 2, Dec 13 review: online, "You have no new email" was returned and streamed after the mail tool never
ran; offline, a turn with a task, a reminder with no time and a refused mail tool said "no new email")."""
from __future__ import annotations

import json
from typing import Any

import pytest

from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine
from basil.events import EventBus
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_local_engine import FakeModelServer, words


def calls(*named: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """One streamed reply that makes several tool calls."""
    return [{"choices": [{"delta": {"tool_calls": [
        {"index": i, "id": f"call_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
        for i, (n, a) in enumerate(named)]}}]}]


def _registry(ran: list[str]) -> ToolRegistry:
    reg = ToolRegistry()

    def handler(name: str) -> Any:
        async def run(a: dict[str, Any], c: Any) -> Any:
            ran.append(name)
            return {"ok": True}
        return run

    reg.register(Tool("add_task", "Add a task.", obj_schema({"title": {"type": "string"}}), handler("add_task")))
    reg.register(Tool("set_reminder", "Set a reminder.",
                      obj_schema({"text": {"type": "string"}, "when": {"type": "string"}}), handler("set_reminder")))
    return reg  # no mail tool on this PC: the model names one anyway


async def _run(replies: list[Any], text: str, offline: bool) -> tuple[dict[str, Any], list[str], str]:
    bus, ran, heard = EventBus(), [], []
    bus.subscribe("brain.text", lambda e: heard.append(e.data["delta"]))
    convo = Conversation("voice:kitchen", messages=[{"role": "user", "content": [{"type": "text", "text": text}]}])
    async with FakeModelServer(replies) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "gpt-oss:20b", lambda: "You are the assistant.")
        eng.offline_fn = lambda: offline
        out = await eng.turn(convo, ToolContext(session="voice:kitchen", source="voice", user_text=text), voice=True)
    return out, ran, "".join(heard)


def _no_mail_claim(said: str) -> None:
    assert "no new email" not in said.lower() and "inbox is empty" not in said.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("offline", [False, True])
async def test_a_refused_mail_tool_is_said_as_refused(offline: bool) -> None:
    out, ran, heard = await _run([calls(("email_summary", {})), words("You have no new email.")], "any email?",
                                 offline)
    assert ran == [] and out["tool_calls"][0]["ok"] is False
    _no_mail_claim(out["text"])
    _no_mail_claim(heard)
    assert "can't" in out["text"].lower() or "isn't something" in out["text"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("offline", [False, True])
async def test_a_task_a_timeless_reminder_and_a_refused_tool_each_said(offline: bool) -> None:
    text = "add milk to my tasks, remind me to call my sister, and check my email"
    out, ran, heard = await _run(
        [calls(("add_task", {"title": "milk"}), ("set_reminder", {"text": "call my sister", "when": "in 20 minutes"}),
               ("email_summary", {})),
         words("Task added, reminder set, no new email.")], text, offline)
    assert ran == ["add_task"]  # the reminder had no time the user said; the mail tool wasn't given
    said = out["text"]
    _no_mail_claim(said)
    _no_mail_claim(heard)
    assert "reminder set" not in said.lower()
    assert "task" in said.lower() and "when should i remind you" in said.lower()
