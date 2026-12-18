"""A reminder time the user never said is refused on the local path (Dec 8 model test: "remind me to call the clerk")."""
from __future__ import annotations

import pytest

from basil.brain import said_when
from basil.brain.local_engine import LocalEngine
from basil.brain.receipts import receipt
from basil.security import ConfirmationManager
from basil.skills.registry import Tool, ToolRegistry, obj_schema
from tests.test_local_default_path import HERE, Ollama, _convo, _ctx, _registry
from tests.test_local_engine import tool_call, words

QWEN = "qwen3:4b-instruct-2507-q4_K_M"


@pytest.mark.parametrize("said, when", [
    ("remind me at 330 pm to call mom", "at 3:30 pm"), ("remind me at 330 pm to call mom", "2026-12-08T15:30:00"),
    ("remind me at 1145 to leave for the gym", "11:45"), ("remind me at five to call mom", "5 pm"),
    ("remind me at half past five to call mom", "5:30 pm"), ("remind me at quarter to five to go", "4:45 pm"),
    ("remind me in 90 minutes to stretch", "in 1 hour 30 minutes"), ("remind me in an hour to stretch", "in 1 hour"),
    ("remind me in twenty minutes to flip the laundry", "2026-12-08T10:20:00-06:00"),
    ("remind me tomorrow at 9 to email the clerk", "tomorrow at 9"), ("remind me tonight to lock up", "8 pm"),
    ("remind me at noon to eat", "12:00"), ("remind me tomorrow to call mom", "tomorrow"),
    ("remind me tomorrow to call mom", "tomorrow at 9 am"), ("remind me tomorrow to call mom", "2026-12-09T09:00"),
    ("remind me in two days to call mom", "in 2 days"), ("remind me in a week to call mom", "in 1 week"),
    ("remind me on december 15 to pay rent", "december 15"), ("remind me on the 14th to pay rent", "december 14"),
    ("remind me at 17:00 to call mom", "5 pm"), ("remind me every morning to stretch", "8 am"),
    ("wake me up at 6", "tomorrow at 6 am"), ("remind me an hour before my dentist", "2 pm"),
])
def test_a_time_the_user_said_goes_through(said: str, when: str) -> None:
    assert said_when.refuse(when, said) == ""


@pytest.mark.parametrize("said, when", [
    ("remind me to call the clerk", "tomorrow at 9"), ("remind me to call the clerk", "in 1 hour"),
    ("remind me to call the clerk", "2026-12-08T17:00:00"), ("remind me to buy 2 eggs", "at 5 pm"),
    ("good morning, remind me to call mom", "9 am"), ("remind me at 5 to call mom", "6 pm"),
    ("remind me to call mom later", "in 2 hours"), ("remind me to call mom", "today"),
])
def test_a_made_up_time_is_refused(said: str, when: str) -> None:
    assert said_when.refuse(when, said) == said_when.ASK_TEXT


@pytest.mark.parametrize("said, when", [
    ("remind me tomorrow to call mom", "tomorrow at 3 pm"), ("remind me friday to call mom", "friday evening"),
    ("remind me on the 14th to pay rent", "december 14 at 2 pm"), ("remind me tomorrow to go", "2026-12-09T15:00"),
])
def test_a_made_up_hour_on_a_day_they_said_is_refused(said: str, when: str) -> None:
    assert said_when.refuse(when, said) == said_when.DAY_TEXT


def test_a_time_from_just_before_counts() -> None:
    assert said_when.refuse("5 pm", "yes", "Do you want it at 5?") == ""
    assert said_when.refuse("tomorrow", "and to pack an umbrella", "will it rain tomorrow") == ""
    assert said_when.refuse("5 pm", "remind me to call mom", "set a timer for 10 minutes") == said_when.ASK_TEXT


def test_earlier_leaves_out_context_tool_results_and_this_turns_own_words() -> None:
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "remind me to call mom"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "At 5?"}]},
        {"role": "user", "content": [{"type": "text", "text": "<context>\nIt is 7:15 PM\n</context>"},
                                     {"type": "text", "text": "yes"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Setting it for 8."}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "6 pm"}]}]
    assert said_when.earlier(messages) == "remind me to call mom At 5?"
    assert said_when.earlier(messages[:1]) == ""


def _reminders(ran: list) -> ToolRegistry:  # type: ignore[type-arg]
    reg = ToolRegistry()

    async def remind(a, c):  # type: ignore[no-untyped-def]
        ran.append(a["when"])
        return {"ok": True}

    reg.register(Tool("set_reminder", "Set a reminder.", obj_schema(
        {"text": {"type": "string"}, "when": {"type": "string"}}, ["text", "when"]), remind))
    return reg


async def test_the_turn_asks_instead_of_setting_it(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[str] = []
    replies = [tool_call("set_reminder", {"text": "call the clerk", "when": "tomorrow at 9"}), words("What time?"),
               tool_call("set_reminder", {"text": "call the clerk", "when": "5 pm"}), words("Done.")]
    async with Ollama(replies, QWEN, HERE) as fake:
        eng = LocalEngine(bus, _reminders(ran), fake.url, QWEN, lambda: "S")
        convo = _convo("remind me to call the clerk")
        out = await eng.turn(convo, _ctx("remind me to call the clerk"), voice=True)
        assert ran == [] and out["text"] == "What time?" and not out["tool_calls"][0]["ok"]
        convo.messages.append({"role": "user", "content": [{"type": "text", "text": "at 5"}]})
        await eng.turn(convo, _ctx("at 5"), voice=True)
    assert ran == ["5 pm"]


async def test_offline_the_question_is_asked_out_loud(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[str] = []
    async with Ollama([tool_call("set_reminder", {"text": "call mom", "when": "5 pm"}), words("Reminder set!")],
                      QWEN, HERE) as fake:
        eng = LocalEngine(bus, _reminders(ran), fake.url, QWEN, lambda: "S")
        eng.offline_fn = lambda: True
        out = await eng.turn(_convo("remind me to call mom"), _ctx("remind me to call mom"), voice=True)
    assert ran == [] and out["text"] == "When should I remind you?"


def test_a_second_try_with_the_right_time_drops_the_question() -> None:
    calls = [{"name": "set_reminder", "input": {"text": "a", "when": "5 pm"}, "ok": False, "result": said_when.DAY_TEXT},
             {"name": "set_reminder", "input": {"text": "a", "when": "tomorrow"}, "ok": True, "result": "{}"}]
    assert receipt(calls) == "Reminder set: a, tomorrow."


async def test_offline_a_held_change_is_never_called_done(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[str] = []
    async with Ollama([tool_call("set_light", {"room": "office", "on": True}), words("Light on!")], QWEN, HERE) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, QWEN, lambda: "S")
        eng.offline_fn, eng.confirmations = (lambda: True), ConfirmationManager()
        out = await eng.turn(_convo("office light on"), _ctx("office light on", read_outside=("email_summary",)),
                             voice=True)
    assert ran == [] and out["text"] == "That needs your yes first."
