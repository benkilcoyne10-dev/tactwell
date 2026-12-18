"""'Put X on my to-do list' and 'what's on my list'."""
import pytest

from basil.cos.instant import _TASK, _TASKS, _TIMER_ADD


@pytest.mark.parametrize("said", ["put call the vet on my to-do list", "add call the vet to my list",
                                  "put call the vet on the list"])
def test_adds(said: str) -> None:
    assert next(m for rx in _TASK if (m := rx.match(said))).group("what") == "call the vet"


def test_asks() -> None:
    assert _TASKS.match("what's on my list")


@pytest.mark.parametrize("said", ["put the porch light on", "put 5 minutes on the timer", "put this on my calendar"])
def test_not_a_task(said: str) -> None:
    assert not any(rx.match(said) for rx in _TASK)


def test_timer_still_hears_put() -> None:
    assert _TIMER_ADD.match("put 5 minutes on the timer")
