"""Other ways of setting, asking about, stopping and stretching a timer."""
import pytest

from basil.cos.instant import _TIMER_ADD, _TIMER_CANCEL, _TIMER_LEFT, _TIMER_SET
from tests.test_instant import make
from basil.tools.reminders import parse_duration


@pytest.mark.parametrize("said", [
    "set a timer for about 10 minutes",
    "set the timer to 10 minutes",
    "give me a 10 minute timer",
    "start a 10 minute countdown",
    "timer for about 10 minutes",
])
def test_set(said: str) -> None:
    match = next(m for rx in _TIMER_SET if (m := rx.match(said)))
    assert parse_duration(match.group("dur").replace("-", " ")) == 600


@pytest.mark.parametrize("rx,said", [
    (_TIMER_LEFT, "how much longer on the timer"),
    (_TIMER_LEFT, "what's the time left on my timer"),
    (_TIMER_CANCEL, "turn off the timer"),
    (_TIMER_CANCEL, "end the timer"),
    (_TIMER_ADD, "add another 5 minutes to the timer"),
    (_TIMER_ADD, "give me 5 more minutes on the timer"),
])
def test_heard(rx, said: str) -> None:
    assert rx.match(said)


@pytest.mark.parametrize("said", ["turn off the lights", "end the meeting", "give me 5 minutes"])
def test_not_a_timer(said: str) -> None:
    assert not any(rx.match(said) for rx in (_TIMER_CANCEL, _TIMER_ADD, *_TIMER_SET))


async def test_plural_cancels_every_matching_timer(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    for said in ("set a pasta timer for 5 minutes", "set a pasta timer for 9 minutes",
                 "set an egg timer for 3 minutes"):
        await inst.answer(said, person=True)
    assert await inst.answer("cancel the pasta timers", person=True) == "Cancelled 2 timers. 1 still running."
    await inst.answer("set a timer for 5 minutes", person=True)
    assert await inst.answer("cancel my timers", person=True) == "Cancelled 2 timers."
    assert not inst._timers()


@pytest.mark.parametrize("said, length", [("set a timer for two and a half minutes", "2 minutes 30 seconds"),
                                          ("set a two and a half hour timer", "2 hours 30 minutes")])
async def test_spoken_and_a_half(db, clock, said: str, length: str) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert (await inst.answer(said, person=True)).startswith(f"Timer: {length},")
    assert await inst.answer("delete my timer", person=True) == "Cancelled Timer."

async def test_take_time_off(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    await inst.answer("set a timer for 10 minutes", person=True)
    assert await inst.answer("take 2 minutes off the timer", person=True) == "Took off 2 minutes. Timer: 8 minutes left."
    said = await inst.answer("knock 8 minutes off my timer", person=True)
    assert said == "Timer only has 8 minutes left, so I left it alone."
    await inst.answer("pause the timer", person=True)
    said = await inst.answer("shave thirty seconds off the timer", person=True)
    assert said == "Took off 30 seconds. Timer: paused, 7 minutes 30 seconds left."
