"""Sunrise lamp against a fake Home Assistant: no real device is ever touched."""
from __future__ import annotations

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.hal import sunrise_lamp
from basil.hal.homeassistant import HomeAssistantHome

RISE = "2026-12-03T13:15:00+00:00"


class FakeHA:
    def __init__(self) -> None:
        self.configs: dict[str, dict] = {}
        self.on: dict[str, bool] = {}
        self.calls: list[tuple[str, str]] = []
        self.writes = 0
        self.app = web.Application()
        r = self.app.router
        r.add_get("/api/states", self.states)
        r.add_get("/api/config/automation/config/{id}", self.get)
        r.add_post("/api/config/automation/config/{id}", self.post)
        r.add_post("/api/services/automation/{service}", self.service)

    def add(self, auto_id: str, config: dict) -> None:
        self.configs[auto_id] = config
        self.on.setdefault(auto_id, True)

    async def states(self, request: web.Request) -> web.Response:
        rows = [{"entity_id": "sun.sun", "state": "below_horizon", "attributes": {"next_rising": RISE}},
                {"entity_id": "switch.plug", "state": "off", "attributes": {"friendly_name": "Plug"}},
                {"entity_id": "light.desk", "state": "off", "attributes": {"friendly_name": "Desk"}},
                {"entity_id": "switch.garage_opener", "state": "off", "attributes": {}},
                {"entity_id": "cover.garage", "state": "closed", "attributes": {}}]
        rows += [{"entity_id": f"automation.{i}_x", "state": "on" if self.on[i] else "off", "attributes": {"id": i}}
                 for i in self.configs]
        return web.json_response(rows)

    async def get(self, request: web.Request) -> web.Response:
        config = self.configs.get(request.match_info["id"])
        return web.json_response(config) if config else web.Response(status=404)

    async def post(self, request: web.Request) -> web.Response:
        self.writes += 1
        self.add(request.match_info["id"], await request.json())
        return web.json_response({"result": "ok"})

    async def service(self, request: web.Request) -> web.Response:
        service, data = request.match_info["service"], await request.json()
        self.calls.append((service, data["entity_id"]))
        self.on[data["entity_id"].removeprefix("automation.").removesuffix("_x")] = service == "turn_on"
        return web.json_response([])


@pytest.fixture
async def fake():
    ha = FakeHA()
    server = TestServer(ha.app)
    await server.start_server()
    ha.url = str(server.make_url("")).rstrip("/")
    yield ha
    await server.close()


async def home(bus, fake: FakeHA, **extra: str) -> HomeAssistantHome:  # type: ignore[no-untyped-def]
    return HomeAssistantHome(bus, fake.url, "good", {"garage": "switch.garage_opener", **extra})


async def test_off_with_nothing_chosen_until_the_user_picks(fake: FakeHA, bus) -> None:  # type: ignore[no-untyped-def]
    ha = await home(bus, fake)
    try:
        now = await sunrise_lamp.read(ha)
        assert (now["on"], now["entity_id"], now["next_sunrise"]) == (False, None, RISE)
        assert [c["entity_id"] for c in now["choices"]] == ["light.desk", "switch.plug"]  # no garage opener
        with pytest.raises(ValueError):
            await sunrise_lamp.save(ha, True)
        for bad in ("switch.garage_opener", "cover.garage", "switch.nope"):
            with pytest.raises(ValueError):
                await sunrise_lamp.save(ha, True, bad)
        assert fake.writes == 0
        now = await sunrise_lamp.save(ha, True, "light.desk")
        assert now["on"] and now["entity_id"] == "light.desk"
        made = fake.configs["sunrise_lamp"]
        assert made["trigger"] == [{"platform": "sun", "event": "sunrise"}]
        assert made["action"][0]["service"] == "light.turn_on"
    finally:
        await ha.stop()


async def test_a_hand_made_automation_is_adopted_not_duplicated(fake: FakeHA, bus) -> None:  # type: ignore[no-untyped-def]
    fake.add("mine", {"alias": "Plug at sunrise", "triggers": [{"trigger": "sun", "event": "sunrise"}],
                      "actions": [{"action": "switch.turn_on", "target": {"entity_id": ["switch.plug"]}}]})
    ha = await home(bus, fake, sunrise_lamp_automation="mine")
    try:
        now = await sunrise_lamp.read(ha)
        assert now["on"] and now["entity_id"] == "switch.plug"
        assert not (await sunrise_lamp.save(ha, False))["on"]
        assert (await sunrise_lamp.save(ha, True, "switch.plug"))["on"]
        assert fake.writes == 0 and list(fake.configs) == ["mine"]
        assert fake.calls == [("turn_off", "automation.mine_x"), ("turn_on", "automation.mine_x")]
        await sunrise_lamp.save(ha, True, "light.desk")
        assert list(fake.configs) == ["mine"] and fake.configs["mine"]["alias"] == "Plug at sunrise"
        assert "actions" not in fake.configs["mine"] and fake.configs["mine"]["triggers"]
    finally:
        await ha.stop()


async def test_a_simulated_house_says_it_needs_home_assistant() -> None:
    assert (await sunrise_lamp.read(object()))["available"] is False


async def test_routes_in_the_simulator(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            assert (await (await client.get("/api/sunrise-lamp")).json())["available"] is False
            assert (await client.post("/api/sunrise-lamp", json={"enabled": "yes"})).status == 400
            assert (await client.post("/api/sunrise-lamp", json={"enabled": True})).status == 400
    finally:
        await app.stop()
