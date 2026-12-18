"""'Cancel all my alarms'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said", ["cancel all alarms", "cancel all my alarms", "delete all of my alarms",
                                  "turn off all the alarms", "cancel my alarms", "turn off the alarms"])
async def test_all(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, _, _, undo = make(db, clock)
    await inst.answer("set an alarm for 6 am", person=True)
    await inst.answer("set an alarm for 7 am", person=True)
    await inst.answer("remind me in 2 hours to stretch", person=True)
    assert await inst.answer(said, person=True) == "Cancelled 2 alarms."
    assert await inst.answer("when is my alarm", person=True) == "No alarms set."
    assert "Stretch" in await inst.answer("what are my reminders", person=True)
    assert [k for k, _ in undo.records].count("reminder_restore") == 2


async def test_plain_cancel_still_asks_when_two(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    await inst.answer("set an alarm for 6 am", person=True)
    await inst.answer("set an alarm for 7 am", person=True)
    assert await inst.answer("cancel my alarm", person=True) is None
