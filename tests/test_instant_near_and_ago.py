"""Next month, last year, the time 20 minutes ago, days since a holiday: answered in code."""
import datetime as dt

import pytest

from basil.cos.instant import Instant


class Clock:
    def __init__(self, *when):
        self.when = dt.datetime(*when).astimezone()

    def now(self):
        return self.when


async def ask(text, *when):
    got = await Instant(Clock(*(when or (2026, 12, 13, 9, 0)))).answer(text, True)
    return None if got is None else str(getattr(got, "text", got[0] if isinstance(got, tuple) else got))


@pytest.mark.parametrize("text,reply", [
    ("what's next month", "January 2027."),
    ("what was last month", "November."),
    ("what month is next", "January 2027."),
    ("what's next year", "2027."),
    ("what year was last year", "2025."),
    ("how many days in a leap year", "366."),
    ("what's the time in 90 minutes", "It'll be 10:30 AM."),
    ("what time was it 20 minutes ago", "It was 8:40 AM."),
    ("what time was it 10 hours ago", "It was 11:00 PM yesterday."),
    ("how many days ago was thanksgiving", "17 days since Thanksgiving, Thursday, November 26."),
    ("how long ago was halloween", "43 days since Halloween, Saturday, October 31."),
    ("how many days since new year's", "346 days since New Year's Day, Thursday, January 1."),
    ("how long since christmas", "353 days since Christmas, Thursday, December 25, 2025."),
])
async def test_answered(text, reply):
    assert await ask(text) == reply


async def test_january_looks_back_a_year():
    assert await ask("what was last month", 2027, 1, 5, 9, 0) == "December 2026."


async def test_other_wordings_stay_the_models():
    assert await ask("what's last month's bill") is None
    assert await ask("how long since my last run") is None
