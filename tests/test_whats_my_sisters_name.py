""""what's my sister's name" is answered from the saved people, in code."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_whats_my_sisters_name(settings, clock):
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def say(text):
        r = await basil.chat(text, session="zz-test-rel", source="voice")
        return (r.get("reply") or r.get("text")) if r.get("protocol") else None

    try:
        assert await say("what's my sister's name") == "Your sister is Nia."
        assert await say("what is my mom's name?") == "Your mom is Pat."
        assert await say("what's my dentist's name") is None
    finally:
        await basil.stop()
