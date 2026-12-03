"""Look at my screen: only on the user's own ask, once, nothing kept, and the answer treated as outside text."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from basil.brain import taint
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.screen import ScreenLook, register_screen_tools

JPEG = b"\xff\xd8\xffscreen"


class Messages:
    def __init__(self):
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(model="m", usage="u", stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text="A build error: missing module.")])


class Ledger:
    def __init__(self):
        self.rows = []

    def record(self, *row):
        self.rows.append(row)


def make(grab=lambda: JPEG, available=True):
    messages = Messages()
    analyzer = SimpleNamespace(model="m", available=available, ledger=Ledger(),
                               client=SimpleNamespace(messages=messages))
    return ScreenLook(analyzer, grab), messages, analyzer


def ctx(text="what's this error on my screen?", **kw):
    return ToolContext(session="s", turn_id=1, user_text=text, **kw)


async def test_one_look_answers_and_records_its_cost():
    screen, messages, analyzer = make()
    assert await screen.look("what is the error", ctx()) == {"looked": True, "answer": "A build error: missing module."}
    image, text = messages.calls[0]["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/jpeg" and "what is the error" in text["text"]
    assert analyzer.ledger.rows == [("m", "u", "screen")]
    again = await screen.look("again", ctx())
    assert again["looked"] is False and len(messages.calls) == 1


@pytest.mark.parametrize("words", ["look at my screen", "what's on the second monitor", "read this on screen",
                                   "can you check my laptop screen"])
async def test_asks_that_name_the_screen(words):
    screen, _, _ = make()
    assert (await screen.look("q", ctx(words)))["looked"] is True


@pytest.mark.parametrize("context", [
    ctx("what's the weather"), ctx("don't look at my screen"), ctx("how much screen time did I have"), ctx(""),
    ctx(source="autonomous"), ctx(source="scheduler"), ctx(source="skill"), ctx(read_outside=("mail",)),
])
async def test_never_on_its_own(context):
    def grab():
        raise AssertionError("captured without being asked")

    screen, messages, _ = make(grab)
    assert (await screen.look("q", context))["looked"] is False and not messages.calls


async def test_a_locked_pc_and_a_missing_key_are_said_plainly():
    def grab():
        raise OSError("screen grab failed")

    screen, messages, _ = make(grab)
    assert "locked" in (await screen.look("q", ctx()))["reason"] and not messages.calls
    screen, _, _ = make(available=False)
    assert "API" in (await screen.look("q", ctx()))["reason"]


def test_the_tool_is_untrusted_and_closed_to_skills():
    registry = ToolRegistry()
    register_screen_tools(registry, make()[0])
    tool = registry.get("look_at_screen")
    assert tool.skill_callable is False
    assert taint.is_untrusted("look_at_screen", tool)


@pytest.mark.parametrize("words", ["I don't understand this error on my screen",
                                   "never mind that, look at my screen", "what does my screen say"])
async def test_natural_asks_look(words):
    screen, _, _ = make()
    assert (await screen.look("q", ctx(words)))["looked"] is True


@pytest.mark.parametrize("words", ["did I get an email about my laptop screen repair",
                                   "check my email about the screen protector", "stop looking at my screen"])
async def test_a_mention_or_a_refusal_never_captures(words):
    screen, messages, _ = make()
    assert (await screen.look("q", ctx(words)))["looked"] is False and not messages.calls
