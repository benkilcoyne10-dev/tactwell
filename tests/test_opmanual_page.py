"""Basil → How I work: the HUD reads and edits the user's operating manual over /api/opmanual."""
from __future__ import annotations


async def test_the_endpoints(settings, clock):  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        res = await client.post("/api/opmanual", json={"section": "drains", "text": "back-to-back calls"})
        page = await res.json()
        drains = next(s for s in page["sections"] if s["key"] == "drains")
        assert res.status == 200 and drains["said"][0]["text"] == "back-to-back calls"
        assert (await (await client.get("/api/opmanual")).json())["count"] == 1
        assert (await client.post("/api/opmanual", json={"section": "nope", "text": "anything"})).status == 400
        assert (await client.post("/api/opmanual", json={"section": "drains", "text": ""})).status == 400
        line = drains["said"][0]["id"]
        assert (await (await client.delete(f"/api/opmanual/{line}")).json())["count"] == 0
        assert (await client.delete(f"/api/opmanual/{line}")).status == 404
    finally:
        await client.close()
        await basil.stop()
