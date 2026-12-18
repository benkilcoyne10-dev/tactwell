"""Asked for the clock time a timer or alarm goes off, Basil answers in code."""
from tests.test_instant import make


async def test_when_the_timer_and_the_alarm_go_off(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("when does my timer go off?", True) == "No timers running."
    await inst.answer("set a timer for 10 minutes", True)
    assert ", done at " in await inst.answer("what time will the timer finish?", True)
    assert ", done at " not in await inst.answer("how long is left on the timer?", True)
    await inst.answer("set an alarm for 6 am", True)
    for q in ("when is my next alarm?", "what time does my alarm go off?"):
        assert "6:00 AM" in await inst.answer(q, True)
