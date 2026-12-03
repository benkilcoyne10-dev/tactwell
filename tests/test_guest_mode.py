"""Guest mode: curtain state, company lights through Scenes (lights only), the user's requests only. No devices."""
from __future__ import annotations

from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from basil.cos.guest import KEY, GuestMode, parse
from basil.cos.scenes import Scenes
from tests.conftest import FakeAnthropic


class Bus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def publish(self, topic: str, data: dict) -> None:
        self.events.append((topic, data))


class Home:
    def __init__(self, broken: bool = False) -> None:
        self.calls: list[str] = []
        self.broken = broken

    async def get_state(self) -> dict[str, Any]:
        if self.broken:
            raise ConnectionError("down")
        return {"rooms": {"living_room": {"light": {}}, "kitchen": {"light": {}}, "bedroom": {"light": {}}}}

    async def set_light(self, room: str, **kw: Any) -> None:
        self.calls.append(room)


def test_parse() -> None:
    for on in ("Basil, guest mode", "we have company", "We’ve got guests over!", "company's here", "turn guest mode on"):
        assert parse(on) == "on", on
    for off in ("guest mode off", "Basil, end guest mode", "the guests left", "company's gone"):
        assert parse(off) == "off", off
    assert parse("is guest mode on?") == "status"
    for other in ("what is guest mode", "add guest mode to my tasks", "we have company coming Friday", "guest room off"):
        assert parse(other) is None, other


async def test_on_sets_shared_lights_only_and_off(db, clock) -> None:  # type: ignore[no-untyped-def]
    home, bus = Home(), Bus()
    guest = GuestMode(db, bus, clock, Scenes(db, home))
    said = await guest.answer("we have company", "voice")
    assert "2 lights set" in said and home.calls == ["living_room", "kitchen"]
    assert guest.status()["on"] and bus.events[-1][0] == "guest.changed"
    assert await guest.answer("guest mode", "chat") == "Guest mode is already on." and len(home.calls) == 2
    assert "back" in await guest.answer("guest mode off", "chat")
    assert guest.status() == {"on": False, "since": None}


async def test_background_turns_cannot_change_it(db, clock) -> None:  # type: ignore[no-untyped-def]
    guest = GuestMode(db, Bus(), clock)
    await guest.set(True, "hud")
    assert await guest.answer("guest mode off", "scheduler") is None
    try:
        await guest.set(False, "skill")
    except PermissionError:
        pass
    else:
        raise AssertionError("a skill turned guest mode off")
    assert guest.status()["on"]


async def test_curtain_goes_up_with_no_house(db, clock) -> None:  # type: ignore[no-untyped-def]
    for scenes, words in ((Scenes(db, Home(broken=True)), "didn't answer"),
                          (Scenes(db, Home(), simulated=True), "aren't connected")):
        guest = GuestMode(db, Bus(), clock, scenes)
        assert words in (await guest.set(True, "hud"))["text"] and guest.status()["on"]
        await guest.set(False, "hud")
    db.set_setting(KEY, "not json")
    assert GuestMode(db, Bus(), clock).status()["on"]  # unreadable state keeps private cards hidden


async def test_api_and_switch(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        async with TestClient(TestServer(create_app(basil))) as client:
            assert (await (await client.get("/api/guest")).json())["on"] is False
            assert (await (await client.post("/api/guest", json={"on": True})).json())["on"] is True
            assert (await client.post("/api/guest", json={"on": "false"})).status == 400
            assert (await (await client.get("/api/guest")).json())["on"] is True
            basil.flags.set("23-guest-protocol", False)
            assert (await client.get("/api/guest")).status == 404
    finally:
        await basil.stop()
