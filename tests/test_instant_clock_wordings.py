"""Clock wordings: tomorrow's hour, 24 hour time."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,reply", [
    ("how many hours until 9 am tomorrow", "23 hours until 9:00 AM tomorrow."),
    ("what's military time for 3 pm", "3:00 PM is 1500."),
    ("what's 12:30 am in military time", "12:30 AM is 0030."),
    ("what's 1430 in regular time", "1430 is 2:30 PM."),
    ("what time is 0015 in standard time", "0015 is 12:15 AM."),
])
async def test_clock_wordings(db, clock, said, reply):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["how long until 9 tomorrow", "what's military time for lunch", "what is 1430"])
async def test_still_the_models(db, clock, said):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
