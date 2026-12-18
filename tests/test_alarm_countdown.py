"""'How long until my alarm', 'cancel my 6 am alarm'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said", ["how long until my alarm", "how long till my alarm goes off",
                                  "how much time do I have before my alarm"])
async def test_how_long(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # 10:00 AM
    assert await inst.answer(said, person=True) == "No alarms set."
    await inst.answer("set an alarm for 2:15 pm", person=True)
    assert await inst.answer(said, person=True) == "Your alarm goes off in 4 hours 15 minutes, at 2:15 PM."


async def test_cancel_the_one_named(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    await inst.answer("set an alarm for 6 am", person=True)
    await inst.answer("set an alarm for 7:30 am", person=True)
    assert await inst.answer("cancel my 8 am alarm", person=True) is None  # no such alarm: the model asks
    assert await inst.answer("turn off the 6 am alarm", person=True) == "Alarm cancelled."
    assert await inst.answer("when is my alarm", person=True) == "Alarm: 7:30 AM tomorrow."
