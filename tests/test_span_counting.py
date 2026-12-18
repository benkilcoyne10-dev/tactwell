"""'What's 200 minutes in hours', 'how many months until June'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's 90 minutes in hours", "1 hour 30 minutes."),
    ("what's 200 minutes in hours and minutes?", "3 hours 20 minutes."),
    ("convert 120 minutes to hours", "2 hours."),
    ("how many weeks in a year", "52 weeks and a day, or two days in a leap year."),
    ("how many days left this month", "4 days left in November after today."),
    ("how many months until june", "June starts 7 months from this one."),
    ("how many months until december", "December starts next month."),
])
async def test_span_counting(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["how many months until november", "what's 45 minutes in hours",
                                  "how many months until my lease ends"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert not await inst.answer(said, person=True)
