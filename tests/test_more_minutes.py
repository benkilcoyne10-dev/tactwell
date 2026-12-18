"""More time on a running timer however it's said, and the weekday a date falls on."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said", ["add one more minute", "add another 2 minutes", "give it two more minutes",
                                  "one more minute on the timer", "2 more minutes on the timer"])
async def test_more_time(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    await inst.answer(said, person=True)  # nothing running: nothing is made
    assert not reminders.list()
    await inst.answer("set a timer for 10 minutes", person=True)
    before = reminders.list()[0]["due_at"]
    assert await inst.answer(said, person=True)
    assert reminders.list()[0]["due_at"] > before


async def test_add_without_more_is_not_a_timer(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    await inst.answer("set a timer for 10 minutes", person=True)
    before = reminders.list()[0]["due_at"]
    await inst.answer("add 2 hours", person=True)
    assert reminders.list()[0]["due_at"] == before


async def test_what_day_is(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # Thursday, November 26, 2026
    assert await inst.answer("what day is the 26th", person=False) == "Thursday, November 26."
    assert await inst.answer("what day is the 25th?", person=False) == "Friday, December 25."
    assert await inst.answer("what day is the 45th", person=False) is None
