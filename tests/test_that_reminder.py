""""When is that reminder", for one just set, with no model call."""
from datetime import timedelta

from tests.test_instant import make


async def test_that_reminder(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)

    async def say(said: str, person: bool = True):  # type: ignore[no-untyped-def]
        return await inst.answer(said, person=person)

    assert await say("when is that reminder") is None  # none set: the model knows what "that" is
    await say("remind me to stretch in 20 minutes")
    assert await say("when's that reminder") == "Stretch, today at 10:20 AM."
    assert await say("when is that reminder", person=False) is None
    clock.freeze(clock.now() + timedelta(minutes=11))
    assert await say("when is that reminder") is None  # set too long ago to be "that" one
