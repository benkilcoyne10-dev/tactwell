"""Other ways to ask the time, what's left today and when a reminder is, with no model call."""
from tests.test_instant import make


async def test_time_and_reminder_wording(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)

    async def say(said: str) -> str:
        return str(await inst.answer(said, person=True))

    assert (await say("what's the time now")).startswith("It's ")
    assert await inst.answer("when do i need to call Nia", person=True) is None  # no such reminder
    await say("remind me to call Nia in 1 hour")
    for said in ("when do i need to call Nia", "what time do i have to call Nia",
                 "what reminders do i have left today"):
        assert "call nia" in (await say(said)).lower(), said
