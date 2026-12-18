"""'A half hour timer' and a bare 'any alarms?'."""
from basil.tools.reminders import parse_duration
from tests.test_instant import make


def test_half_hour_durations() -> None:
    for said in ("half hour", "a half hour", "half-hour", "a half-hour", "half an hour"):
        assert parse_duration(said) == 1800


async def test_half_hour_timer_and_any_alarms(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said in ("set a half hour timer", "set a timer for a half-hour", "half hour timer"):
        reply = await inst.answer(said, person=True)
        assert reply and "30 min" in reply, (said, reply)
    asked = await inst.answer("do i have any alarms", person=True)
    assert asked and await inst.answer("any alarms?", person=True) == asked
