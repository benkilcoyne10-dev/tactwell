"""Throw it to the wall: 'put the floorplan on the wall' shows that page on the station tablets for a few minutes,
then they go home. Only the user's own requests move the wall. Mocked stations and bus; no devices, no model call."""
from __future__ import annotations

from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from basil.wall import Wall, page_for, register_wall_tools, wall_request
from tests.conftest import FakeAnthropic


class Bus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def publish(self, topic: str, data: dict) -> None:
        self.events.append((topic, data))


class Stations:
    def __init__(self, online: int) -> None:
        self.online = online

    def status(self) -> dict[str, Any]:
        return {"active": "", "stations": [{"name": f"s{i}", "online": i < self.online} for i in range(2)]}


def test_wall_requests_parse() -> None:
    assert wall_request("Basil, put the floorplan on the wall") == ("show", "Home", "the floorplan", 5)
    assert wall_request("throw mission control up on the wall for 10 minutes") == (
        "show", "Missions", "Mission Control", 10)
    assert wall_request("put the gym clock on the tablet") == ("show", "Gym", "the gym clock", 5)
    assert wall_request("show my flight on the wall") == ("show", "Today", "the trip", 5)
    assert wall_request("put the plan on the wall please") == ("show", "Fresh start", "the plan", 5)
    assert wall_request("put the driveway on the big screen for 99 minutes")[3] == 30  # capped
    for clear in ("take it off the wall", "clear the wall", "send the wall home", "hey basil, wall back to normal"):
        assert wall_request(clear) == ("clear",), clear
    for other in ("show me the plan", "put a reminder on my calendar", "paint the wall blue",
                  "put the thing about the long boring email from yesterday on the wall"):
        assert wall_request(other) is None, other
    assert page_for("weather radar") is None


async def test_show_publishes_and_expires() -> None:
    now = [1000.0]
    bus = Bus()
    wall = Wall(bus, Stations(online=1), time_fn=lambda: now[0])
    out = await wall.show("Home", "the floorplan", 5, "voice")
    assert out["text"] == "The floorplan is on the wall for 5 minutes." and out["stations_online"] == 1
    assert bus.events == [("wall.show", {"tab": "Home", "label": "the floorplan", "minutes": 5, "until": 1300.0})]
    assert wall.current()["tab"] == "Home"
    now[0] = 1300.0
    assert wall.current() is None  # the time's up: the stations went home on their own


async def test_no_station_online_says_so() -> None:
    wall = Wall(Bus(), Stations(online=0), time_fn=lambda: 0.0)
    out = await wall.show("Missions", "Mission Control", 1, "chat")
    assert out["text"].startswith("No wall display is online right now")


async def test_only_owner_moves_the_wall() -> None:
    bus = Bus()
    wall = Wall(bus, Stations(online=1), time_fn=lambda: 0.0)
    for source in ("autonomous", "scheduler", "staff", "skill", "unknown"):
        assert await wall.answer("put the floorplan on the wall", source) is None
        try:
            await wall.show("Home", "the floorplan", 5, source)
        except PermissionError:
            pass
        else:
            raise AssertionError(source)
    assert bus.events == []
    assert await wall.answer("put the floorplan on the wall", "voice") == "The floorplan is on the wall for 5 minutes."
    assert await wall.answer("take it off the wall", "chat") == "The wall's back home."
    assert bus.events[-1] == ("wall.clear", {}) and wall.current() is None
    assert await wall.answer("clear the wall", "chat") == "Nothing's on the wall."


async def test_the_tool_refuses_background_turns() -> None:
    from basil.skills.registry import ToolContext, ToolRegistry

    reg = ToolRegistry()
    bus = Bus()
    register_wall_tools(reg, Wall(bus, Stations(online=1), time_fn=lambda: 0.0))
    tool = reg.get("put_on_wall")
    assert not tool.skill_callable
    assert "error" in await tool.handler({"view": "floorplan"}, ToolContext(source="autonomous"))
    assert "error" in await tool.handler({"view": "weather radar"}, ToolContext(source="chat"))
    ok = await tool.handler({"view": "mission control", "minutes": 10}, ToolContext(source="chat"))
    assert ok["tab"] == "Missions" and ok["minutes"] == 10
    assert (await tool.handler({"clear": True}, ToolContext(source="voice")))["cleared"] is True


async def test_fast_path_and_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    seen: list[str] = []

    async def grab(event: Any) -> None:
        seen.append(getattr(event, "topic", ""))

    basil.bus.subscribe("wall.*", grab)
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    basil.stations.seen("upstairs")  # one station tablet online
    try:
        out = await basil.chat("Basil, put the floorplan on the wall", session="zz-test-wall", source="chat")
        assert out.get("protocol") and out["text"] == "The floorplan is on the wall for 5 minutes."
        assert (await (await client.get("/api/wall")).json())["showing"]["tab"] == "Home"
        thrown = await (await client.post("/api/wall", json={"view": "gym clock", "minutes": 2})).json()
        assert thrown["tab"] == "Gym" and thrown["minutes"] == 2
        assert (await client.post("/api/wall", json={"view": "weather radar"})).status == 400
        assert (await (await client.post("/api/wall", json={"clear": True})).json())["cleared"] is True
        assert (await (await client.get("/api/wall")).json())["showing"] is None
        # a background turn never moves the wall: it falls through to the brain instead
        assert await basil.wall.answer("put the floorplan on the wall", "autonomous") is None
    finally:
        await client.close()
        await basil.stop()
    assert "wall.show" in seen and "wall.clear" in seen
