"""Wit chosen in code (brain/wit.py): when a remark may come, about which real fact, and never twice.

The sentences here are not the eval's (evals/wit/moments.jsonl): the gate is checked on words it wasn't written for."""
from __future__ import annotations

from datetime import datetime

import pytest

from basil.brain.wit import Fact, WitLog, choose, day_facts

TIMERS = [Fact("timer", "the 5th timer set today")]


@pytest.mark.parametrize("said,answer", [
    ("Set another timer for the eggs.", "Timer set: 6 minutes."),
    ("Morning!", ""),
    ("How's it going?", ""),
    ("What timers do I have?", "One timer: tea, 2 minutes left."),
])
def test_a_relaxed_moment_gets_one_fact(said: str, answer: str) -> None:
    cue = choose(said, answer, TIMERS, "light")
    assert cue.allowed and cue.fact is TIMERS[0]
    assert "the 5th timer set today" in cue.line() and "after the answer" in cue.line()


@pytest.mark.parametrize("said,answer", [
    ("Did the order ship?", "The order was cancelled by the seller."),             # bad news
    ("Set a timer.", "I couldn't set that: the reminders store is locked."),        # a failure
    ("Is the patio door shut?", "Yes."),                                            # home safety, even when fine
    ("Set a timer, I'm in a rush.", "Timer set: 5 minutes."),                        # hurry
    ("This week has been a nightmare, honestly I'm exhausted.", ""),                 # upset
    ("Timer for my blood pressure pill.", "Timer set: 30 minutes."),                 # health
    ("How much was the electrician?", "The invoice says $240."),                    # money
    ("What's the weather?", "A flood warning until 9 PM."),                         # a warning
    ("Timer please.", "Timer set. The fridge door alert is still open, though."),   # an alert in the answer
])
def test_never_a_joke_at_the_wrong_moment(said: str, answer: str) -> None:
    cue = choose(said, answer, TIMERS, "full")
    assert not cue.allowed
    assert "no jokes" in cue.line()


def test_off_wrong_and_too_soon_mean_none() -> None:
    assert not choose("Morning!", "", TIMERS, "off").allowed
    assert not choose("Morning!", "", TIMERS, "light", wrong=True).allowed
    assert not choose("Morning!", "", TIMERS, "light", turns_since=9).allowed       # light: one in ten turns
    assert not choose("Morning!", "", TIMERS, "light", since_s=3600).allowed       # ...and 4 hours apart
    assert choose("Morning!", "", TIMERS, "full", turns_since=4, since_s=1200).allowed


def test_facts_never_about_body_money_or_mistakes() -> None:
    bad = [Fact("sleep", "the shortest night this month"), Fact("money", "eleven takeout orders"),
           Fact("tasks", "you forgot the bins again"), Fact("house", "the scale was used at 6 AM, 81 kg")]
    assert not choose("Morning!", "", bad, "full").allowed


def test_a_fact_unconnected_to_the_ask_waits_for_small_talk() -> None:
    lights = [Fact("house", "the porch light has been on since Sunday")]
    assert not choose("Add eggs to the shopping list.", "Added eggs.", lights, "full").allowed
    assert choose("Turn off the porch light.", "Porch light off.", lights, "full").allowed
    assert choose("Evening.", "", lights, "full").allowed


def test_callbacks_are_rare_private_and_full_only() -> None:
    old = [Fact("tasks", "\"fix the gate\" got done after 30 days on the list", day="2026-12-10")]
    assert not choose("Morning!", "", old, "light").allowed
    assert not choose("Morning!", "", old, "full", shared=True).allowed
    assert not choose("Morning!", "", old, "full", last_callback_s=3600).allowed
    cue = choose("Morning!", "", old, "full")
    assert cue.allowed and "callback" in cue.line() and "2026-12-10" in cue.line()


def test_a_fact_is_used_once_and_the_pace_is_kept(db) -> None:  # type: ignore[no-untyped-def]
    now = [1_000_000.0]
    log_ = WitLog(db, now=lambda: now[0])
    first = choose("Morning!", "", TIMERS, "full", used=log_.used(), **log_.state())
    assert first.allowed
    log_.turn(first)
    assert log_.state()["turns_since"] == 0
    for _ in range(4):
        now[0] += 3600
        again = choose("Morning!", "", TIMERS, "full", used=log_.used(), **log_.state())
        assert not again.allowed  # the same fact: never twice
        log_.turn(again)
    assert log_.state()["turns_since"] == 4
    fresh = choose("Morning!", "", [Fact("timer", "the 6th timer set today")], "full", used=log_.used(),
                   **log_.state())
    assert fresh.allowed


def test_day_facts_from_the_records(db) -> None:  # type: ignore[no-untyped-def]
    now = datetime(2026, 12, 16, 17, 0)
    t = now.timestamp()
    for i in range(4):
        db.execute("INSERT INTO reminders(kind, text, due_at, created_at) VALUES('timer', 'tea', ?, ?)", (t, t - i))
    for i in range(6):
        db.execute("INSERT INTO actions(ts, device, action, source) VALUES(?, 'light.kitchen', 'on', 'user')", (t - i,))
    db.execute("INSERT INTO tasks(title, state, created_at, updated_at, done_at) VALUES('fix the gate', 'done', ?, ?, ?)",
               (t - 30 * 86400, t, t - 60))
    db.execute("INSERT INTO tasks(title, state, created_at, updated_at, done_at) VALUES('book the vet', 'done', ?, ?, ?)",
               (t - 20 * 86400, t, t - 60))
    texts = [f.text for f in day_facts(db, now)]
    assert "the 4th timer set today" in texts
    assert "the light kitchen has been switched 6 times today" in texts
    assert any("fix the gate" in x and "30 days" in x for x in texts)
    assert not any("vet" in x for x in texts)  # health-ish words never become a fact
    assert not any("gate" in x for x in (f.text for f in day_facts(db, now, personal=False)))


async def test_the_answer_is_written_with_wit_off_and_the_aside_comes_after(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    class Local:
        def __init__(self) -> None:
            self.asked: list[str] = []
            self.line = "At this rate the kitchen runs on timers."

        async def complete(self, system: str, user: str, max_tokens: int = 400, **_: object) -> str:
            self.asked.append(user)
            return self.line

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        local = Local()
        basil.brain.local = local
        t = clock.now().timestamp()
        for i in range(3):
            basil.db.execute("INSERT INTO reminders(kind, text, due_at, created_at) VALUES('timer', 'tea', ?, ?)",
                             (t, t - i))
        context = await basil._context("Morning!", "chat", None)
        assert "Wit: none" in context and "3rd timer" not in context  # the answer never sees the fact
        assert "they sound" in await basil._context("Ugh, I'm so stressed.", "chat", None)
        reply = SimpleNamespace(text="Morning. Two meetings today.", tool_calls=[])
        assert await basil._wit_after("Morning!", "chat", None, reply) == local.line
        assert local.asked == ["Fact: the 3rd timer set today\nAside:"]  # only the fact
        assert await basil._wit_after("Morning!", "chat", None, reply) == ""  # the next turn: too soon
        assert len(local.asked) == 1
        assert await basil._wit_after("a door opened", "autonomous", None, reply) == ""
    finally:
        await basil.stop()


async def test_no_aside_after_a_failed_tool_or_a_weak_line(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    class Local:
        line = "NONE"

        async def complete(self, *_: object, **__: object) -> str:
            return self.line

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        basil.brain.local = Local()
        t = clock.now().timestamp()
        for i in range(3):
            basil.db.execute("INSERT INTO reminders(kind, text, due_at, created_at) VALUES('timer', 'tea', ?, ?)",
                             (t, t - i))
        ok = SimpleNamespace(text="Morning.", tool_calls=[])
        failed = SimpleNamespace(text="I couldn't reach the lights.", tool_calls=[{"name": "lights", "ok": False}])
        assert await basil._wit_after("Morning!", "chat", None, failed) == ""
        assert await basil._wit_after("Morning!", "chat", None, ok) == ""  # NONE: dropped, the plain answer stands
        basil.brain.local.line = "The 3rd timer set today."  # the fact read out bare
        assert await basil._wit_after("Morning!", "chat", None, ok) == ""
    finally:
        await basil.stop()


def test_no_remark_late_at_night() -> None:
    fact = [Fact("timer", "the 3rd timer set today")]
    assert not choose("Morning!", "", fact, "full", hour=23).allowed
    assert not choose("Morning!", "", fact, "full", hour=2).allowed
    assert choose("Morning!", "", fact, "full", hour=9).allowed
