"""'Wake me up at 6 am' and 'read me my list'."""
import pytest

from basil.cos.instant import _ALARM_SET, _TASKS
from tests.test_instant import make


@pytest.mark.parametrize("said,when", [("wake me up at 6 am", "6 am"), ("wake me at 6:30 am", "6:30 am"),
                                       ("wake me up tomorrow at 7 am", "tomorrow at 7 am"),
                                       ("set an alarm for 6 am", "6 am"),
                                       ("wake me up in 8 hours", "in 8 hours"), ("wake me in 20 minutes", "in 20 minutes")])
def test_alarm(said: str, when: str) -> None:
    assert _ALARM_SET.match(said).group("when") == when


# no am or pm is a coin toss, and anything extra is the model's job
@pytest.mark.parametrize("said", ["wake me up at 6", "wake me up when sam gets here",
                                  "wake me up at 6 am with the lights"])
def test_not_an_alarm(said: str) -> None:
    assert not _ALARM_SET.match(said)


@pytest.mark.parametrize("said", ["read me my list", "show my list", "list my tasks", "read me my to-do list"])
def test_reads_list(said: str) -> None:
    assert _TASKS.match(said)


@pytest.mark.parametrize("said", ["read me my shopping list", "show my packing list"])
def test_other_lists_left_alone(said: str) -> None:
    assert not _TASKS.match(said)


async def test_wake_me_in_sets_it_that_far_out(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    assert await inst.answer("wake me up in 8 hours", person=True) == "Alarm set for 6:00 PM. Say undo to take it back."
    assert [r["text"] for r in reminders.list()] == ["Alarm"]
