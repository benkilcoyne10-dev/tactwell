""""What's my next task?" names the soonest dated task, no model."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_said_to_basil(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def ask() -> str:
        reply = await basil.chat("what's my next task", session="zz-test-nt", source="voice")
        assert reply.get("protocol"), reply
        return reply["text"]

    try:
        assert await ask() == "No open tasks."
        await basil.board.add("Sweep the garage")
        assert await ask() == "Sweep the garage."
        await basil.board.add("File the form", due="2026-12-04")
        await basil.board.add("Renew the card", due="2026-12-01")
        assert await ask() == "Renew the card, due Tuesday, December 1."
    finally:
        await basil.stop()
