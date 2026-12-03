"""Basil's journal page: every kept entry, newest first. No model call."""
from __future__ import annotations

from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.memory.curiosity import JOURNAL_KEY
from basil.server import create_app
from tests.conftest import FakeAnthropic


async def test_journal_route_lists_newest_first(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        async with TestClient(TestServer(create_app(basil))) as client:
            assert (await (await client.get("/api/mind/journal")).json()) == {"entries": []}
            basil.curiosity._store(JOURNAL_KEY, [{"date": f"2026-11-{d:02d}", "text": str(d)} for d in range(1, 9)])
            entries = (await (await client.get("/api/mind/journal")).json())["entries"]
            assert len(entries) == 8 and entries[0]["date"] == "2026-11-08"  # all of them, not the card's last five
    finally:
        await basil.stop()
