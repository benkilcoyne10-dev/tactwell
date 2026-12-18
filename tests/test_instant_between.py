""""How many hours between 9 AM and 5:30 PM?\""""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("how many hours between 9 am and 5:30 pm", "8 hours 30 minutes."),
    ("Basil, how long is it from 10 p.m. to 6 a.m.?", "8 hours."),
    ("how many hours are there between noon and midnight", "12 hours."),
    ("how long from 12 am to 12:45 am", "45 minutes."),
    ("how many minutes between 11:50 AM and 12:10 PM", "20 minutes."),
    ("how many minutes between 9 AM and 10:30 AM", "90 minutes."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", [
    "how many hours between 9 and 5",  # am or pm unsaid
    "how long between 9 am and 9 am",
    "how long is it from here to noon street",
])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None


async def test_minutes_until_a_clock_time(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    reply = await inst.answer("how many minutes until midnight", person=True)
    assert reply and " minute" in reply.split(" until ")[0] and "hour" not in reply
