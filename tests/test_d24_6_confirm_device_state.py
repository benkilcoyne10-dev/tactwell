"""D24-6: after a device command, read the device back and say what is true; ask instead of guessing a room.

Settings -> "Check devices after a command" (switch.confirm_device_state), off by default. A fake Home Assistant on
127.0.0.1 with invented rooms: a lamp that answers, one whose read times out, one that stays on after "off", and a
room of three lamps with one dead.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.cos.instant import Instant
from basil.events import EventBus
try:
    from basil.hal import readback
except ImportError:  # 0.2.0 without the patch: there is no read-back, so these tests fail one by one
    readback = None  # type: ignore[assignment]
from basil.hal.homeassistant import HomeAssistantHome
from basil.tools.reminders import ReminderService

MAP = {"rooms": {"kitchen": {"light": "light.kitchen_ceiling"},
                 "living_room": {"light": ["light.floor_lamp", "light.table_lamp", "light.reading_lamp"]},
                 "office": {"light": "light.desk_lamp"},
                 "hallway": {"light": "light.hallway_ceiling"}},
       "switches": {"fan": "switch.fan_plug", "kettle": "switch.kettle_plug"},
       "locks": {"front": "lock.front_door", "back": "lock.back_door"}, "garage": "cover.garage_door",
       "thermostat": "climate.hall"}
NAMES = {"light.kitchen_ceiling": "Kitchen ceiling light", "light.floor_lamp": "Floor lamp",
         "light.table_lamp": "Table lamp", "light.reading_lamp": "Reading lamp", "light.desk_lamp": "Desk lamp",
         "light.hallway_ceiling": "Hallway ceiling light"}


class House:
    """A made-up Home Assistant: the desk lamp's read hangs, the hallway stays on, the reading lamp is dead."""

    def __init__(self) -> None:
        self.states: dict[str, dict[str, Any]] = {
            e: {"state": "on", "attributes": {"friendly_name": n, "brightness": 255}} for e, n in NAMES.items()}
        self.states["light.reading_lamp"] = {"state": "unavailable", "attributes": {"friendly_name": "Reading lamp"}}
        for e in ("switch.fan_plug", "switch.kettle_plug"):
            self.states[e] = {"state": "off", "attributes": {}}
        self.states["lock.front_door"] = {"state": "unlocked", "attributes": {}}
        self.states["lock.back_door"] = {"state": "locked", "attributes": {}}
        self.states["cover.garage_door"] = {"state": "open", "attributes": {}}
        self.states["climate.hall"] = {"state": "heat", "attributes": {"temperature": 66}}
        self.calls: list[tuple[str, str, Any]] = []
        self.app = web.Application()
        self.app.router.add_get("/api/states", self.all)
        self.app.router.add_get("/api/states/{entity_id}", self.one)
        self.app.router.add_post("/api/services/{domain}/{service}", self.service)

    def _rec(self, e: str) -> dict[str, Any]:
        return {"entity_id": e, **self.states[e]}

    async def all(self, request: web.Request) -> web.Response:
        return web.json_response([self._rec(e) for e in self.states])

    async def one(self, request: web.Request) -> web.Response:
        e = request.match_info["entity_id"]
        if e == "light.desk_lamp":
            await asyncio.sleep(3)
        return web.json_response(self._rec(e)) if e in self.states else web.json_response({}, status=404)

    async def service(self, request: web.Request) -> web.Response:
        domain, service = request.match_info["domain"], request.match_info["service"]
        data = await request.json()
        ids = data["entity_id"] if isinstance(data["entity_id"], list) else [data["entity_id"]]
        self.calls.append((domain, service, data["entity_id"]))
        for e in ids:
            st = self.states[e]
            if e in ("light.desk_lamp", "light.reading_lamp") or (e == "light.hallway_ceiling" and service == "turn_off"):
                continue
            if domain in ("light", "switch"):
                st["state"] = "on" if service == "turn_on" else "off"
                if "brightness_pct" in data:
                    st["attributes"]["brightness"] = round(data["brightness_pct"] * 255 / 100)
            elif domain == "lock":
                st["state"] = "locked" if service == "lock" else "unlocked"
            elif domain == "cover":
                st["state"] = "closed" if service == "close_cover" else "open"
            elif domain == "climate":
                st["attributes"]["temperature"] = data.get("temperature")
        return web.json_response([])

    def touched(self) -> set[str]:
        out: set[str] = set()
        for _, _, ids in self.calls:
            out |= set(ids if isinstance(ids, list) else [ids])
        return out


class Undo:
    async def snapshot(self) -> dict[str, Any]:
        return {}

    async def record_house(self, *a: Any, **k: Any) -> None:
        return None


@pytest.fixture
async def ha():  # type: ignore[no-untyped-def]
    house = House()
    server = TestServer(house.app, host="127.0.0.1")
    await server.start_server()
    home = HomeAssistantHome(EventBus(), str(server.make_url("")).rstrip("/"), "not-a-real-key", MAP)
    await home.refresh()
    yield house, home
    await home.stop()
    await server.close()


def instant(db: Any, clock: Any, home: Any, on: bool) -> Instant:
    if on:
        home.confirm_fn = lambda: True
    return Instant(clock, db, ReminderService(db, EventBus(), clock), None, home, Undo(), mode_fn=lambda: "live")


# ------------------------------------------------------------------ the setting
def test_the_setting_is_off_by_default_and_reads_the_switchboard_row(db) -> None:  # type: ignore[no-untyped-def]
    assert readback.enabled(db) is False
    assert readback.is_on(object()) is False  # a house the app never tied to the setting
    db.set_setting(readback.SETTING, '"on"')
    assert readback.enabled(db) is True
    db.set_setting(readback.SETTING, "not json")
    assert readback.enabled(db) is False


async def test_the_switch_is_on_the_settings_page_and_starts_off(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, None, clock=clock, background=False)
    try:
        assert app.switchboard.values()["confirm_device_state"] == "off"
        assert readback.is_on(app.hardware.home) is False
        assert any(r["key"] == "confirm_device_state" for r in app.switchboard.page()["server"])
        app.switchboard.set("confirm_device_state", "on")
        assert readback.is_on(app.hardware.home) is True
        app.switchboard.set("confirm_device_state", "off")
        assert readback.is_on(app.hardware.home) is False
    finally:
        app.db.close()


# ------------------------------------------------------------------ off: as before
async def test_off_the_replies_and_commands_are_as_before(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    inst = instant(db, clock, home, on=False)
    assert await inst.answer("turn off the hallway light", True) == "Lights off: hallway."  # not checked: a silent yes
    house.calls.clear()
    # "shut" is a core switch verb on 0.2.0 (9aa378a8): read in code as before, setting or not
    assert await inst.answer("shut off the kitchen light", True) == "Lights off: kitchen."
    assert await inst.answer("turn off all the lights", True) == "Lights off: all 4 rooms."  # "all": every room
    assert len(house.touched()) == 5  # distinct lights: the kitchen one again in "all"


# ------------------------------------------------------------------ off too: the two wrong-room fixes (owner's call)
async def test_off_no_room_said_still_asks_and_switches_nothing(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    inst = instant(db, clock, home, on=False)
    for said in ("turn off the light", "lights off", "set the light to 50 percent"):
        reply = await inst.answer(said, True)
        assert reply.startswith("Which room:") and reply.endswith("?"), said
    assert house.calls == []  # before (plain 0.2.0): "Lights off: all 4 rooms."


async def test_off_a_station_named_after_a_room_is_that_room(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.hold import ASKED_ROOM

    house, home = ha
    token = ASKED_ROOM.set("kitchen")
    try:
        assert await instant(db, clock, home, on=False).answer("turn off the light", True) == "Lights off: kitchen."
    finally:
        ASKED_ROOM.reset(token)
    assert house.touched() == {"light.kitchen_ceiling"}


# ------------------------------------------------------------------ on: what the read-back shows
async def test_a_light_that_worked_is_said_as_read(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    inst = instant(db, clock, home, on=True)
    assert await inst.answer("turn off the kitchen light", True) == "The kitchen light is off."
    assert await inst.answer("set the kitchen light to 40%", True) == "The kitchen light is at 40%."


async def test_a_light_that_stays_on_is_said_to_be_still_on(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    reply = await instant(db, clock, home, on=True).answer("turn off the hallway light", True)
    assert reply == "I sent it, but the hallway light is still on."


async def test_a_light_that_does_not_answer_in_time_is_never_called_done(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    started = asyncio.get_running_loop().time()
    reply = await instant(db, clock, home, on=True).answer("turn off the office light", True)
    assert reply == "I sent it, but the office light didn't answer, so I can't say it's off."
    assert asyncio.get_running_loop().time() - started < 2.5  # the read-back's 1.5 s limit, not the lamp's 3 s


async def test_a_room_names_the_one_lamp_that_failed(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    reply = await instant(db, clock, home, on=True).answer("turn off the living room lights", True)
    assert reply == "Living room: 2 of 3 lamps off; the reading lamp didn't answer."
    assert house.touched() == {"light.floor_lamp", "light.table_lamp"}


# ------------------------------------------------------------------ on: ask, never guess a room
async def test_no_room_said_asks_and_switches_nothing(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    inst = instant(db, clock, home, on=True)
    for said in ("turn off the light", "lights off", "turn on the lamp", "set the light to 50 percent"):
        reply = await inst.answer(said, True)
        assert reply.startswith("Which room:") and reply.endswith("?"), said
    assert await inst.answer("turn on the ceiling light", True) == (
        "Which one: the hallway ceiling light or the kitchen ceiling light?")
    assert (await inst.answer("turn off the upstairs lights", True)).startswith("I have no light called upstairs.")
    assert house.calls == []


async def test_a_station_named_after_a_room_is_that_room(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.hold import ASKED_ROOM

    house, home = ha
    token = ASKED_ROOM.set("kitchen")
    try:
        assert await instant(db, clock, home, on=True).answer("turn off the light", True) == "The kitchen light is off."
    finally:
        ASKED_ROOM.reset(token)
    assert house.touched() == {"light.kitchen_ceiling"}


async def test_all_the_lights_is_every_room_and_says_each_failure(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    reply = await instant(db, clock, home, on=True).answer("turn off all the lights", True)
    assert reply.startswith("The kitchen light is off.")
    assert "the reading lamp didn't answer" in reply and "office light didn't answer" in reply
    assert "hallway light is still on" in reply


# ------------------------------------------------------------------ on: more ways to say it, no model needed
async def test_more_phrasings_work_in_code(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    inst = instant(db, clock, home, on=True)
    assert await inst.answer("shut off the kitchen light", True) == "The kitchen light is off."
    await home.refresh()  # the app's WebSocket does this; the test reads the house again by hand
    assert await inst.answer("turn on the kitchen lamp", True) == "The kitchen light is on."
    assert await inst.answer("turn the fan on", True) == "The fan plug is on."
    assert await inst.answer("put the thermostat at 69", True) == "The thermostat is set to 69."
    assert await inst.answer("turn on the plug", True) == "Which plug: fan or kettle?"
    assert await inst.answer("lights off in ten minutes", True) is None  # a delay is the model's


async def test_locking_and_closing_run_unlocking_and_opening_never_do(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    inst = instant(db, clock, home, on=True)
    assert await inst.answer("lock the front door", True) == "The front door is locked."
    assert await inst.answer("close the garage", True) == "The garage door is closed."
    assert await inst.answer("lock the door", True) == "Which door: front door or back door?"
    house.calls.clear()
    for said in ("unlock the front door", "open the garage", "open the garage door", "unlock the doors"):
        assert await inst.answer(said, True) is None, said  # the model and its confirmation, as before
    assert house.calls == []


# ------------------------------------------------------------------ on: the model's tools say what is true
async def test_the_light_tool_result_carries_the_read_back(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from basil.security import ConfirmationManager
    from basil.skills.registry import ToolContext, ToolRegistry
    from basil.tools.house import register_house_tools

    house, home = ha
    home.confirm_fn = lambda: True
    registry = ToolRegistry()
    register_house_tools(registry, SimpleNamespace(home=home, mode="live"), ConfirmationManager("", 120))
    ctx = ToolContext(source="chat")
    out = (await registry.execute("set_light", {"room": "hallway", "on": False}, ctx)).content
    assert "I sent it, but the hallway light is still on." in str(out)
    out = (await registry.execute("set_switch", {"name": "kettle", "on": True}, ctx)).content
    assert "The kettle plug is on." in str(out)
    out = (await registry.execute("set_lock", {"door": "front", "locked": False}, ctx)).content
    assert "pending_confirmation" in str(out) and "checked" not in str(out)  # unlocking still waits for a yes


async def test_scene_words_name_rooms_by_whole_words(ha, db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.scenes import Scenes

    house, home = ha
    scenes = Scenes(db, home)
    # before (plain 0.2.0): "Off: kitchen at off." ("it" was found inside "kitchen"); now whole words with the
    # setting off or on
    assert await scenes.answer("turn it off", "chat") is None  # "it" is not the kitchen: the model asks
    home.confirm_fn = lambda: True
    assert await scenes.answer("turn it off", "chat") is None
    assert house.calls == []
