""""My passport is in the desk drawer" is kept, and "cancel all my reminders" undoes in one go."""
from basil.app import BasilApp


async def test_said_both_ways(settings, fake_client):
    basil = BasilApp(settings, fake_client, background=False, mcp_config={})
    try:
        async def say(text):
            return (await basil.chat(text, session="zz-test-asks"))["text"]

        assert "passport is in the desk drawer" in await say("my passport is in the desk drawer")
        assert "desk drawer" in await say("where's my passport")
        await say("remind me in an hour to call mom")
        await say("remind me in two hours to water the plants")
        await say("wake me up at 7")
        assert (await say("cancel all my reminders")).startswith("Cancelled 2 reminders.")
        assert "7:00" in await say("do I have any alarms")
        assert "2 reminders are back on" in await say("undo that")
        assert not fake_client.stream_calls
    finally:
        basil.db.close()


def test_a_meeting_is_not_a_thing():
    from basil.cos.putaway import _IS
    assert _IS.match("the meeting is in the morning") is None
