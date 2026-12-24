"""Everyday wordings that must be answered without the paid model."""
from basil.app import BasilApp


async def test_probe_wordings(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-words"))["text"]

        await say("add eggs and milk to my shopping list")
        assert await say("is there milk on the list") == "Yes, milk is on the list."
        assert await say("take eggs off") == "Took off eggs."
        assert await say("what do I need to buy") == "On the list: milk."
        friday = await say("what tasks are due Friday")
        assert friday.endswith("due Friday.")
        assert "due today" in await say("what's left to do today")
        assert "due tomorrow" in await say("what's on my list for tomorrow")
        month = f"{app.clock.now():%B}"
        assert f"left in {month}" in await say(f"how many days left in {month}")
        assert "until" in await say("how much time is left in the day")
        assert not fake_client.stream_calls
        await say("take the trash off")  # not on the list: the model's
        assert fake_client.stream_calls
    finally:
        app.db.close()


async def test_reminder_wordings(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    app.clock.freeze(app.clock.now().replace(hour=10, minute=0))  # "in 2 hours" stays today
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-rem-words"))["text"]

        await say("remind me tomorrow to call the landlord")
        await say("remind me in 2 hours to call mom")
        assert "Call mom" in await say("did you set the reminder to call mom")
        assert "Call mom" in await say("what's left on my reminders today")
        assert not fake_client.stream_calls
    finally:
        app.db.close()


async def test_named_lists(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-lists"))["text"]

        assert await say("make a list called packing") == "Made your packing list."
        assert await say("make a camping list") == "Made your camping list."
        assert await say("add socks and a charger to the packing list") == "Added socks and a charger to your packing list."
        assert await say("what's on my packing list") == "On your packing list: socks and a charger."
        assert await say("is socks on the packing list") == "Yes, socks: on your packing list."
        assert await say("take socks off the packing list") == "Took socks off your packing list."
        assert "packing" in await say("what lists do I have")
        assert "Say undo" in await say("delete the camping list")
        await say("undo that")
        assert app.named_lists.all() == {"packing": ["a charger"], "camping": []}
        assert "Cleared" in await say("clear the packing list")
        await say("add eggs to my shopping list")  # still the shopping list's
        assert app.shopping.items() == ["eggs"] and "shopping" not in app.named_lists.all()
        assert not fake_client.stream_calls
        await say("add tent to the fishing list")  # no such list: the model's
        assert fake_client.stream_calls
    finally:
        app.db.close()


async def test_top_task_and_forget_parking(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-park"))["text"]

        await say("add a task to renew the car registration")
        assert await say("what's my top task") == await say("what's my next task")
        await say("I parked on level 3")
        assert await say("forget where I parked") == "Forgot where you parked."
        assert not fake_client.stream_calls
        await say("undo that")
        assert "level 3" in await say("where did I park")
    finally:
        app.db.close()


async def test_named_list_questions(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-listq"))["text"]

        await say("make a list called packing")
        assert await say("is my packing list empty") == "Yes, your packing list is empty."
        await say("add socks and charger to the packing list")
        assert await say("how many things are on my packing list") == "2 things on your packing list."
        assert await say("what's the last thing on my packing list") == "The last thing on your packing list is charger."
        assert "socks" in await say("what's left on my packing list")
        assert await say("is my packing list empty") == "No, your packing list has 2 on it."
        assert await say("remove everything from my packing list") == "Cleared your packing list. Say undo to bring it back."
        assert not fake_client.stream_calls
    finally:
        app.db.close()


async def test_reminder_questions(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-remindq"))["text"]

        await say("remind me to call mom in 2 hours")
        assert await say("how long until the reminder to call mom") == await say("how long until I call mom")
        assert await say("what did I ask you to remind me about") == await say("what are my reminders")
        assert not fake_client.stream_calls
    finally:
        app.db.close()


async def test_tasks_by_name(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-task-names"))["text"]

        for title in ("call the bank", "work on taxes", "wash the truck", "mail the forms"):
            await say(f"add a task to {title}")
        assert await say("when is the bank task due") == "Call the bank has no due date."
        assert "now due" in await say("move the bank task to tomorrow")
        assert "is due" in await say("when is the bank task due")
        assert "now due" in await say("push the truck task to next week")
        assert await say("I called the bank") == "Marked done: Call the bank."
        assert await say("I finished washing the truck") == "Marked done: Wash the truck."
        assert await say("delete the forms task") == "Took off your list: Mail the forms."
        assert not fake_client.stream_calls
        await say("I'm done with work")  # part of a title, no "task" said: the model's
        assert fake_client.stream_calls
        assert [r["title"] for r in app.board.list()] == ["Work on taxes"]
    finally:
        app.db.close()


async def test_list_rename(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-rename"))["text"]

        await say("make a list called packing")
        await say("add socks to the packing list")
        assert await say("rename the packing list to travel") == "Renamed your packing list to travel."
        assert app.named_lists.all() == {"travel": ["socks"]}
        await say("undo that")
        assert app.named_lists.all() == {"packing": ["socks"]}
        assert not fake_client.stream_calls
    finally:
        app.db.close()


async def test_countdown_tip_battery_and_stopwatch_undo(settings, fake_client, monkeypatch):
    monkeypatch.setattr("basil.cos.instant.system_status", lambda n: {"battery": {"percent": 82, "plugged_in": True}})
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-countdown"))["text"]

        assert await say("what's my battery at") == "This PC's battery is at 82%, plugged in."
        assert "$54.00 total" in await say("add a 20 percent tip to 45 dollars")
        await say("count down from 10 minutes")
        assert "10 minutes" in await say("how long is left on the timer")
        await say("start a stopwatch")
        await say("stop the stopwatch")
        assert "took back" in await say("undo")
        assert "on the stopwatch" in await say("check the stopwatch")
        assert not fake_client.stream_calls
    finally:
        app.db.close()


async def test_said_about_and_that_reminder(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-said"))["text"]

        await say("I put the passport in the desk drawer")
        assert "desk drawer" in await say("what did I say about the passport")
        assert await say("forget where the passport is") == "Forgot where the passport is. Say undo to keep it."
        await say("undo that")
        assert "desk drawer" in await say("where's my passport")
        await say("note that the car needs an oil change")
        assert "oil change" in await say("find my note about oil")
        await say("remind me to stretch at 8 pm")
        assert "9:00 PM" in await say("move that reminder to 9 pm")
        assert not fake_client.stream_calls
        await say("forget where the boat is")  # never put away: the model's
        assert fake_client.stream_calls
    finally:
        app.db.close()


async def test_make_task_due(settings, fake_client):
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        async def say(text):
            return (await app.chat(text, session="zz-test-due"))["text"]

        await say("add call the credit union to my tasks")
        assert "Call the credit union" in await say("make the call the credit union task due monday")
        assert "Call the credit union" in await say("when is the call the credit union task due")
        assert not fake_client.stream_calls
    finally:
        app.db.close()
