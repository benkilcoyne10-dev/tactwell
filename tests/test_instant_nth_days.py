"""Days until the 25th, the first Monday of next month, powers said in words: answered in code."""
import pytest

from test_instant_near_and_ago import ask


# asked on Sunday, December 13, 2026
@pytest.mark.parametrize("text,reply", [
    ("how many days until the 25th", "12 days until Friday, December 25."),
    ("how many days until the 13th", "31 days until Wednesday, January 13, 2027."),
    ("when is the next friday the 13th", "That's Friday, August 13, 2027."),
    ("what's the first monday of next month", "That's Monday, January 4, 2027."),
    ("when is the last friday in december", "That's Friday, December 25."),
    ("what is 9 to the fourth power", "That's 6,561."),
    ("how many ml in a fluid ounce", "About 29.57."),
])
async def test_answered(text, reply):
    assert await ask(text) == reply


async def test_yet():
    assert await ask("is it friday yet") == await ask("is it friday")


async def test_left_to_the_model():
    assert await ask("how many days until the 45th") is None
