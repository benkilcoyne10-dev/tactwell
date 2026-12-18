import pytest

from basil.cos.quicksums import answer


@pytest.mark.parametrize("said,reply", [
    ("what comes after thursday", "Friday."),
    ("what day is before monday", "Sunday."),
    ("what's 3 pm eastern in central", "2:00 PM Central."),
    ("what's 11:30 pm pacific in eastern", "2:30 AM Eastern the next day."),
    ("what's 2 hours 30 minutes plus 1 hour 45 minutes", "4 hours 15 minutes."),
    ("what's 1 hour minus 20 minutes", "40 minutes."),
    ("what's 2 plus 3", None),
    ("how long is 1000 seconds", "16 minutes 40 seconds."),
    ("how old will i be in 2040 if i was born in 2001", "38 or 39, depending on whether your birthday has passed."),
])
def test_clock_spans(said: str, reply: str | None) -> None:
    assert answer(said) == reply
