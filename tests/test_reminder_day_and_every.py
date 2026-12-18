""""Friday at 5 pm" is Friday, and "every Monday at 8" is never saved as a one-off."""
from basil.app import BasilApp


async def test_day_and_every(settings, clock, fake_client):
    basil = BasilApp(settings, fake_client, clock=clock, background=False, mcp_config={})
    try:
        async def say(text):
            return (await basil.chat(text, session="zz-test-asks"))["text"]

        # the frozen clock is Thursday 10 AM
        reply = await say("remind me to return the ladder Friday at 5 pm")
        assert ("Friday" in reply or "tomorrow" in reply) and reply.endswith("Return the ladder."), reply
        reply = await say("remind me to call mom on Saturday at noon")
        assert "Saturday" in reply and reply.endswith("Call mom."), reply
        before = len(basil.reminders.list())
        await say("remind me to take out the bins every Monday at 8")
        assert len(basil.reminders.list()) == before and fake_client.stream_calls
    finally:
        basil.db.close()
