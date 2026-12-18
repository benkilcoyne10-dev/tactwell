from datetime import date
from zoneinfo import ZoneInfo

import pytest

from basil.cos.datequestions import answer

CHICAGO = ZoneInfo("America/Chicago")
TODAY = date(2026, 12, 13)  # a Sunday


@pytest.mark.parametrize("said,reply", [
    ("what's the date a week from friday", "That's Friday, December 25."),
    ("what is the date two weeks from tomorrow", "That's Monday, December 28."),
    ("what's the date a week from sunday", "That's Sunday, December 20."),
    ("what day is 3 weeks from monday", "That's Monday, January 4, 2027."),
    ("what's the first of next month", "That's Friday, January 1, 2027."),
    ("when is the last day of this month", "That's Thursday, December 31."),
    ("when is the first day of spring", "Spring starts Saturday, March 20, 2027."),
    ("when is the first day of winter", "Winter starts Monday, December 21."),
    ("what season is it", "It's fall."),
    ("what's the first of the season", None),
])
def test_date_math(said: str, reply: str | None) -> None:
    assert answer(said, TODAY, CHICAGO) == reply


@pytest.mark.parametrize("today,season", [(date(2027, 1, 5), "winter"), (date(2027, 3, 20), "spring"),
                                          (date(2027, 9, 22), "summer"), (date(2027, 9, 23), "fall")])
def test_season_turns_on_the_local_day(today: date, season: str) -> None:
    assert answer("what season is it", today, CHICAGO) == f"It's {season}."
