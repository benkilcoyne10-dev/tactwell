"""A HUD card that crashed: one clean ERROR line in Basil's log, and never a flood."""
from __future__ import annotations

import logging


async def test_card_errors_are_logged_and_capped(settings, clock, caplog) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        with caplog.at_level(logging.ERROR):
            r = await client.post("/api/errors/client", json={"card": "Travel<Card>", "message": "TypeError: x\nat y"})
            assert r.status == 200 and (await r.json())["logged"] is True
        assert any("HUD card TravelCard failed: TypeError: x at y" in rec.getMessage() for rec in caplog.records)
        for _ in range(25):
            r = await client.post("/api/errors/client", json={"card": "Loop", "message": "again"})
        assert (await r.json()) == {"logged": False, "reason": "too many just now"}  # capped at 20 a minute
    finally:
        await client.close()
        await basil.stop()
