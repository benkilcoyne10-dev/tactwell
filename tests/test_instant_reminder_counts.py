"""Reminder counts, "did I set a reminder for ..." and how long the stopwatch has run, answered in code."""
from __future__ import annotations

from basil.cos.board import TaskBoard
from basil.cos.instant import Instant
from basil.events import EventBus
from basil.tools.reminders import ReminderService
from tests.test_instant import Undo


def make(db, clock):  # type: ignore[no-untyped-def]
    service = ReminderService(db, EventBus(), clock)
    return Instant(clock, db, service, TaskBoard(db, EventBus()), None, Undo(), mode_fn=lambda: "live")


async def test_count_and_did_i_set(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)
    assert await inst.answer("how many reminders do I have today", person=True) == "No reminders today."
    await inst.answer("remind me to take out the trash in 2 hours", person=True)
    assert "take out the trash" in (await inst.answer("how many reminders do I have", person=True)).lower()
    for said in ("did I set a reminder for trash", "do I have a reminder to take out the trash",
                 "do I have a trash reminder"):
        assert "take out the trash" in (await inst.answer(said, person=True)).lower(), said
    # nothing matching goes to the model, which can look harder than a word match
    assert await inst.answer("did I set a reminder for the dentist", person=True) is None


async def test_stopwatch_running_time(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)
    await inst.answer("start a stopwatch", person=True)
    assert "on the stopwatch" in await inst.answer("how long has the stopwatch been running", person=True)
