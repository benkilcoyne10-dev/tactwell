import asyncio
from datetime import datetime

import pytest

from basil.cos.instant import Instant


class Sunday:
    def now(self) -> datetime:
        return datetime(2026, 12, 13, 16, 45).astimezone()


@pytest.mark.parametrize("said,reply", [
    ("how many weeks until march", "11 weeks and 1 day until Monday, March 1."),
    ("how many days until march", "78 days until Monday, March 1."),
    ("how many days until december", None),
    ("how many business days until friday", "5 weekdays through Friday, December 18."),
    ("how many work days are left until christmas", "10 weekdays through Friday, December 25."),
    ("what's 8 hours from 10 pm", "6:00 AM the next day."),
    ("what grade is 43 out of 50", "86%."),
    ("how long is 90 minutes in hours", "1 hour 30 minutes."),
])
def test_until_and_grades(said: str, reply: str | None) -> None:
    assert asyncio.run(Instant(Sunday()).answer(said, True)) == reply
