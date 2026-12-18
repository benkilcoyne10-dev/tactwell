"""'Push my last reminder back an hour' and more lift wordings, in code."""
from basil.integrations.fitlog import LAST_LIFT
from tests.test_last_reminder_and_task import make


async def test_shift_the_newest_reminder(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    assert await inst.answer("push my last reminder back an hour", person=True) is None
    assert await inst.answer("remind me to stretch in 1 hour", person=True)  # due 11 AM
    assert "12" in await inst.answer("push my last reminder back an hour", person=True)
    assert "12:30" in await inst.answer("delay the latest reminder by 30 minutes", person=True)
    assert "tomorrow" in await inst.answer("postpone my last reminder by 1 day", person=True)


def test_lift_wordings() -> None:
    assert LAST_LIFT.fullmatch("what did I squat last")["b"] == "squat"
    assert LAST_LIFT.fullmatch("when did i last bench?")["c"] == "bench"
