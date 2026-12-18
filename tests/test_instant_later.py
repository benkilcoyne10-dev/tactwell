""""What time will it be in 45 minutes?" and "what's the date 30 days from now?" (clock: Thu Nov 26 2026, 10 AM)."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what time will it be in 45 minutes", "It'll be 10:45 AM."),
    ("Basil, what time will it be in an hour and a half?", "It'll be 11:30 AM."),
    ("what time will it be 8 hours from now", "It'll be 6:00 PM."),
    ("what time is it in 45 minutes", "It'll be 10:45 AM."),
    ("what time will it be in 20 hours","It'll be 6:00 AM tomorrow."),
    ("what's the date in 30 days", "That's Saturday, December 26."),
    ("what day will it be in 2 weeks", "That's Thursday, December 10."),
    ("what is the date 10 days from today", "That's Sunday, December 6."),
    ("what's the date in 6 weeks", "That's Thursday, January 7, 2027."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", [
    "what time will it be in Tokyo",
    "what time will it be when I land",
    "what's the date in 3 business days",
    "what's the date in 99999 days",
])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
