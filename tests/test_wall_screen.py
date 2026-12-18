"""Basil runs the screen: 'put the wall to sleep', 'wake the wall', 'wall to 40%', 'dim the wall' reach every station
as one wall.screen event; only the user's own requests change it; /api/wall carries it for a station that reloads."""
from __future__ import annotations

import asyncio

import pytest

from basil.wall import MIN_LEVEL, Wall, register_wall_tools, screen_request
from tests.test_wall import Bus, Stations


def test_screen_phrases() -> None:
    for t in ("Basil, put the wall to sleep", "turn off the wall", "turn the tablet off", "sleep the wall"):
        assert screen_request(t) == ("sleep", None), t
    for t in ("wake the wall", "wake up the wall", "turn on the wall display", "wall on"):
        assert screen_request(t) == ("wake", None), t
    assert screen_request("set the wall to 40%") == ("level", 40)
    assert screen_request("wall brightness 60 percent") == ("level", 60)
    assert screen_request("brightness on the wall to 5") == ("level", MIN_LEVEL)  # never black by brightness
    assert screen_request("dim the wall") == ("step", -25)
    assert screen_request("make the wall brighter") == ("step", 25)
    for other in ("put the floorplan on the wall", "turn off the kitchen light", "dim the lights", "wake me at 6"):
        assert screen_request(other) is None, other


def test_sleep_wake_and_brightness_publish_and_clamp() -> None:
    bus = Bus()
    wall = Wall(bus, Stations(online=1))

    async def go() -> None:
        assert (await wall.answer("put the wall to sleep", "voice")).startswith("The wall's asleep")
        assert wall.screen() == {"asleep": True, "brightness": 100}
        assert await wall.answer("dim the wall", "chat") == "Wall brightness 75%."
        assert wall.screen()["asleep"] is False  # dimming a sleeping wall wakes it at the new level
        for _ in range(5):
            await wall.answer("dim the wall", "chat")
        assert wall.screen()["brightness"] == MIN_LEVEL
        assert "full brightness" in await wall.answer("set the wall to 100%", "hud")
        assert await wall.answer("wake the wall", "voice") == "The wall's awake."

    asyncio.run(go())
    topics = [t for t, _ in bus.events]
    assert set(topics) == {"wall.screen"} and bus.events[0][1] == {"asleep": True, "brightness": 100}


def test_only_owner_changes_the_screen_and_offline_says_so() -> None:
    bus = Bus()
    wall = Wall(bus, Stations(online=0))

    async def go() -> None:
        assert await wall.answer("put the wall to sleep", "scheduler") is None  # a background turn falls through
        with pytest.raises(PermissionError):
            await wall.set_screen("sleep", None, "skill")
        out = await wall.set_screen("level", 50, "chat")
        assert out["stations_online"] == 0 and "No wall display is online" in out["text"]

    asyncio.run(go())
    assert len(bus.events) == 1


def test_a_fresh_start_does_not_tell_a_sleeping_wall_to_wake() -> None:
    wall = Wall(Bus(), Stations(online=1))
    assert wall.commanded_screen() is None  # a station catching up leaves its screen as it is
    asyncio.run(wall.set_screen("wake", None, "chat"))
    assert wall.commanded_screen() == {"asleep": False, "brightness": 100}


def test_tool_screen_and_brightness() -> None:
    from types import SimpleNamespace

    from basil.skills.registry import ToolRegistry

    reg = ToolRegistry()
    wall = Wall(Bus(), Stations(online=2))
    register_wall_tools(reg, wall)
    tool = reg.get("put_on_wall")
    owner, bg = SimpleNamespace(source="voice"), SimpleNamespace(source="scheduler")
    assert asyncio.run(tool.handler({"screen": "sleep"}, owner))["asleep"] is True
    assert asyncio.run(tool.handler({"brightness": 30}, owner))["brightness"] == 30
    assert "error" in asyncio.run(tool.handler({"screen": "wake"}, bg))
