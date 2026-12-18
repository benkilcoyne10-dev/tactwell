""""Remind me to change the furnace filter in three months" is set in code."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_said_to_basil(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        for q in ("remind me to change the furnace filter in three months", "remind me in a month to check the roof"):
            reply = await basil.chat(q, session="zz-test-months", source="voice")
            assert reply.get("protocol") and "I'll remind you" in reply["text"], reply["text"]
    finally:
        await basil.stop()
