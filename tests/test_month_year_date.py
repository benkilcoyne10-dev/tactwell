"""'What month is it', 'what's the date on Friday'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what month is it", "It's November."),
    ("what year is this", "It's 2026."),
    ("what's the date on Friday", "Friday is November 27."),
    ("what is the date this Monday", "Monday is November 30."),
    ("what's Friday's date", "Friday is November 27."),
])
async def test_asks(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # Thursday, November 26
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["what's the date next Tuesday", "what month is my flight", "what's Friday"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
