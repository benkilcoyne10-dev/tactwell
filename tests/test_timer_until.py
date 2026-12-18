"""'How long until my timer goes off' is answered from the running timer, with no model call."""
from tests.test_instant import make


async def test_how_long_until_the_timer_goes_off(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)

    async def say(said: str) -> str:
        return str(await inst.answer(said, person=True))

    await say("set a pasta timer for 9 minutes")
    for said in ("how long until my timer goes off", "how long till the timer is done",
                 "how long until my pasta timer finishes", "when does my timer go off",
                 "what time will the timer be done", "when is my next timer"):
        assert "Pasta timer: 9 minutes left, done at" in await say(said), said
