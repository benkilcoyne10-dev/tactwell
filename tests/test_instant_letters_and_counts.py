"""Letters of the alphabet, fifths and tenths, and how many Fridays are left: answered in code."""
import pytest

from test_instant_near_and_ago import ask


@pytest.mark.parametrize("text,reply", [
    ("what letter comes after q", "R."),
    ("what comes before m in the alphabet", "L."),
    ("what's the 5th letter of the alphabet", "E."),
    ("what's one fifth of 250", "That's 50."),
    ("what's a tenth of 90", "That's 9."),
    ("how many fridays are left this year", "2 Fridays left in 2026 after today."),
    ("how many weekends until christmas", "1 weekend before Christmas."),
    ("how many mondays until christmas", "2 Mondays before Christmas."),
])
async def test_answered(text, reply):
    assert await ask(text) == reply


@pytest.mark.parametrize("text", ["what comes after a", "what letter comes after z", "what's the 40th letter of the alphabet"])
async def test_left_to_the_model(text):
    assert await ask(text) is None
