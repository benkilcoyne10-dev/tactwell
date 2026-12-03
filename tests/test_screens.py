"""A screen that stops reading never makes Basil wait (research/audit-2026-11-30.md, R1)."""

from __future__ import annotations

import asyncio
import json

from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.screens import Screen
from basil.server import CLIENTS_KEY, create_app


class Stuck:
    closed = False

    async def send_str(self, message: str) -> None:
        await asyncio.Event().wait()

    async def close(self) -> None:
        await asyncio.Event().wait()


async def test_a_screen_that_never_reads_is_dropped_after_the_send_timeout() -> None:
    aborted: list[bool] = []
    screen = Screen(Stuck(), lambda: aborted.append(True), timeout=0.05)
    screen.send("one")
    await asyncio.sleep(0.2)
    assert screen.dropped and aborted == [True]


async def test_a_full_queue_drops_the_screen_without_waiting() -> None:
    aborted: list[bool] = []
    screen = Screen(Stuck(), lambda: aborted.append(True), limit=3, timeout=60)
    for i in range(10):
        screen.send(str(i))
    assert screen.dropped and aborted == [True]


async def test_publishes_stay_fast_and_the_other_screen_gets_every_event(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    app = create_app(basil)
    client = TestClient(TestServer(app))
    await client.start_server()
    stuck = Stuck()
    try:
        ws = await client.ws_connect("/ws")
        assert json.loads((await ws.receive(timeout=5)).data)["type"] == "hello"
        app[CLIENTS_KEY][stuck] = Screen(stuck, lambda: None)

        async def burst() -> None:
            for i in range(200):
                await basil.bus.publish("zz.test", {"i": i})

        await asyncio.wait_for(burst(), 2)
        seen: list[int] = []
        while len(seen) < 200:
            msg = json.loads((await ws.receive(timeout=5)).data)
            if msg.get("topic") == "zz.test":
                seen.append(msg["data"]["i"])
        assert seen == list(range(200))
        await ws.close()
    finally:
        await asyncio.wait_for(client.close(), 10)  # the stuck screen doesn't hold up shutdown
        await basil.stop()
