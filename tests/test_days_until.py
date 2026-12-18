"""'How many days until Christmas'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("how many days until Christmas", "29 days until Friday, December 25."),
    ("how many more days till christmas eve", "28 days until Thursday, December 24."),
    ("how many days are there until New Year's Day", "36 days until Friday, January 1."),
    ("how many days until Friday", "1 day until Friday, November 27."),
    ("how many sleeps till December 1st", "5 days until Tuesday, December 1."),
    ("how many days until november 26", "That's today, Thursday, November 26."),
])
async def test_days_until(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # Thursday, November 26
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["how many days until my flight", "how many days until the season starts"])
async def test_other_countdowns_go_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
