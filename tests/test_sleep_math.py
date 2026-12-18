"""Wake and bed times worked out from the clock."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.cos.datequestions import clock_answer

TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 13, 19, 30, tzinfo=TZ)


@pytest.mark.parametrize("said, reply", [
    ("if I go to bed now when should I get up", "Up at 3:30 AM gets you 8 hours from now."),
    ("if I fall asleep right now, what time should I wake up for 7 hours", "Up at 2:30 AM gets you 7 hours from now."),
    ("what time should I wake up for 9 hours of sleep?", "Up at 4:30 AM gets you 9 hours from now."),
    ("when should I go to bed to get up at 6", "Be asleep by 10:00 PM for 8 hours."),
    ("what time do I need to go to bed if I have to wake up at 5:30 am for 7 hours", "Be asleep by 10:30 PM for 7 hours."),
    ("what time should I go to bed if I have to wake up at 5:30 am", "Be asleep by 9:30 PM for 8 hours."),
    ("when should I go to sleep to wake up at 2 and get 9 hours", "Asleep now gets you 6 hours 30 minutes."),
    ("what time should I go to bed", None),
    ("when should I wake up", None),
])
def test_sleep_times(said: str, reply: str | None) -> None:
    assert clock_answer(said, NOW, TZ) == reply


def test_clock_change_counts() -> None:
    before = datetime(2026, 3, 7, 22, 0, tzinfo=TZ)
    assert clock_answer("if I go to bed now when should I get up", before, TZ) == "Up at 7:00 AM gets you 8 hours from now."



def test_daytime_wake_time_without_now_goes_to_the_model() -> None:
    assert clock_answer("what time should I wake up for 8 hours of sleep", NOW.replace(hour=10), TZ) is None
