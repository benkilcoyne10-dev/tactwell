"""5K in miles, pints, "born in 2004" and a random number, answered without the model."""
from datetime import date

import pytest

from basil.cos import datequestions, instant


@pytest.mark.parametrize("said,reply", [
    ("how many miles is a 5k", "A 5K is 3.1 miles."),
    ("how long is a 10k", "A 10K is 6.2 miles."),
])
def test_road_races(said, reply):
    assert instant._run_or_height(said) == reply


@pytest.mark.parametrize("said,reply", [
    ("how many pints in a gallon", "1 gallon is 8 pints."),
    ("how many ounces in a pint", "1 pint is 16 ounces."),
])
def test_pints(said, reply):
    m = next(m for rx in instant._CONVERT if (m := rx.match(said)))
    assert instant._convert(m) == reply


def test_age_of_someone_born_in():
    said = "how old would someone born in 2004 be"
    assert datequestions.answer(said, date(2026, 12, 13)).startswith("21 or 22")


def test_any_number():
    assert instant._ANY_NUMBER.match("give me a random number")
    assert not instant._ANY_NUMBER.match("give me a number")
