""""do I need milk", "what am I out of" and "how many days until the end of the year", in code."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_need_milk_and_year_end(settings, clock):
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def say(text):
        r = await basil.chat(text, session="zz-test-need", source="voice")
        return (r.get("reply") or r.get("text")) if r.get("protocol") else None

    try:
        assert await say("do I need a visa") is None  # not on the list: the model's
        await say("add milk to my shopping list")
        assert await say("do I need milk") == "Yes, milk is on the list."
        assert "milk" in await say("what am I out of")
        assert "days left" in await say("how many days until the end of the year")
    finally:
        await basil.stop()
