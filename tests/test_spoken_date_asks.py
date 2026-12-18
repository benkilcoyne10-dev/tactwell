"""'What date is two weeks from today'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what date is two weeks from today", "That's Thursday, December 10."),
    ("what day is 3 days from now?", "That's Sunday, November 29."),
])
async def test_spoken_date_asks(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


async def test_next_friday_stays_with_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert not await inst.answer("what's the date next friday", person=True)
