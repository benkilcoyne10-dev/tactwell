""""What time is my reminder" is answered in code when exactly one is set."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_my_only_reminder(settings, clock):
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def say(text):
        r = await basil.chat(text, session="zz-test-only", source="voice")
        return (r.get("reply") or r.get("text")) if r.get("protocol") else None

    try:
        await say("remind me to call the plumber at 8 pm")
        assert await say("what time is my reminder") == "Call the plumber: today at 8:00 PM."
        assert await say("when's the reminder?") == "Call the plumber: today at 8:00 PM."
        await say("remind me to take out the trash at 9 pm")
        assert await say("what time is my reminder") is None  # two are set: the model asks which
    finally:
        await basil.stop()
