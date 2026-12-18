""""Change the timer to 10 minutes": the running timer has that long left, with no model call."""
from tests.test_instant import make


async def test_change_the_running_timer(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    assert await inst.answer("change the timer to 10 minutes", person=True) is None  # none running: the model's
    await inst.answer("set a pasta timer for 3 minutes", person=True)
    assert await inst.answer("change the timer to 10 minutes", person=True) == "Changed. Pasta timer: 10 minutes left."
    assert await inst.answer("make the pasta timer 2 minutes", person=True) == "Changed. Pasta timer: 2 minutes left."
    assert await inst.answer("change the egg timer to 5 minutes", person=True) is None  # no such timer
    assert await inst.answer("make the timer 10 minutes longer", person=True) is None
    assert len(reminders.list()) == 1  # changed in place, never a second timer
    await inst.answer("pause the timer", person=True)
    assert await inst.answer("reset the timer to 90 seconds", person=True) \
        == "Changed. Pasta timer: paused, 1 minute 30 seconds left."
