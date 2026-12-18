"""Lengths of time converted without the model."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,reply", [
    ("how many days is 72 hours", "72 hours is 3 days."),
    ("how many hours is 200 minutes", "200 minutes is about 3.33 hours."),
    ("how many days are in 3 weeks", "3 weeks is 21 days."),
    ("how many hours in 1 day", "1 day is 24 hours."),
    ("how many minutes in 2 hours", "2 hours is 120 minutes."),
])
async def test_time_units(db, clock, said, reply):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply
