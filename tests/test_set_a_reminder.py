"""'Set a reminder …' means 'remind me …'."""
from datetime import datetime, timedelta, timezone

import pytest

from basil.cos.instant import _REMIND, _norm
from basil.tools.reminders import parse_when


@pytest.mark.parametrize("said,when", [
    ("set a reminder to call Mom at 5 pm", "at 5 pm"),
    ("set a reminder for 5 pm to call Mom", "at 5 pm"),
    ("create a reminder for tomorrow to call Mom", "tomorrow"),
    ("Basil, make a reminder in 20 minutes to call Mom", "in 20 minutes"),
    ("add a reminder for friday at 9 am to call Mom", "friday at 9 am"),
])
def test_same_as_remind_me(said: str, when: str) -> None:
    m = next(m for m in (r.match(_norm(said)) for r in _REMIND) if m)
    assert (m.group("what"), m.group("when").lower()) == ("call Mom", when)


@pytest.mark.parametrize("said", ["set a reminder", "set a reminder for Mom's birthday", "set a reminder to call Mom"])
def test_no_time_goes_to_the_model(said: str) -> None:
    assert not any(r.match(_norm(said)) for r in _REMIND)


@pytest.mark.parametrize("said, hour, day", [("monday at 9 sharp", 9, 14), ("lunchtime tomorrow", 12, 13),
                                             ("tomorrow at lunch", 12, 13), ("noon sharp tomorrow", 12, 13)])
def test_sharp_and_lunchtime_are_understood(said: str, hour: int, day: int) -> None:
    saturday = datetime(2026, 12, 12, 16, 30, tzinfo=timezone(timedelta(hours=-6)))
    moment = parse_when(said, saturday)
    assert (moment.day, moment.hour, moment.minute) == (day, hour, 0)

