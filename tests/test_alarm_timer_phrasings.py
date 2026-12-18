"""'Set a 6 am alarm', 'do I have any timers'."""
import pytest

from basil.cos.instant import _ALARM_SET, _TIMER_LEFT, _norm


@pytest.mark.parametrize("said", ["set a 6 am alarm", "set 6 am alarm", "alarm for 6 am", "set an alarm for 6 am"])
def test_alarm(said: str) -> None:
    assert _ALARM_SET.match(_norm(said)).group("when").lower() == "6 am"


@pytest.mark.parametrize("said", ["set a 6 alarm", "alarm for the garage", "set a loud alarm"])
def test_not_an_alarm(said: str) -> None:
    assert not _ALARM_SET.match(_norm(said))


@pytest.mark.parametrize("said", ["do i have any timers", "do i have a timer running", "how many timers do i have",
                                  "how many timers are running"])
def test_timers(said: str) -> None:
    m = _TIMER_LEFT.match(said)
    assert m and not (m.group("name") or m.group("name2"))
