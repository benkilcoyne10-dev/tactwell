""""What's due this week?" lists dated tasks and promises in code."""
from datetime import timedelta

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_said_to_basil(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def ask(q: str) -> str:
        reply = await basil.chat(q, session="zz-test-due", source="voice")
        assert reply.get("protocol"), q
        return str(reply["text"])

    try:
        assert await ask("what's due this week") == "Nothing on your tasks or promises is due this week."
        today = clock.now().date()  # a Thursday
        await basil.board.add("Finish essay", due=(today + timedelta(days=1)).isoformat())
        await basil.loops.add("Send the form", due=today.isoformat())
        await basil.board.add("Far off", due=(today + timedelta(days=7)).isoformat())
        assert await ask("what's due today") == "Due today: Send the form."
        assert await ask("is anything due tomorrow") == "Due tomorrow: Finish essay."
        assert await ask("what is due this week") == "Due this week: Send the form, Thursday; Finish essay, Friday."
    finally:
        await basil.stop()
