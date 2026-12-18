"""Speeds, spoons and cube roots, answered without the model."""
import pytest

from basil.cos import instant, quicksums


@pytest.mark.parametrize("said,reply", [
    ("what's 100 kph in mph", "100 kilometers per hour is 62.14 miles per hour."),
    ("what's 30 miles per hour in kilometers per hour", "30 miles per hour is 48.28 kilometers per hour."),
    ("how many milliliters in a tablespoon", "1 tablespoon is 14.79 milliliters."),
    ("how many teaspoons in a tablespoon", "1 tablespoon is 3 teaspoons."),
    ("what's 72 degrees fahrenheit in celsius", "72 degrees Fahrenheit is 22.22 degrees Celsius."),
])
def test_conversions(said, reply):
    m = next(m for rx in instant._CONVERT if (m := rx.match(said)))
    assert instant._convert(m) == reply


def test_cube_root_and_listening():
    assert quicksums.answer("what's the cube root of 27") == "That's 3."
    assert quicksums.answer("what is the cube root of 10") == "About 2.15."
    assert instant._THERE.match("are you listening")
