"""Other ways of asking the time, the day, the next reminder and the alarm."""
import pytest

from basil.cos.instant import _ALARMS, _DATE, _NEXT_REMINDER, _TIME


@pytest.mark.parametrize("rx,said", [
    (_TIME, "do you have the time"),
    (_TIME, "do you know what time it is"),
    (_DATE, "what day is it today"),
    (_NEXT_REMINDER, "what time is my next reminder"),
    (_ALARMS, "when's my alarm"),
    (_ALARMS, "what time's my alarm"),
])
def test_heard(rx, said: str) -> None:
    assert rx.match(said)


def test_a_question_about_something_else_goes_to_the_model() -> None:
    assert not _TIME.match("do you have the time to help me with my essay")
