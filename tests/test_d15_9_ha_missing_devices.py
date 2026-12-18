"""D15-9: Home Assistant answers 200 and does nothing for a light or thermostat that was renamed, removed or is
unavailable. Basil must say so, not report the light as switched on. Fake server on 127.0.0.1, made-up entities."""
from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.events import EventBus
from basil.hal.offline import HouseOffline
from basil.hal.homeassistant import HomeAssistantHome

MAP = {"rooms": {"den": {"light": "light.den_lamp"}, "hall": {"light": ["light.hall_a", "light.hall_b"]}},
       "locks": {}, "thermostat": "climate.hallway"}


class House:
    def __init__(self) -> None:
        self.states: dict[str, str] = {"light.den_lamp": "off", "light.hall_a": "off", "light.hall_b": "off",
                                       "climate.hallway": "heat"}
        self.calls: list[tuple[str, Any]] = []
        self.app = web.Application()
        self.app.router.add_get("/api/states", self.rest)
        self.app.router.add_post("/api/services/{domain}/{service}", self.service)

    async def rest(self, request: web.Request) -> web.Response:
        return web.json_response([{"entity_id": e, "state": s, "attributes": {}} for e, s in self.states.items()])

    async def service(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.calls.append((request.match_info["service"], body.get("entity_id")))
        return web.json_response([])  # what Home Assistant gives for an entity it doesn't have: 200, nothing done


@pytest.fixture
async def ha():  # type: ignore[no-untyped-def]
    house = House()
    server = TestServer(house.app, host="127.0.0.1")
    await server.start_server()
    home = HomeAssistantHome(EventBus(), str(server.make_url("")).rstrip("/"), "good", MAP)
    await home.refresh()
    yield house, home
    await home.stop()
    await server.close()


async def test_renamed_light_is_not_reported_as_done(ha) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    house.states["light.den_lamp_2"] = house.states.pop("light.den_lamp")  # renamed in Home Assistant
    await home.refresh()
    with pytest.raises(HouseOffline):
        await home.set_light("den", on=True)
    assert house.calls == []  # nothing sent


async def test_unavailable_thermostat_is_not_reported_as_done(ha) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    house.states["climate.hallway"] = "unavailable"
    await home.refresh()
    with pytest.raises(HouseOffline):
        await home.set_thermostat(target_f=70)
    assert house.calls == []


async def test_one_bulb_gone_the_other_still_answers(ha) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    del house.states["light.hall_b"]  # removed: the room's other bulb still works
    await home.refresh()
    await home.set_light("hall", on=True)
    assert house.calls == [("turn_on", ["light.hall_a"])]
    await home.set_light("den", on=True)  # a working light is untouched by the check
    assert house.calls[-1] == ("turn_on", "light.den_lamp")


async def test_one_dead_room_never_stops_the_rest_of_the_house(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    """"Turn off all the lights", a scene and an undo go on past a light that doesn't answer, and name it."""
    from types import SimpleNamespace

    from basil.cos.instant import Instant
    from basil.cos.scenes import Scenes
    from basil.security import ConfirmationManager
    from basil.skills.registry import ToolContext, ToolRegistry
    from basil.tools.house import register_house_tools
    from basil.undo import UndoJournal

    house, home = ha
    house.states["light.den_lamp"] = "unavailable"  # the first room in the map
    await home.refresh()
    hall = ["light.hall_a", "light.hall_b"]

    instant = Instant(clock, db, None, None, home, None, mode_fn=lambda: "live")
    assert await instant._lights("everywhere", False, None) == "Already off: hall. The den light isn't responding."
    assert house.calls == [("turn_off", hall)]
    assert await instant._lights("den", True, None) == "The den light isn't responding."

    registry = ToolRegistry()
    register_house_tools(registry, SimpleNamespace(home=home, mode="live", cameras=None, speakers=None),
                         ConfirmationManager())
    done = await registry.execute("set_light", {"room": "all", "on": False}, ToolContext(source="voice"))
    assert not done.is_error and "den light isn't responding" in str(done.data) and len(house.calls) == 2
    assert (await registry.execute("set_light", {"room": "den", "on": True}, ToolContext(source="voice"))).is_error

    scenes = Scenes(db, home)
    assert await scenes.apply("cozy", [{"room": r, "on": True, "brightness": 35, "color": "warm"}
                                       for r in ("den", "hall")]) == 1
    assert scenes.silent == ["den"] and house.calls[-1] == ("turn_on", hall)

    undo = UndoJournal(db, home=home)
    said = await undo._run_house({"lights": {"den": {"on": True}, "hall": {"on": False}}})
    assert said == "Done. I put the hall light back off. The den light isn't responding."
    assert house.calls[-1] == ("turn_off", hall)
    with pytest.raises(HouseOffline):
        await undo._run_house({"lights": {"den": {"on": True}}})
