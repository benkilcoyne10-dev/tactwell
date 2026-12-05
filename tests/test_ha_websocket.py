"""Home Assistant state over the WebSocket, against a fake server on 127.0.0.1. Made-up entities only."""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.events import EventBus
from basil.hal import homeassistant
from basil.hal.homeassistant import HomeAssistantHome

DOOR, MOTION = "lock.example_door", "binary_sensor.example_motion"
ENTITIES = {"rooms": {"den": {"motion": MOTION}}, "locks": {"front": DOOR}}


class Fake:
    def __init__(self) -> None:
        self.states = {DOOR: "locked", MOTION: "off"}
        self.silent = False  # accepts the socket and says nothing
        self.connects = self.reads = 0
        self.received: list[str] = []
        self.sockets: list[web.WebSocketResponse] = []
        self.app = web.Application()
        self.app.router.add_get("/api/states", self.rest)
        self.app.router.add_get("/api/websocket", self.websocket)

    def listing(self) -> list[dict[str, Any]]:
        return [{"entity_id": e, "state": s, "attributes": {}} for e, s in self.states.items()]

    async def rest(self, request: web.Request) -> web.Response:
        self.reads += 1
        return web.json_response(self.listing())

    async def websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connects += 1
        if not self.silent:
            await ws.send_json({"type": "auth_required"})
        async for msg in ws:
            message = msg.json()
            self.received.append(message["type"])
            if message["type"] == "auth":
                await ws.send_json({"type": "auth_ok" if message["access_token"] == "good" else "auth_invalid"})
            elif message["type"] in ("subscribe_events", "get_states"):
                result = self.listing() if message["type"] == "get_states" else None
                await ws.send_json({"id": message["id"], "type": "result", "success": True, "result": result})
                if result is not None:
                    self.sockets.append(ws)
        return ws

    async def change(self, entity_id: str, state: str) -> None:
        self.states[entity_id] = state
        await self.sockets[-1].send_json({"type": "event", "event": {"data": {
            "entity_id": entity_id, "new_state": {"entity_id": entity_id, "state": state, "attributes": {}}}}})


async def until(check: Any) -> None:
    async def poll() -> None:
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), 5)


@pytest.fixture
async def fake(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    for name, seconds in (("WS_SETUP_TIMEOUT_S", 0.3), ("WS_RETRY_S", 0.05), ("WS_RETRY_MAX_S", 0.2),
                          ("POLL_S", 0.02)):
        monkeypatch.setattr(homeassistant, name, seconds)
    house = Fake()
    server = TestServer(house.app, host="127.0.0.1")
    await server.start_server()
    house.url = str(server.make_url("")).rstrip("/")
    yield house
    await server.close()


@pytest.fixture
async def connect(fake: Fake):  # type: ignore[no-untyped-def]
    made: list[HomeAssistantHome] = []

    async def start(token: str = "good") -> tuple[HomeAssistantHome, list[Any]]:
        bus, seen = EventBus(), []
        publish = bus.publish

        async def record(topic: str, data: Any = None, **kwargs: Any) -> Any:
            seen.append((topic, data))
            return await publish(topic, data, **kwargs)

        bus.publish = record  # type: ignore[method-assign]
        made.append(HomeAssistantHome(bus, fake.url, token, ENTITIES))
        await made[-1].start()
        return made[-1], seen

    yield start
    for ha in made:
        await asyncio.wait_for(ha.stop(), 2)


async def test_auth_ok_reads_the_states_over_the_socket(fake: Fake, connect) -> None:  # type: ignore[no-untyped-def]
    ha, seen = await connect()
    await until(lambda: ("device.link", {"connected": True}) in seen)
    assert fake.received == ["auth", "subscribe_events", "get_states"]
    assert fake.reads == 1  # only the first connection check used REST
    assert ha.states[DOOR]["state"] == "locked" and not ha.stale


async def test_auth_invalid_gives_up(fake: Fake, connect) -> None:  # type: ignore[no-untyped-def]
    ha, _ = await connect("bad")
    await until(lambda: ha._ws_task.done())
    await asyncio.sleep(0.3)
    assert fake.connects == 1 and fake.reads == 1
    state = await ha.get_state()
    assert state["connected"] is False and "token" in state["note"]


async def test_state_changed_updates_the_cache(fake: Fake, connect) -> None:  # type: ignore[no-untyped-def]
    ha, seen = await connect()
    await until(lambda: fake.sockets)
    await fake.change(DOOR, "unlocked")
    await until(lambda: ha.states[DOOR]["state"] == "unlocked")
    await until(lambda: any(topic == "device.changed" for topic, _ in seen))


async def test_a_dropped_connection_resyncs(fake: Fake, connect) -> None:  # type: ignore[no-untyped-def]
    ha, _ = await connect()
    await until(lambda: fake.sockets)
    fake.states[DOOR] = "unlocked"  # changed with no event sent
    await fake.sockets[-1].close()
    await until(lambda: fake.connects == 2 and len(fake.sockets) == 2)
    assert ha.states[DOOR]["state"] == "unlocked" and not ha.stale


async def test_a_silent_server_falls_back_to_rest_then_recovers(fake: Fake, connect) -> None:  # type: ignore[no-untyped-def]
    fake.silent = True
    ha, seen = await connect()
    await until(lambda: fake.reads > 2)
    fake.states[MOTION] = "on"
    await until(lambda: ("sensor.motion", {"room": "den", "active": True, "source": "home_assistant"}) in seen)
    assert (await ha.get_state()).get("connected") is not False
    assert not any(topic == "device.link" and not data["connected"] for topic, data in seen)
    fake.silent = False
    await until(lambda: fake.sockets)
    assert [topic for topic, _ in seen].count("sensor.motion") == 1
