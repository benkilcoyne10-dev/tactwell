"""Today's week strip gets all seven days of the calendar; the rest of the page still sees today and tomorrow."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic


async def test_the_week_list_is_seven_days_and_uncapped(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    day0 = clock.now().replace(hour=23, minute=0, second=0, microsecond=0)
    asked: list[timedelta] = []

    async def events(start: Any, end: Any) -> list[dict[str, Any]]:
        asked.append(end - start)
        return [{"id": f"e{d}-{n}", "title": f"thing{d}x{n} block{n}{d}", "location": "somewhere", "all_day": False,
                 "start": (day0 + timedelta(days=d, minutes=n)).isoformat(),
                 "end": (day0 + timedelta(days=d, minutes=n + 1)).isoformat()} for d in range(7) for n in range(3)]

    basil.google.events = events  # type: ignore[union-attr,method-assign]
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        cal = (await (await client.get("/api/today")).json())["calendar"]
        assert timedelta(days=7) in asked
        assert len(cal["week"]) == 21 and cal["week"][-1]["id"] == "e6-2"
        assert set(cal["week"][0]) == {"id", "title", "start", "end", "all_day"}
        assert [e["id"] for e in cal["events"]] == [f"e{d}-{n}" for d in range(2) for n in range(3)]
    finally:
        await client.close()
        await basil.stop()
