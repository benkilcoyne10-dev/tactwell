"""Year lengths, years from now, the next leap year and 'is it noon yet'."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from basil.cos.datequestions import answer, clock_answer

TODAY = date(2026, 12, 13)


@pytest.mark.parametrize("said, reply", [
    ("how many days are there in February 2028?", "February 2028 has 29 days."),
    ("what year was it 10 years ago", "2016."),
    ("what year will it be in 5 years", "2031."),
    ("when is the next leap year", "2028."),
    ("how long until new year", "19 days until Friday, January 1, 2027."),
])
def test_calendar_counts(said: str, reply: str) -> None:
    assert answer(said, TODAY) == reply


@pytest.mark.parametrize("hour, reply", [(9, "Not yet, it's 9:05 AM."), (13, "Yes, it's 1:05 PM.")])
def test_noon(hour: int, reply: str) -> None:
    tz = ZoneInfo("America/Chicago")
    assert clock_answer("is it noon yet", datetime(2026, 12, 13, hour, 5, tzinfo=tz), tz) == reply
