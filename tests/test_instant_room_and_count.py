"""Room area, next even number, N at a price each, minutes from a clock time, counting: answered in code."""
import pytest

from test_instant_near_and_ago import ask


@pytest.mark.parametrize("text,reply", [
    ("what's the area of a 10 by 12 room", "120 square feet."),
    ("how many square feet is 10 by 12", "120 square feet."),
    ("what's the next even number after 7", "8."),
    ("what's the next odd number after 7", "9."),
    ("how much is 3 for 10 dollars each", "That's $30.00."),
    ("what's 45 minutes from 3:30", "4:15."),
    ("what's 45 minutes before 12:15", "11:30."),
    ("count to ten", "1, 2, 3, 4, 5, 6, 7, 8, 9, 10."),
    ("how far is a marathon", "26.2 miles, about 42.2 kilometers."),
    ("how far is a half marathon", "13.1 miles, about 21.1 kilometers."),
])
async def test_answered(text, reply):
    assert await ask(text) == reply


async def test_left_to_the_model():
    assert await ask("count to 50") is None
    assert await ask("how long is a marathon training plan") is None
