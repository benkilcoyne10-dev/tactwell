"""Timer lengths said the short way."""
import pytest

from basil.tools.reminders import parse_duration


@pytest.mark.parametrize("said, seconds", [
    ("couple of hours", 7200), ("a couple of minutes", 120), ("an hour and a quarter", 4500),
    ("2 minutes 30", 150), ("two minutes and 30", 150), ("a minute 30", 90),
    ("a minute and a half", 90), ("an hour 30", 5400),  # unchanged
])
def test_said_the_short_way(said, seconds):
    assert parse_duration(said) == seconds
