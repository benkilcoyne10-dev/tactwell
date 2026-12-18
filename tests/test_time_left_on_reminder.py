""" "How long until I call Nia" says the time left on the one matching reminder, with no model call."""
from tests.test_instant import make


async def test_time_left_on_a_reminder(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)

    async def say(said: str):  # type: ignore[no-untyped-def]
        return await inst.answer(said, person=True)

    assert await say("how long until I call Nia") is None  # no such reminder
    await say("remind me to call Nia at 5 pm")  # it is 10:00 AM
    for said in ("how long until I call Nia", "how long till I need to call Nia",
                 "how much time until my Nia reminder"):
        assert await say(said) == "7 hours until Call Nia, at 5:00 PM.", said
    assert await say("how long until I call the dentist") is None
    await say("remind me on Friday at noon to water the plants")
    assert "tomorrow" in (await say("how long until I water the plants") or "")  # over a day: the day, not hours
