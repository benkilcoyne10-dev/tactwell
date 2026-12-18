"""A model server that can't build a grammar for the whole toolbelt gets one retry with the small set."""
from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web

from basil.brain.local_engine import LocalEngine, left_out_note
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_local_engine import FakeModelServer, words


@pytest.fixture(autouse=True)
def _fixed_toolbelt(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The long fixed toolbelt is what a local turn sends with tool pruning off (brain/prune.py)."""
    monkeypatch.setenv("BASIL_TOOL_PRUNING", "0")


class GrammarServer(FakeModelServer):
    async def chat(self, request: web.Request) -> web.StreamResponse:
        if self.replies and isinstance(self.replies[0], str):
            self.requests.append(await request.json())
            return web.Response(status=400, text=self.replies.pop(0))
        return await super().chat(request)


class Convo:
    session = "zz-test"

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = [{"role": "user", "content": "Any timers?"}]


def registry(*names: str) -> ToolRegistry:
    reg = ToolRegistry()

    async def run(a: dict[str, Any], c: ToolContext) -> Any:
        return {}

    for name in names:
        reg.register(Tool(name, name, obj_schema(), run))
    return reg


GRAMMAR = '{"error": {"message": "failed to parse grammar"}}'


def sent(request: dict[str, Any]) -> list[str]:
    return [t["function"]["name"] for t in request["tools"]]


async def test_it_retries_once_with_the_small_set_and_says_what_was_left_out(bus) -> None:  # type: ignore[no-untyped-def]
    async with GrammarServer([GRAMMAR, words("No timers.")]) as fake:
        eng = LocalEngine(bus, registry("calendar_events", "set_timer"), fake.url, "gpt-oss:20b", lambda: "S")
        out = await eng.turn(Convo(), ToolContext(source="chat"))
    assert sent(fake.requests[0]) == ["calendar_events", "set_timer"]
    assert sent(fake.requests[1]) == ["set_timer"]
    assert out["text"].startswith("No timers.") and "without calendar events." in out["text"]


@pytest.mark.parametrize("replies, tools, tries", [
    (["context too long"], ("calendar_events", "set_timer"), 1),  # a different 400 is not retried
    ([GRAMMAR], ("set_timer",), 1),                               # nothing smaller to try
    ([GRAMMAR, GRAMMAR], ("calendar_events", "set_timer"), 2),    # once only
])
async def test_other_failures_still_raise(bus, replies, tools, tries) -> None:  # type: ignore[no-untyped-def]
    async with GrammarServer(list(replies)) as fake:
        eng = LocalEngine(bus, registry(*tools), fake.url, "gpt-oss:20b", lambda: "S")
        with pytest.raises(RuntimeError, match="answered 400"):
            await eng.turn(Convo(), ToolContext(source="chat"))
    assert len(fake.requests) == tries


def test_the_note_stays_short() -> None:
    assert left_out_note([f"tool_{i}" for i in range(24)]).endswith("tool 3 and 20 more.)")
