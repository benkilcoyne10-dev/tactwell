"""Moving a reminder earlier or later by an amount, by name or "my last reminder", with no model call."""
from tests.test_instant import make


async def test_shift_by_name_and_earlier(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)

    async def say(said: str):  # type: ignore[no-untyped-def]
        return await inst.answer(said, person=True)

    await say("remind me to call Nia at 5 pm")
    for said, at in (("push the Nia reminder back 30 minutes", "5:30 PM"),
                     ("move the Nia reminder up an hour", "4:30 PM"),
                     ("make my last reminder 15 minutes earlier", "4:15 PM"),
                     ("delay the reminder to call Nia by 1 hour", "5:15 PM"),
                     ("move my Nia reminder back 15 minutes", "5:30 PM"),
                     ("push up the Nia reminder by 30 minutes", "5:00 PM"),
                     ("push my last reminder back an hour", "6:00 PM")):
        assert at in (await say(said) or ""), said
    for said in ("move the Nia reminder an hour",  # which way?
                 "make the Nia reminder 15 minutes",
                 "move the Nia reminder up 9 hours",  # already past
                 "push the dentist reminder back an hour",  # no such reminder
                 "delay the Nia reminder an hour earlier"):
        assert await say(said) is None, said
    assert await inst.answer("push the Nia reminder back an hour", person=False) is None
