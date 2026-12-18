"""'Is it Friday' and 'what week is it' are answered without the model."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,reply", [  # the frozen clock is Thursday, November 26, 2026
    ("is it Thursday", "Yes, today is Thursday."),
    ("is today a friday", "No, today is Thursday."),
    ("is tomorrow Friday", "Yes, tomorrow is Friday."),
    ("what week is it", "It's week 48."),
    ("what's the week number", "It's week 48."),
])
async def test_day_and_week(db, clock, said, reply):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


async def test_a_longer_ask_is_left_to_the_model(db, clock):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("is it friday the dentist visit", person=True) is None
