""""What did I finish yesterday?", "what are you costing me?" and "how much time until Christmas" are code."""
from datetime import timedelta

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_said_to_basil(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    basil.board._time = basil.loops._time = lambda: clock.now().timestamp()

    async def ask(q: str) -> str:
        reply = await basil.chat(q, session="zz-test-done", source="voice")
        assert reply.get("protocol"), q
        return str(reply["text"])

    try:
        assert await ask("what did i finish yesterday") == "Nothing checked off yesterday."
        task = await basil.board.add("Call the bank")
        await basil.board.update(task["id"], state="done")
        assert "1 done today: Call the bank" in await ask("what did i finish today")
        assert "1 done this week: Call the bank" in await ask("how many tasks are done this week")
        assert await ask("what did i get done yesterday") == "Nothing checked off yesterday."
        clock.advance(timedelta(days=1))
        assert "1 done yesterday: Call the bank" in await ask("what did i finish yesterday")
        for q in ("how much have you cost me this month", "what are you costing me"):
            assert "$0.00 so far in" in await ask(q)
        assert "December 25" in await ask("how much time until christmas")
    finally:
        await basil.stop()
