"""Yesterday, weeks until, days left in the year, leap years. Frozen at Thursday, Nov 26, 2026."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what was yesterday's date", "Yesterday was Wednesday, November 25."),
    ("what day was yesterday", "Yesterday was Wednesday, November 25."),
    ("how many weeks until Christmas", "4 weeks and 1 day until Friday, December 25."),
    ("how many weeks until December 10th", "2 weeks until Thursday, December 10."),
    ("how many days between now and December 25th", "29 days until Friday, December 25."),
    ("how many days are left in the year", "35 days left in 2026 after today."),
    ("is it a leap year", "No, 2026 isn't. The next leap year is 2028."),
    ("is 2028 a leap year?", "Yes, 2028 is a leap year."),
    ("is 2100 a leap year", "No, 2100 isn't. The next leap year is 2104."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["how many weeks until my flight", "what was yesterday's workout"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
