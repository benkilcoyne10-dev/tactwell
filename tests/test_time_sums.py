"""Sleep and time-difference sums are answered in code."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, answer", [
    ("what's the time difference between 9 am and 5:30 pm", "8 hours 30 minutes"),
    ("how many hours of sleep if I go to bed at 10 and wake at 6", "8 hours."),
    ("how much sleep will I get if I go to bed at 12:30 and get up at 7", "6 hours 30 minutes."),
    ("if I go to bed now how much sleep will I get before 6 am", "7 hours if you fall asleep now."),
    ("what time should I go to bed to get 8 hours if I wake at 6", "Asleep now gets you 7 hours."),
])
async def test_time_sums(db, clock, said, answer):
    clock.freeze(clock.now().replace(hour=23, minute=0, second=0, microsecond=0))
    inst, *_ = make(db, clock)
    out = await inst.answer(said, person=True)
    assert out and answer in str(out)
