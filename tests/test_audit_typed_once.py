"""Audit of Nov 30, R11: a typed message a screen sends twice runs once; a failed one can be sent again."""
from __future__ import annotations

from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic


async def test_the_same_message_id_runs_once_over_both_ways(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    ran: list[str] = []

    async def chat(text: str, **kw):  # type: ignore[no-untyped-def]
        ran.append(text)
        if text == "boom" and ran.count("boom") == 1:
            raise RuntimeError("the model was unreachable")
        return {"text": "ok"}

    basil.chat = chat  # type: ignore[method-assign]
    async with TestClient(TestServer(create_app(basil))) as client:
        for _ in range(2):
            assert (await client.post("/api/chat", json={"text": "lights off", "id": "q1"})).status == 200
        ws = await client.ws_connect("/ws")
        await ws.send_json({"type": "chat", "text": "lights off", "id": "q1"})
        await ws.send_json({"type": "chat", "text": "no id"})
        await ws.send_json({"type": "ping"})
        while (await ws.receive_json(timeout=10)).get("type") != "reply":
            pass
        await ws.close()
        assert (await client.post("/api/chat", json={"text": "boom", "id": "q2"})).status == 500
        assert (await client.post("/api/chat", json={"text": "boom", "id": "q2"})).status == 200
    assert ran == ["lights off", "no id", "boom", "boom"]
