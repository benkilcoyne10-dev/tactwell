""""What did I promise people" and "what's overdue" read the stored promises and dated tasks."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_promises_and_past_due(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        async def ask(q: str) -> str:
            reply = await basil.chat(q, session="zz-test-promises", source="voice")
            assert reply.get("protocol"), q
            return reply["text"]

        assert await ask("what did I promise people?") == "No open promises on your list."
        assert await ask("what's overdue") == "Nothing on your tasks or promises is past its date."
        await basil.instant.loops.add("Send Sam the plan", "Sam", "i_owe", "2020-03-05")
        await basil.instant.loops.add("Refund", "Jo", "owed_to_me")
        assert await ask("what have I promised") == "Send Sam the plan, due March 5."
        assert await ask("anything overdue?") == "Send Sam the plan, was due March 5."
    finally:
        await basil.stop()
