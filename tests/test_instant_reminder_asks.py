"""Asking about a reminder: when one is due, and what the last one was."""
from __future__ import annotations

from datetime import timedelta

from tests.test_instant import make


async def test_when_is_a_named_reminder(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    reminders.add("Pay rent", "tomorrow at 9 am")
    assert await inst.answer("when is my reminder to pay rent", person=True) == "Pay rent: tomorrow at 9:00 AM."
    assert await inst.answer("what time is the rent reminder", person=True) == "Pay rent: tomorrow at 9:00 AM."
    assert await inst.answer("when is my reminder to pay rent", person=False) is None


async def test_when_stays_with_the_model_when_two_match(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    reminders.add("Pay rent", "tomorrow at 9 am")
    reminders.add("Ask about rent", "tomorrow at 10 am")
    assert await inst.answer("when is the rent reminder", person=True) is None


async def test_what_did_you_remind_me_about(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    assert await inst.answer("what did you remind me about", person=True) is None
    reminders.add("Call mom", "in 10 minutes")
    clock.freeze(clock.now() + timedelta(minutes=10))
    await reminders.check_due()
    clock.freeze(clock.now() + timedelta(minutes=5))
    assert await inst.answer("what did you remind me about", person=True) == "Call mom, 5 minutes ago."
    assert await inst.answer("what was that reminder", person=True) == "Call mom, 5 minutes ago."
    clock.freeze(clock.now() + timedelta(days=2))
    assert await inst.answer("what did you remind me about", person=True) is None
