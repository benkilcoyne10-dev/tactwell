"""Solstice, century, decade, month end and a said money split: answered in code."""
import pytest

from test_instant_near_and_ago import ask


# asked on Sunday, December 13, 2026
async def test_solstice_is_the_first_day_of_the_season():
    assert await ask("when is the winter solstice") == await ask("when is the first day of winter") is not None
    assert await ask("what's the shortest day of the year") == await ask("what's the first day of winter")


@pytest.mark.parametrize("text,reply", [
    ("what century is it", "The 21st century."),
    ("what decade are we in", "The 20s."),
    ("when does the month end", "That's Thursday, December 31."),
    ("what's 100 dollars split 3 ways", "About $33.33 each."),
])
async def test_answered(text, reply):
    assert await ask(text) == reply


async def test_left_to_the_model():
    assert await ask("what's 84 split 3 ways") is None
