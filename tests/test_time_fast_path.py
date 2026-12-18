"""Times as speech-to-text writes them, and the fast path before any model (Dec 7, fix list item 4).

Dec 7: "330 pm" came back from Basil as "What's 3:30 for?". Speech to text writes times as "330 pm", "3.30",
"3 30 p.m."; nothing read those as 3:30 PM. Now every time is tidied to "3:30 PM" before anything reads it. If Basil
just asked something, a bare time is the answer and goes to the model as "3:30 PM". A bare time said out of the blue
is an alarm, set at once with no model call, and "undo" takes it back.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

import pytest

from basil.timewords import normalize_times
from basil.tools.reminders import parse_when
from tests.conftest import FakeAnthropic, text_message


@pytest.mark.parametrize("said,tidy", [
    ("330 pm", "3:30 PM"),
    ("330pm", "3:30 PM"),
    ("3.30 pm", "3:30 PM"),
    ("3.30pm", "3:30 PM"),
    ("3 30 p.m.", "3:30 PM"),
    ("3:30 p.m.", "3:30 PM"),
    ("1145 a.m.", "11:45 AM"),
    ("7pm", "7 PM"),
    ("7 p.m.", "7 PM"),
    ("remind me at 330 pm to call mom", "remind me at 3:30 PM to call mom"),
    ("at 3.30", "at 3:30"),
    ("wake me at 6.45 tomorrow", "wake me at 6:45 tomorrow"),
])
def test_spoken_times_are_tidied(said: str, tidy: str) -> None:
    assert normalize_times(said) == tidy


@pytest.mark.parametrize("said", [
    "it cost 3.30", "I ran 330 miles this year", "room 1145", "turn the lights to 50 percent",
    "set a timer for 10 minutes", "version 1.2", "the score was 3 30",
])
def test_numbers_that_arent_times_are_left_alone(said: str) -> None:
    assert normalize_times(said) == said


def test_a_reminder_time_reads_330_pm() -> None:
    now = datetime(2026, 12, 7, 13, 0)
    assert parse_when("330 pm", now) == datetime(2026, 12, 7, 15, 30)
    assert parse_when("at 3.30 p.m.", now) == datetime(2026, 12, 7, 15, 30)


class Brain:
    available = True

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        self.asked.append(text)
        from types import SimpleNamespace

        return SimpleNamespace(text="Got it, 3:30 PM.", tool_calls=[{"name": "set_reminder", "ok": True}])


async def _app(settings, clock):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    claude = FakeAnthropic(script=[text_message("Okay.")] * 40)
    app = BasilApp(settings, claude, clock=clock, background=False, mcp_config={})
    await app.start()
    return app, claude


async def test_after_basils_question_a_bare_time_is_the_answer(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app, _ = await _app(settings, clock)
    try:
        brain = Brain()
        app.voice.brain = brain
        app.voice._last_reply["living_room"] = "Sure. What time should I set it for?"
        app.voice._awake_until["living_room"] = app.voice._time() + 8
        await app.voice.handle_text("330 pm", room="living_room")
        assert brain.asked == ["3:30 PM"]  # the answer, tidied; never an alarm, never "What's 3:30 for?"
        assert app.reminders.list() == []
    finally:
        await app.stop()


async def test_a_bare_time_out_of_the_blue_is_an_alarm_with_undo(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app, claude = await _app(settings, clock)
    try:
        t0 = time.monotonic()
        result = await app.voice.handle_text("hey basil 330 pm", room="living_room")
        assert time.monotonic() - t0 < 0.5
        assert result.reply.startswith("Alarm set for 3:30 PM") and "undo" in result.reply.lower()
        assert claude.stream_calls == []
        undone = await app.voice.handle_text("hey basil undo that", room="living_room")
        assert "alarm" in undone.reply.lower() or "reminder" in undone.reply.lower()
    finally:
        await app.stop()


async def test_a_bare_time_typed_in_chat_isnt_an_alarm(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app, _ = await _app(settings, clock)
    try:
        assert await app.instant.answer("3:30 PM", person=True) is None  # chat can't tell if it answered a question
    finally:
        await app.stop()


COMMANDS = [
    "set a timer for 10 minutes", "set a timer for 5 minutes", "how much time is left", "cancel the timer",
    "remind me at 330 pm to call mom", "remind me in 20 minutes to check the oven", "remind me to stretch at 7pm",
    "what time is it", "what's the date", "add milk to my list", "add call the plumber to my tasks",
    "remind me tomorrow at 9 to pay rent", "set a 3 minute timer", "timer for 90 seconds",
    "remind me at 6.45 p.m. to leave", "what day is it",
]


async def test_everyday_commands_never_reach_a_model(settings, clock) -> None:  # type: ignore[no-untyped-def]
    """The finding's check (the subset that needs no house): every one answered in code, under 0.5 s each."""
    app, claude = await _app(settings, clock)
    try:
        for said in COMMANDS:
            t0 = time.monotonic()
            result = await app.voice.handle_text(f"hey basil {said}", room="living_room")
            assert result.reply and time.monotonic() - t0 < 0.5, said
        assert claude.stream_calls == []
    finally:
        await app.stop()


# Dec 8 (JARVIS research round 1, "execute immediately with a 1-tap undo"): right after a bare-time alarm, the
# natural take-backs ("never mind", "no, cancel that", "that's wrong") cancel that alarm. Before, "never mind" was a
# stop word: it cancelled pending confirmations and left the alarm set.
@pytest.mark.parametrize("take_back", ["never mind", "no cancel that", "cancel", "that's wrong", "no", "undo"])
async def test_right_after_a_bare_time_alarm_a_take_back_cancels_it(settings, clock, take_back) -> None:  # type: ignore[no-untyped-def]
    app, claude = await _app(settings, clock)
    try:
        await app.voice.handle_text("hey basil 330 pm", room="living_room")
        assert len(app.reminders.list()) == 1
        back = await app.voice.handle_text(take_back, room="living_room")  # in the follow-up window, no wake word
        assert back.reply == "Okay, no alarm at 3:30 PM."
        assert app.reminders.list() == [] and claude.stream_calls == []
        assert app.undo.peek().get("kind") != "reminder_cancel"  # its undo row is used up: "undo" won't redo it
    finally:
        await app.stop()


async def test_the_take_back_targets_the_alarm_and_runs_out(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app, _ = await _app(settings, clock)
    try:
        await app.voice.handle_text("hey basil 330 pm", room="living_room")
        app.voice._alarm_set["living_room"] = app.voice._time() - 1  # the window has passed
        app.voice._awake_until["living_room"] = app.voice._time() + 8
        await app.voice.handle_text("never mind", room="living_room")
        assert len(app.reminders.list()) == 1  # an ordinary "never mind" again: the alarm stays
    finally:
        await app.stop()


async def test_the_hud_undo_button_names_the_alarm(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import Recorder

    app, _ = await _app(settings, clock)
    try:
        rec = Recorder(app.bus, "undo.recorded")
        await app.voice.handle_text("hey basil 330 pm", room="living_room")
        await app.bus.drain()
        row = rec.of("undo.recorded")[-1]
        assert row["label"] == "alarm for 3:30 PM" and row["undoable"] and row["source"] == "voice"
        out = await app.undo.undo(row["id"])  # the toast's Undo button
        assert out["undone"] and out["text"] == "Done. I cancelled the alarm."
    finally:
        await app.stop()
