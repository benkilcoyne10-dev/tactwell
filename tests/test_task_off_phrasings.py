"""'Cross milk off my list' and 'what's left on my list'."""
import pytest

from basil.cos.instant import _TASK_DONE, _TASKS


@pytest.mark.parametrize("said", ["cross milk off my list", "check milk off the list", "tick milk off my to-do list",
                                  "take milk off my list", "mark milk off my todo list", "cross milk off of my list",
                                  "check off milk", "check off milk on my list", "mark milk as done"])
def test_marks_it_off(said: str) -> None:
    m = _TASK_DONE.match(said)
    assert (m.group("what") or m.group("what2") or m.group("what3")) == "milk"


@pytest.mark.parametrize("said", ["check the stove is off", "take the day off", "mark took friday off",
                                  "take milk off my shopping list", "turn milk off my list"])
def test_left_for_the_model(said: str) -> None:
    assert not _TASK_DONE.match(said)


@pytest.mark.parametrize("said", ["what's left on my list", "what is still on my to-do list", "what's on my list"])
def test_whats_left(said: str) -> None:
    assert _TASKS.match(said)
