"""Timer lengths said without the unit at the end, or without "an" at the start."""
import pytest

from basil.cos.instant import _TIMER_SET
from basil.tools.reminders import parse_duration


@pytest.mark.parametrize("said,seconds", [
    ("an hour thirty", 5400),
    ("two hours fifteen", 8100),
    ("an hour and forty five", 6300),
    ("five minutes thirty", 330),
    ("hour and 15 minutes", 4500),
    ("hour and a half", 5400),
    ("an hour 30", 5400),
])
def test_spoken_lengths(said: str, seconds: int) -> None:
    assert parse_duration(said) == seconds


@pytest.mark.parametrize("said,seconds", [
    ("set a timer for an hour thirty", 5400),
    ("timer for an hour 30", 5400),
    ("set a timer for 2 hours fifteen", 8100),
    ("set a timer for an hour for the roast", 3600),
])
def test_the_instant_timer_hears_them(said: str, seconds: int) -> None:
    match = next(m for rx in _TIMER_SET if (m := rx.match(said)))
    assert parse_duration(match.group("dur")) == seconds
