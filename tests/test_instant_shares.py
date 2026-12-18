"""Percent of, fractions as decimals, percent change, a tip, opposites and a few fixed facts: answered in code."""
import pytest

from test_instant_near_and_ago import ask


@pytest.mark.parametrize("text,reply", [
    ("what percent of 80 is 20", "25%."),
    ("what's 1 over 8 as a decimal", "0.125."),
    ("what's three eighths as a percent", "37.5%."),
    ("what's the percent change from 50 to 65", "Up 30%."),
    ("what's a good tip on 45 dollars", "18 percent is $8.10, 20 percent is $9.00."),
    ("what's the opposite of east", "West."),
    ("which way is opposite of north", "South."),
    ("how many states are there", "50."),
])
async def test_answered(text, reply):
    assert await ask(text) == reply


async def test_left_to_the_model():
    assert await ask("what's the opposite of happy") is None
    assert await ask("what percent of 0 is 4") is None
