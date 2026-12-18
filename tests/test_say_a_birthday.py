""""Sam's birthday is March 3" is saved in code, never over a date already there."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_say_a_birthday(settings, clock):
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def say(text):
        r = await basil.chat(text, session="zz-test-bday", source="voice")
        return (r.get("reply") or r.get("text")) if r.get("protocol") else None

    try:
        assert await say("my mom's birthday is June 4th") == "Saved: Pat's birthday is June 4."
        assert basil.people.get("mom")["birthday"] == "06-04"
        assert "June 4" in await say("when is my mom's birthday")
        assert await say("my mom's birthday is July 9") is None  # a change is the model's
        assert await say("Zed's birthday is May 1") is None  # not on the list
        assert await say("Nia's birthday is next week") is None
        assert await say("Nia's birthday is February 30") is None
        assert (await say("Sam's birthday is March 3")).startswith("Saved")
        assert (await say("undo that")).startswith("Done. I took back the birthday for Sam")
        assert basil.people.get("Sam")["birthday"] == ""
        assert basil.people.get("mom")["birthday"] == "06-04"
    finally:
        await basil.stop()
