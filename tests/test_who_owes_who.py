"""Money between the user and people they name, reminders this week, and days left in the week."""
from basil.cos.braindump import BrainDump
from basil.db import Database
from tests.conftest import Clock


async def test_who_owes_who(tmp_path):
    db = Database(tmp_path / "b.db")
    brain = BrainDump(db, Clock("America/Chicago"))

    async def alone() -> bool:
        return True

    brain.private = alone

    async def say(text):
        out = await brain.instant(text, True)
        return out[0] if out else None

    for talk in ("how much do I owe Sam", "Sam paid me back", "I owe Sam a call", "I owe him 20 dollars"):
        assert await say(talk) is None, talk
    assert await say("I owe Sam 20 dollars") == "Noted. You owe Sam $20."
    assert await say("I owe Sam $5.50 for lunch") == "Noted. You owe Sam $25.50."
    assert await say("my brother owes me 40") == "Noted. Your brother owes you $40."
    assert await say("how much do I owe Sam?") == "You owe Sam $25.50."
    assert await say("who owes me money") == "Your brother owes you $40."
    assert await say("who do I owe") == "You owe Sam $25.50."
    assert await say("Sam paid me back") is None  # the other way round
    assert await say("I paid Sam back") == "Good, you and Sam are even."
    brain.private = None
    assert "just you" in await say("who owes me")
    db.close()


async def test_this_week(settings, fake_client):
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        said = (await app.chat("how many days left this week", session="zz-test-week"))["text"]
        assert "week" in said
        assert (await app.chat("what reminders do I have this week", session="zz-test-week"))["text"] \
            == "No reminders this week."
        await app.chat("remind me in 1 minute to stretch", session="zz-test-week")
        assert "stretch" in (await app.chat("what reminders do I have this week",
                                            session="zz-test-week"))["text"].lower()
        assert not fake_client.stream_calls
    finally:
        app.db.close()


async def test_the_list_next_and_notes(settings, fake_client):
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-list"))["text"]

        await say("add milk to the shopping list")
        assert "milk" in (await say("what's on the list")).lower()
        await say("add buy stamps to my tasks")
        assert "stamps" in (await say("what should I do next")).lower()
        await say("note that the shed key is on the hook")
        assert await say("do I have any notes about the shed")
        assert not fake_client.stream_calls
    finally:
        app.db.close()


async def test_weekend_reminders(settings, fake_client):
    from datetime import datetime

    from basil.app import BasilApp
    from basil.tools.reminders import next_repeat

    saturday = datetime(2026, 12, 19, 9)
    assert next_repeat(saturday, "weekends").day == 20
    assert next_repeat(saturday.replace(day=20), "weekends").day == 26
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        for ask in ("remind me every weekend at 9 am to water the plants",
                    "remind me on weekends to stretch at 8 am"):
            assert "every weekend day" in (await app.chat(ask, session="zz-test-we"))["text"]
        rows = app.reminders.list()
        assert [r["repeat"] for r in rows] == ["weekends", "weekends"]
        assert all(datetime.fromtimestamp(r["due_at"], app.clock.now().tzinfo).weekday() >= 5 for r in rows)
        assert not fake_client.stream_calls
    finally:
        app.db.close()
