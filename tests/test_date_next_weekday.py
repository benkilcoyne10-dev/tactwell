""""What date is Friday": the coming one, no model."""
import pytest

from basil.cos.datequestions import _DATE_ON


@pytest.mark.parametrize("said", [
    "what's the date this tuesday",
    "what is the date on friday",
    "what date is friday",
    "what's monday's date",
])
def test_heard(said: str) -> None:
    m = _DATE_ON.match(said)
    assert m and (m.group("day") or m.group("day2"))


def test_next_is_ambiguous_so_the_model_takes_it() -> None:
    assert not _DATE_ON.match("what date is next friday")


def test_a_date_that_is_not_a_weekday() -> None:
    assert not _DATE_ON.match("what's the date next week")
