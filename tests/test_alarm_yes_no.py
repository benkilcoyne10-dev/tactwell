"""'Is my alarm on', 'is there a timer running'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said", ["is my alarm on", "is my alarm set", "did I set an alarm", "is there an alarm set"])
async def test_alarm(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == "No alarms set."
    await inst.answer("set an alarm for 6 am", person=True)
    assert "6:00 AM" in await inst.answer(said, person=True)


@pytest.mark.parametrize("said", ["is there a timer running", "is my timer still going", "did I set a timer"])
async def test_timer(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == "No timers running."
    await inst.answer("set a timer for 10 minutes", person=True)
    assert "10 minutes" in await inst.answer(said, person=True)


@pytest.mark.parametrize("said", ["is the house alarm on", "is the alarm set", "did I set the alarm"])
async def test_house_alarm_goes_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
