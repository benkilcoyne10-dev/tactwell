"""Today's notes and 'add 90 days to today' are answered in code."""
from datetime import timedelta

from basil.app import BasilApp
from basil.cos.braindump import BrainDump
from basil.cos.instant import _ADD_TO_TODAY


async def test_notes_today(db, clock) -> None:  # type: ignore[no-untyped-def]
    dump = BrainDump(db, clock)

    async def private() -> bool:
        return True

    dump.private = private

    async def say(text: str) -> str:
        out = await dump.instant(text, True)
        assert out
        return out[0]

    assert await say("how many notes did I take today") == "No notes today."
    assert await say("note that the furnace filter is 16 by 25") == "Noted."
    assert await say("how many notes did I take today?") == "1 note today."
    assert await say("read my notes from today") == "The furnace filter is 16 by 25."
    clock.advance(timedelta(days=1))
    assert await say("read me today's notes") == "No notes today."


def test_add_days_wording() -> None:
    for said in ("add 90 days to today", "today plus 3 weeks"):
        assert _ADD_TO_TODAY.match(said)
    for said in ("add 90 days", "add milk to today"):
        assert not _ADD_TO_TODAY.match(said)


async def test_yesterdays_notes_and_did_you_back_up(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    app.clock.freeze(app.clock.now().replace(hour=10, minute=0))
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-yday"))["text"]

        await say("note that the gate code sticks")
        app.clock.advance(timedelta(days=1))
        assert await say("what did I note yesterday") == "The gate code sticks."
        assert await say("how many notes did I take yesterday") == "1 note yesterday."
        assert await say("what did I note today") == "No notes today."
        assert "backup" in await say("did you back up last night")
        assert not fake_client.stream_calls
    finally:
        app.db.close()
