"""Sleep if I'm up at six: counted from now, in code."""
import pytest

from test_instant_near_and_ago import ask


@pytest.mark.parametrize("text,reply", [
    ("how much sleep will i get if i wake up at 6", "7 hours 45 minutes if you fall asleep now."),
    ("how many hours of sleep would i get if i get up at 5:30 am", "7 hours 15 minutes if you fall asleep now."),
])
async def test_at_bedtime(text, reply):
    assert await ask(text, 2026, 12, 13, 22, 15) == reply


async def test_daytime_is_the_models():
    assert await ask("how much sleep will i get if i wake up at 6") is None  # asked at 9 AM

