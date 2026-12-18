"""Short follow-ups about the reminder, alarm, timer and focus block just set."""
from datetime import datetime
from zoneinfo import ZoneInfo

from basil.app import BasilApp


async def test_everyday_follow_ups(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    app.clock.freeze(datetime(2026, 12, 15, 14, 0, tzinfo=ZoneInfo("America/Chicago")))  # 6:30 AM is ahead
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-follow"))["text"]

        await say("set a 10 minute timer")
        assert "left" in await say("how much is left")
        await say("cancel the timer")
        await say("wake me up at 7")
        assert "6:30 AM" in await say("change my alarm to 6:30")
        await say("start a 25 minute focus session")
        assert app.focus.status()["active"]
        assert not fake_client.stream_calls
        await say("how much is left")  # no timer running: the model's
        assert fake_client.stream_calls
    finally:
        app.db.close()


def test_more_chores():
    from basil.cos.braindump import CHORE_LAST, CHORE_SAID

    for base, past in (("change the oil", "changed the oil"), ("change the air filter", "changed the air filter"),
                       ("clean the gutters", "cleaned the gutters")):
        assert CHORE_SAID.fullmatch(f"I {past} today")
        assert CHORE_LAST.fullmatch(f"when did I last {base}?")


async def test_push_a_task(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-push"))["text"]

        await say("new task wash the truck")
        assert await say("push wash the truck to tomorrow") == "Wash the truck is now due tomorrow."
        assert app.board.list()[0]["due"]
        await say("undo that")
        assert not app.board.list()[0]["due"]
        assert not fake_client.stream_calls
        await say("move truck to friday")  # not the whole title: the model's
        assert fake_client.stream_calls
    finally:
        app.db.close()


async def test_that_and_it(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-that"))["text"]

        await say("set a 10 minute timer")
        assert (await say("pause it")).startswith("Paused")
        assert (await say("resume it")).startswith("Resumed")
        await say("remind me to call mom at 5 pm")
        due = max(app.reminders.list(), key=lambda r: r["id"])["due_at"]  # [-1] is the timer near 5 pm
        await say("push that back an hour")
        assert max(app.reminders.list(), key=lambda r: r["id"])["due_at"] == due + 3600
        assert not fake_client.stream_calls
        await say("set a 5 minute timer")  # the timer is now the newer "that": the model's
        await say("push that back an hour")
        assert fake_client.stream_calls
    finally:
        app.db.close()
