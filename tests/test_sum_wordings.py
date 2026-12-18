import asyncio

import pytest

from basil.cos import barbell
from basil.cos.quicksums import answer


@pytest.mark.parametrize("said,reply", [
    ("round 3.14159 to 2 decimals", "That's 3.14."),
    ("round 2.345 to 2 decimal places", "That's 2.35."),
    ("round 2.5", "That's 3."),
    ("how long will it take to go 150 miles at 75 miles an hour", "About 2 hours."),
    ("what's the average speed if i drive 120 miles in 2 hours", "60 miles an hour."),
    ("what's my average speed for 100 miles in 0 hours", None),
    ("how much is 20 an hour a year", "$41,600.00 a year at 40 hours a week, before tax."),
    ("what is 60000 a year per hour", "$28.85 an hour at 40 hours a week, before tax."),
    ("how much is 12 dollars a month for a year", "$144.00 a year."),
    ("what's 3 fifths as a percent", "60%."),
    ("what is 0.375 as a fraction", "That's 3/8."),
])
def test_sums(said: str, reply: str | None) -> None:
    assert answer(said) == reply


@pytest.mark.parametrize("said,reply", [
    ("what is 225 pounds in plates", "225 is the bar with two 45s on each side."),
    ("what plates do i need for 185", "185 is the bar with a 45 and a 25 on each side."),
    ("what's 80 percent of my one rep max of 225", "That's 180 pounds."),
    ("what's 80 percent of my 225 max", "That's 180 pounds."),
    ("how much is 5 sets of 10 at 135", "That's 6,750 pounds over 50 reps."),
])
def test_barbell(said: str, reply: str) -> None:
    got = asyncio.run(barbell.instant(said, True))
    assert got and got[0] == reply
