"""The stopwatch runs in code, so it works with no model and no internet."""
from datetime import timedelta

from tests.test_instant import make


async def test_stopwatch(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, _, _, _ = make(db, clock)
    assert await inst.answer("stop the stopwatch", True) == "No stopwatch running."
    assert await inst.answer("start a stopwatch", person=False) is None
    assert await inst.answer("start a stopwatch", True) == "Stopwatch started."
    clock.advance(timedelta(seconds=95))
    assert await inst.answer("how long on the stopwatch", True) == "1 minute 35 seconds on the stopwatch."
    assert await inst.answer("stop the stopwatch", True) == "Stopped at 1 minute 35 seconds."
    assert await inst.answer("check the stopwatch", True) == "No stopwatch running."
