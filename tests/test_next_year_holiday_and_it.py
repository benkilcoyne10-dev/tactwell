""""... July 4th next year", "remind me Christmas Eve to ...", and "add 5 minutes to it" with a timer running."""
from datetime import datetime

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_next_year_holiday_and_it(settings, clock):
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def say(text):
        r = await basil.chat(text, session="zz-test-it", source="voice")
        return (r.get("reply") or r.get("text")) if r.get("protocol") else None

    try:
        year = clock.now().year
        assert f", {year + 1} is a" in await say("what day of the week is July 4th next year")

        assert await say("add 5 minutes to it") is None  # no timer: could be anything
        assert await say("take 2 minutes off it") is None
        await say("set a timer for 10 minutes")
        assert await say("add 5 minutes to it") is not None
        assert await say("take 2 minutes off that") is not None
        assert "13 minutes" in await say("how long is left on the timer")

        assert "Call mom" in await say("remind me on Christmas Eve to call mom")
        assert "Get ice" in await say("remind me New Year's Eve at 5 pm to get ice")
        due = {r["text"]: datetime.fromtimestamp(r["due_at"], clock.now().tzinfo).isoformat() for r in basil.db.query("SELECT text, due_at FROM reminders WHERE text IN ('Call mom', 'Get ice')")}
        assert "-12-24T" in due["Call mom"] and "-12-31T17:00" in due["Get ice"]
    finally:
        await basil.stop()
