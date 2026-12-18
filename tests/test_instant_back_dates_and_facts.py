"""Days gone by, tax, Roman numerals and small fixed facts: answered in code."""
import pytest

from test_instant_near_and_ago import ask


# asked on Sunday, December 13, 2026 at 9:00 AM
@pytest.mark.parametrize("text,reply", [
    ("what year was 25 years ago", "2001."),
    ("how long ago was 1999", "27 years ago."),
    ("what was the date last friday", "That was Friday, December 11."),
    ("what date was it last sunday", "That was Sunday, December 6."),
    ("what day was december 1st", "December 1 was a Tuesday."),
    ("what day was the 25th of december", "December 25, 2025 was a Thursday."),
    ("what's 8 percent tax on 40", "$3.20 tax, $43.20 total."),
    ("what's 45 in roman numerals", "XLV."),
    ("what's the roman numeral for 2026", "MMXXVI."),
    ("how many zeros in a billion", "9."),
    ("how many sides does a hexagon have", "6."),
    ("how many is a baker's dozen", "13."),
    ("is it morning or night", "Morning. It's 9:00 AM."),
])
async def test_answered(text, reply):
    assert await ask(text) == reply


async def test_chance():
    assert 1 <= int((await ask("roll a d20")).rstrip(".")) <= 20
    assert await ask("pick heads or tails") in ("Heads.", "Tails.")
    assert (await ask("random number")).endswith("from 1 to 100.")


@pytest.mark.parametrize("text", ["how long ago was 2030", "what's 5000 in roman numerals", "what's the date next tuesday"])
async def test_left_to_the_model(text):
    assert await ask(text) is None
