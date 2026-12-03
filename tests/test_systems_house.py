"""Systems says so when a live house can't be read."""
from __future__ import annotations

from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic


async def test_an_unreadable_live_house_is_not_ok(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            async def house() -> dict:
                subs = (await (await client.get("/api/vitals")).json())["subsystems"]
                return next(s for s in subs if s["name"] == "House")

            assert (await house())["ok"]
            app.hardware.mode = "live"

            async def gone() -> dict:
                return {"connected": False, "note": "Home Assistant isn't answering"}

            app.hardware.home.get_state = gone
            row = await house()
            assert row["ok"] is False and "answering" in row["error"]
    finally:
        await app.stop()
