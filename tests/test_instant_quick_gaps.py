"""'Pick one: pizza or tacos', the time difference to a city, and minutes added to a clock time."""
import pytest

from tests.test_instant import make


async def test_pick_one(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said in ("pick one: pizza or tacos", "hey Basil, choose between pizza and tacos?"):
        assert await inst.answer(said, person=True) in ("Pizza.", "Tacos.")


@pytest.mark.parametrize("said, reply", [
    ("what's the time difference to London?", "London is 6 hours ahead."),
    ("how many hours behind is LA", "LA is 2 hours behind."),
    ("time difference with Chicago", "Chicago is on the same time as here."),
    ("what's the time difference between here and India", "India is 11 hours 30 minutes ahead."),
    ("add 45 minutes to 2:15", "3:00."),
    ("what's 11:30 pm plus 2 hours", "1:30 AM the next day."),
    ("what is 20 minutes before 12:10 a.m.", "11:50 PM the day before."),
    ("what's 90 minutes after 9 am", "10:30 AM."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", [
    "choose between taking the job and staying here", "pick between those and these", "pick one of my tasks",
    "what's the time difference to Narnia", "add 45 minutes to my workout", "add 5 minutes to 7",
])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None


async def test_days_from_now_and_ago(db, clock) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    from tests.conftest import CHICAGO

    clock.freeze(datetime(2026, 12, 13, 12, 0, tzinfo=CHICAGO))
    inst, *_ = make(db, clock)
    assert await inst.answer("what's 30 days from now?", person=True) == "That's Tuesday, January 12, 2027."
    assert await inst.answer("what was the date 90 days ago", person=True) == "That was Monday, September 14."
    assert await inst.answer("what day was it two weeks ago", person=True) == "That was Sunday, November 29."
    assert await inst.answer("what's 3 hours from now", person=True) == "It'll be 3:00 PM."
    for said in ("what's 3 hours from now on", "what was the date of the game 3 days ago"):
        assert await inst.answer(said, person=True) is None, said
