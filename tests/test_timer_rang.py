""""Did my timer go off?": from the timer that last fired, with no model call."""
from datetime import timedelta

from tests.test_instant import make


async def test_did_my_timer_go_off(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    ask = "did my timer go off"
    assert await inst.answer(ask, person=True) == "No timer has gone off in the last day."
    await inst.answer("set a pasta timer for 3 minutes", person=True)
    assert (await inst.answer(ask, person=True)).startswith("Not yet. ")
    start = clock.now()
    clock.freeze(start + timedelta(minutes=3))
    await reminders.check_due()
    clock.freeze(start + timedelta(minutes=8))
    assert await inst.answer("has the pasta timer gone off yet", person=True) \
        == "Yes. Pasta timer went off 5 minutes ago, at 10:03 AM."
    assert await inst.answer("is the egg timer done", person=True) is None  # never set: the model's
    await inst.answer("set a timer for 1 minute", person=True)
    clock.freeze(start + timedelta(hours=1))  # Basil was off when it was due
    await reminders.check_due()
    assert "didn't ring" in await inst.answer(ask, person=True)
