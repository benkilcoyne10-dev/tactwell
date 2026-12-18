"""Wake light inside the app: off by default, the setting and its route, the phrases through the instant path, the
brain's tool, the live Home Assistant adapter and the watch's sleep start from the Garmin sync. All made up: the
simulator house, a pretend Home Assistant on 127.0.0.1, a pretend Garmin client."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil import server
from basil.app import BasilApp
from basil.cos.hold import REQUEST_SOURCE
from basil.cos.wakelight_run import KEY, WATCH_KEY, WakeLight
from basil.hal.homeassistant import HomeAssistantHome
from basil.integrations.health import HealthStore
from basil.skills.registry import ToolContext
from conftest import FakeAnthropic

CHI = ZoneInfo("America/Chicago")


@pytest.fixture
async def app(settings, clock):  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    yield basil
    await basil.stop()


def morning(clock: Any, hh: int, mm: int = 0, day: date = date(2026, 11, 27)) -> None:
    clock.freeze(datetime(day.year, day.month, day.day, hh, mm, tzinfo=CHI))


async def look(app: BasilApp, clock: Any, until: tuple[int, int], day: date = date(2026, 11, 27)) -> None:
    stop = datetime(day.year, day.month, day.day, *until, tzinfo=CHI)
    while clock.now() <= stop:
        await app.wakelight.tick()
        clock.advance(timedelta(minutes=1))


async def test_off_by_default_and_nothing_switches(app, clock) -> None:  # type: ignore[no-untyped-def]
    assert app.wakelight.on is False and app.db.get_setting(KEY) is None
    assert "wake_light" in app.registry.names()
    before = (await app.hardware.home.get_state())["rooms"]["bedroom"]["light"]
    morning(clock, 4, 0)
    await look(app, clock, (9, 0))
    assert (await app.hardware.home.get_state())["rooms"]["bedroom"]["light"] == before
    token = REQUEST_SOURCE.set("voice")
    try:
        said = await app.run_protocol_text("not tomorrow")
    finally:
        REQUEST_SOURCE.reset(token)
    assert not said or "wake light" not in said.lower()  # off: the phrase isn't the wake light's


async def test_turned_on_through_the_route_and_one_simulated_morning(app, clock) -> None:  # type: ignore[no-untyped-def]
    client = TestClient(TestServer(server.create_app(app)))
    await client.start_server()
    try:
        shown = await (await client.get("/api/wake-light")).json()
        assert shown["on"] is False and {"entity": "room:bedroom", "name": "bedroom light"} in shown["choices"]
        bad = await client.post("/api/wake-light", json={"on": True, "profiles": [
            {"name": "Ari", "entity": "lock.front_door"}]})
        assert bad.status == 400
        ok = await client.post("/api/wake-light", json={"on": True, "profiles": [
            {"name": "Ari", "entity": "room:bedroom", "sleep_hours": 7}]})
        assert ok.status == 200 and (await ok.json())["on"] is True
    finally:
        await client.close()
    home = app.hardware.home
    await home.set_light("bedroom", False)
    clock.freeze(datetime(2026, 11, 26, 22, 40, tzinfo=CHI))
    await home.trigger_motion("bedroom")  # through the bus, as the real sensor's events arrive
    morning(clock, 5, 0)
    levels = []
    stop = datetime(2026, 11, 27, 7, 30, tzinfo=CHI)
    while clock.now() <= stop:
        await app.wakelight.tick()
        light = (await home.get_state())["rooms"]["bedroom"]["light"]
        levels.append((clock.now().strftime("%H:%M"), light["on"], light["brightness"]))
        clock.advance(timedelta(minutes=1))
    on = [x for x in levels if x[1]]
    assert on[0] == ("06:30", True, 1)  # 10:40 PM plus 7 hours is 5:40, before the window opens at 6:30
    assert on[-1] == ("06:39", True, 100) and len(on) == 10  # brightened over 5 minutes, off after 10
    assert [b for _, _, b in on] == sorted(b for _, _, b in on)


async def test_the_phrases_reach_it_through_the_instant_path(app, clock) -> None:  # type: ignore[no-untyped-def]
    await app.wakelight.save({"on": True, "profiles": [{"name": "Ari", "entity": "room:bedroom"}]}, "chat")
    clock.freeze(datetime(2026, 11, 26, 21, 0, tzinfo=CHI))
    assert await app.run_protocol_text("not tomorrow") == "Only you can change the wake light."  # no person
    token = REQUEST_SOURCE.set("voice")
    try:
        said = await app.run_protocol_text("not tomorrow")
        assert said.startswith("Okay, no wake light on Friday morning.")
        said = await app.run_protocol_text("let me sleep until 8")
        assert said == "Okay, I'll let you sleep until 8:00 AM on Friday."
        said = await app.run_protocol_text("why did you wake me then?")
        assert "haven't run the wake light" in said and "doesn't track sleep stages or cycles" in said
        assert "nothing to move" in await app.run_protocol_text("that was too early")
    finally:
        REQUEST_SOURCE.reset(token)


async def test_the_brains_tool_is_for_people_only(app) -> None:  # type: ignore[no-untyped-def]
    args = {"action": "setup", "entity": "room:bedroom", "name": "Ari"}
    refused = await app.registry.execute("wake_light", args, ToolContext(source="autonomous"))
    assert "Only the user" in refused.content and app.wakelight.on is False
    done = await app.registry.execute("wake_light", args, ToolContext(source="chat"))
    assert not done.is_error and app.wakelight.on is True
    status = await app.registry.execute("wake_light", {"action": "status"}, ToolContext(source="scheduler"))
    assert "room:bedroom" in status.content


class FakeHomeAssistant:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.app = web.Application()
        self.app.router.add_post("/api/services/{domain}/{service}", self.service)

    async def service(self, request: web.Request) -> web.Response:
        self.calls.append((request.match_info["domain"], request.match_info["service"], await request.json()))
        return web.json_response([])


async def test_the_live_home_assistant_path_touches_only_the_chosen_light(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    fake = FakeHomeAssistant()
    srv = TestServer(fake.app)
    await srv.start_server()
    home = HomeAssistantHome(bus, str(srv.make_url("")).rstrip("/"), "not-a-real-key",
                             {"rooms": {}, "locks": {"front": "lock.placeholder_front"}, "garage": "cover.placeholder"})
    home.states = {
        "light.placeholder_lamp": {"entity_id": "light.placeholder_lamp", "state": "off",
                                   "attributes": {"supported_color_modes": ["brightness"]}},
        "light.placeholder_other": {"entity_id": "light.placeholder_other", "state": "off", "attributes": {}},
        "lock.placeholder_front": {"entity_id": "lock.placeholder_front", "state": "locked", "attributes": {}},
    }

    async def no_sunrise(h: Any, d: date) -> dict[str, Any]:
        return {"available": False}

    try:
        wake = WakeLight(db, clock, home, bus, sunrise=no_sunrise)
        assert {c["entity"] for c in await wake.choices()} == {"light.placeholder_lamp", "light.placeholder_other"}
        await wake.save({"on": True, "profiles": [{"name": "Ari", "entity": "light.placeholder_lamp",
                                                   "sleep_hours": 7}]}, "chat")
        home.enabled = lambda: False  # Settings, optional integrations: House automations off
        morning(clock, 6, 30)
        await wake.tick()
        assert fake.calls == []
        home.enabled = lambda: True
        await wake.tick()
        assert fake.calls == [("light", "turn_on", {"entity_id": "light.placeholder_lamp", "brightness_pct": 1})]
    finally:
        await home.stop()
        await srv.close()


class FakeGarmin:
    def get_stats(self, day: str) -> dict[str, Any]:
        return {}

    def get_sleep_data(self, day: str) -> dict[str, Any]:
        start = datetime(2026, 11, 27, 4, 40, tzinfo=timezone.utc) if day == "2026-11-27" else None
        return {"dailySleepDTO": {"sleepTimeSeconds": 26000,
                                  **({"sleepStartTimestampGMT": int(start.timestamp() * 1000)} if start else {})}}

    def get_hrv_data(self, day: str) -> dict[str, Any]:
        return {}

    def get_activities_by_date(self, start: str, end: str) -> list[Any]:
        return []


def test_the_garmin_sync_keeps_the_watchs_sleep_start(db) -> None:  # type: ignore[no-untyped-def]
    HealthStore(db).sync_garmin(FakeGarmin(), days=2, today=date(2026, 11, 27))
    kept = json.loads(db.get_setting(WATCH_KEY))
    assert kept == {"2026-11-27": "2026-11-27T04:40:00+00:00"}
