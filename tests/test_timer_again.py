"""The same timer again, and how long the last one was, with no model call."""
from tests.test_instant import make


async def test_same_timer_again_and_its_length(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)

    async def say(said: str) -> str:
        return str(await inst.answer(said, person=True))

    assert "No earlier timer" in await say("set the same timer again")
    assert "No timer has been set" in await say("how long was that timer for")
    await say("set a pasta timer for 9 minutes")
    await say("add 2 minutes to the timer")
    assert "Pasta timer was set for 9 minutes" in await say("how long was that timer for")
    await say("cancel the timer")
    assert "Pasta timer: 9 minutes" in await say("set the same timer again")
    assert [r["text"] for r in reminders.list()] == ["Pasta timer"]
