"""Undo the last thing: lights, mode, thermostat, protocols, reminders and loops come back; nothing ever opens.

Pins the rule from basil/undo.py: an undo can lock and close, never unlock, open or disarm.
"""
from __future__ import annotations

import json

import pytest

from basil.cos.board import OpenLoops
from basil.cos.tools import register_cos_tools
from basil.hal.factory import Hardware
from basil.hal.simulator import SimulatedCameras, SimulatedHome, SimulatedSpeakers
from basil.security import ConfirmationManager
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.house import register_house_tools
from basil.tools.reminders import ReminderService, register_reminder_tools
from basil.undo import WINDOW_S, UndoJournal, _house_inverse, is_undo_request, register_undo_tools


class Clockwork:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def rig(db, bus, clock):  # type: ignore[no-untyped-def]
    home = SimulatedHome(bus, clock)
    hardware = Hardware(home, SimulatedCameras(bus, home), SimulatedSpeakers(bus), "simulator")
    reminders = ReminderService(db, bus, clock)
    loops = OpenLoops(db, bus)
    tick = Clockwork()
    tick.t = clock.now().timestamp()
    journal = UndoJournal(db, bus, home, reminders, loops, time_fn=tick)
    registry = ToolRegistry()
    cm = ConfirmationManager(None, 120)
    register_house_tools(registry, hardware, cm, journal=journal)
    register_reminder_tools(registry, reminders, journal=journal)
    register_cos_tools(registry, None, loops, journal=journal)  # type: ignore[arg-type]
    register_undo_tools(registry, journal)
    return {"home": home, "journal": journal, "registry": registry, "reminders": reminders, "loops": loops,
            "tick": tick, "cm": cm}


async def call(rig, name, args, source="voice", text="", turn="t1"):  # type: ignore[no-untyped-def]
    result = await rig["registry"].execute(name, args, ToolContext(session="s", source=source, user_text=text,
                                                                   turn_id=turn))
    assert not result.is_error, result.content
    return result.data


@pytest.mark.parametrize("text", ["undo", "Basil, undo that", "undo the last thing", "put it back", "Undo that please",
                                  "take that back"])
def test_undo_phrases_are_caught_offline(text):
    assert is_undo_request(text)


@pytest.mark.parametrize("text", ["how do I undo a git commit", "undo the lock", "don't undo that", ""])
def test_other_sentences_are_not_an_undo(text):
    assert not is_undo_request(text)


async def test_undo_puts_a_light_back(rig) -> None:  # type: ignore[no-untyped-def]
    await call(rig, "set_light", {"room": "kitchen", "on": True, "brightness": 40, "color": "blue"})
    assert rig["journal"].peek()["label"] == "kitchen light on"
    out = await call(rig, "undo_last", {})
    assert out["undone"] and "kitchen light back off" in out["text"]
    assert rig["home"].rooms["kitchen"]["light"]["on"] is False
    assert rig["journal"].peek() == {"available": False}  # undone once, not twice


async def test_undo_restores_an_on_light_with_its_brightness_and_colour(rig) -> None:  # type: ignore[no-untyped-def]
    await rig["home"].set_light("bedroom", True, 55, "purple")
    await call(rig, "set_light", {"room": "bedroom", "on": False})
    await call(rig, "undo_last", {})
    assert rig["home"].rooms["bedroom"]["light"] == {"on": True, "brightness": 55, "color": "purple"}


async def test_undo_house_mode_and_thermostat_newest_first(rig) -> None:  # type: ignore[no-untyped-def]
    await call(rig, "set_house_mode", {"mode": "night"})
    await call(rig, "set_thermostat", {"target_f": 64})
    first = await call(rig, "undo_last", {})
    assert "68°F" in first["text"] and rig["home"].thermostat["target_f"] == 68
    assert rig["home"].house_mode == "night"
    second = await call(rig, "undo_last", {})
    assert "home mode" in second["text"] and rig["home"].house_mode == "home"


async def test_undo_never_unlocks_after_a_lock(rig) -> None:  # type: ignore[no-untyped-def]
    await rig["home"].set_lock("front", False)
    await call(rig, "set_light", {"room": "porch", "on": True})
    await call(rig, "set_lock", {"door": "front", "locked": True})
    out = await call(rig, "undo_last", {})
    assert not out["undone"] and "never happens on an undo" in out["text"]
    assert rig["home"].locks["front"]["locked"] is True
    assert rig["home"].rooms["porch"]["light"]["on"] is True  # doesn't skip back to an older action either


async def test_undo_never_reopens_a_closed_garage(rig) -> None:  # type: ignore[no-untyped-def]
    await rig["home"].set_garage(True)
    await call(rig, "set_garage", {"open": False})
    out = await call(rig, "undo_last", {})
    assert not out["undone"] and rig["home"].garage["open"] is False


async def test_undoing_a_confirmed_unlock_only_locks_again(rig) -> None:  # type: ignore[no-untyped-def]
    pending = await call(rig, "set_lock", {"door": "back", "locked": False}, source="chat", turn="t1")
    await call(rig, "confirm_action", {"confirmation_id": pending["confirmation_id"]}, source="chat",
               text="yes", turn="t2")
    assert rig["home"].locks["back"]["locked"] is False
    out = await call(rig, "undo_last", {}, source="chat")
    assert out["undone"] and "back door locked again" in out["text"]
    assert rig["home"].locks["back"]["locked"] is True


async def test_a_forged_row_still_cannot_open_anything(rig) -> None:  # type: ignore[no-untyped-def]
    j = rig["journal"]
    await j.record("house", "forged", {"locks": {"front": {"locked": False}}, "garage": {"open": True}})
    out = await j.undo()
    assert not out["undone"] and rig["home"].locks["front"]["locked"] is True and rig["home"].garage["open"] is False
    await j.record("house", "forged 2", {"relock": ["front"], "reclose": "yes"})
    await j.undo()
    assert rig["home"].garage["open"] is False and rig["home"].locks["front"]["locked"] is True


def test_house_inverse_keeps_locks_out_of_the_way_back():
    before = {"rooms": {}, "locks": {"front": {"locked": False}}, "garage": {"open": True}, "mode": "home"}
    after = {"rooms": {}, "locks": {"front": {"locked": True}}, "garage": {"open": False}, "mode": "night"}
    inverse, held = _house_inverse(before, after)
    assert inverse == {"mode": "home"} and set(held) == {"the front door locked", "the garage closed"}


async def test_undo_a_protocol_puts_lights_back_but_leaves_doors_locked(rig) -> None:  # type: ignore[no-untyped-def]
    from basil import protocols

    await rig["home"].set_light("living_room", True, 70, "warm")
    await rig["home"].set_lock("front", False)
    j = rig["journal"]
    before = await j.snapshot()
    await protocols.run(protocols.PROTOCOLS["goodnight"], rig["home"], rig["home"].clock, source="voice")
    await j.record_house("goodnight protocol", before, source="voice")
    out = await j.undo()
    assert out["undone"] and rig["home"].rooms["living_room"]["light"]["on"] is True
    assert rig["home"].locks["front"]["locked"] is True
    assert "left the front door locked" in out["text"]


async def test_undo_cancels_a_reminder_and_restores_a_cancelled_one(rig) -> None:  # type: ignore[no-untyped-def]
    row = await call(rig, "set_reminder", {"text": "call the clerk", "when": "in 2 hours"})
    out = await call(rig, "undo_last", {})
    assert out["undone"] and rig["reminders"].get(row["id"])["status"] == "cancelled"
    row2 = await call(rig, "set_timer", {"minutes": 10, "label": "pasta"})
    await call(rig, "cancel_reminder", {"id": row2["id"]})
    out = await call(rig, "undo_last", {})
    assert out["undone"] and "pasta" in out["text"] and rig["reminders"].get(row2["id"])["status"] == "pending"


async def test_undo_reopens_a_closed_loop_and_drops_a_new_one(rig) -> None:  # type: ignore[no-untyped-def]
    loop = await rig["loops"].add("send Dana the brief", "Dana")
    await call(rig, "close_open_loop", {"id": loop["id"]})
    out = await call(rig, "undo_last", {})
    assert out["undone"] and rig["loops"].get(loop["id"])["status"] == "open"
    added = await call(rig, "add_open_loop", {"what": "return the drill"})
    await call(rig, "undo_last", {})
    assert rig["loops"].get(added["id"])["status"] == "dropped"


async def test_old_actions_fall_out_of_the_window(rig) -> None:  # type: ignore[no-untyped-def]
    await call(rig, "set_light", {"room": "kitchen", "on": True})
    rig["tick"].t += WINDOW_S + 60
    out = await call(rig, "undo_last", {})
    assert not out["undone"] and out["text"] == "Nothing recent to undo."
    assert rig["home"].rooms["kitchen"]["light"]["on"] is True


@pytest.mark.parametrize("source", ["autonomous", "scheduler", "skill", ""])
async def test_only_owner_can_ask_for_an_undo(rig, source) -> None:  # type: ignore[no-untyped-def]
    await call(rig, "set_light", {"room": "kitchen", "on": True})
    out = await call(rig, "undo_last", {}, source=source)
    assert not out["undone"] and rig["home"].rooms["kitchen"]["light"]["on"] is True


async def test_no_change_records_nothing_and_events_go_out(rig, recorder) -> None:  # type: ignore[no-untyped-def]
    await call(rig, "set_light", {"room": "kitchen", "on": False})  # already off
    assert rig["journal"].peek() == {"available": False}
    await call(rig, "set_light", {"room": "kitchen", "on": True})
    assert any(e.topic == "undo.recorded" for e in recorder.events)
    row = rig["journal"].db.one("SELECT inverse FROM undo_journal ORDER BY id DESC")
    assert json.loads(row["inverse"]) == {"lights": {"kitchen": {"on": False, "brightness": 80, "color": "warm"}}}


async def test_app_wires_voice_undo_and_the_rest_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        assert {"undo_last", "last_undoable"} <= set(app.registry.names())
        await app.run_protocol_text("goodnight protocol")
        assert (await app.chat("Basil, undo that", session="zz-test-undo", source="voice"))["protocol"]
        await app.registry.execute("set_light", {"room": "kitchen", "on": True},
                                   ToolContext(session="zz-test-undo", source="voice"))
        before = await app.chat("undo", session="zz-test-undo", source="autonomous")
        assert not before.get("protocol")  # background turns don't get the offline undo
        async with TestClient(TestServer(create_app(app))) as client:
            peek = await (await client.get("/api/undo")).json()
            assert peek["available"] and peek["label"] == "kitchen light on"
            done = await (await client.post("/api/undo", json={})).json()
            assert done["undone"] and app.hardware.home.rooms["kitchen"]["light"]["on"] is False
            # a notice's Undo names its entry: a newer action stays, and the same tap again undoes nothing
            ctx = ToolContext(session="zz-test-undo", source="voice")
            await app.registry.execute("set_light", {"room": "kitchen", "on": True}, ctx)
            older = app.undo.last()["id"]
            await app.registry.execute("set_light", {"room": "gym", "on": True}, ctx)
            done = await (await client.post("/api/undo", json={"id": older})).json()
            assert done["undone"] and app.hardware.home.rooms["gym"]["light"]["on"] is True
            again = await (await client.post("/api/undo", json={"id": older})).json()
            assert not again["undone"] and app.hardware.home.rooms["gym"]["light"]["on"] is True
            assert (await client.post("/api/undo", json={"id": "x"})).status == 400
    finally:
        await app.stop()
