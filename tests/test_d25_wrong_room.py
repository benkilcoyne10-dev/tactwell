"""No room named is never every room, and a scene names a room by whole words ("it" is not the kitchen)."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.hold import ASKED_ROOM
from basil.cos.instant import Instant
from basil.cos.scenes import plan
from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from basil.tools.reminders import ReminderService

TZ = ZoneInfo("America/Chicago")


async def test_no_room_named_asks_or_uses_the_stations_room(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    clock.freeze(datetime(2027, 1, 4, 19, 0, tzinfo=TZ))
    home = SimulatedHome(EventBus(), clock)
    inst = Instant(clock, db, ReminderService(db, EventBus(), clock), None, home, None, mode_fn=lambda: "live")
    before = {k: dict(r["light"]) for k, r in (await home.get_state())["rooms"].items() if "light" in r}
    for said in ("turn on the light", "lights on", "set the light to 50 percent"):
        assert (await inst.answer(said, True) or "").startswith("Which room:"), said
    assert {k: dict(r["light"]) for k, r in (await home.get_state())["rooms"].items() if "light" in r} == before
    room = next(iter(before))
    token = ASKED_ROOM.set(room)  # said to the station in that room
    try:
        assert await inst.answer("turn on the light", True) == f"Lights on: {room.replace('_', ' ')}."
    finally:
        ASKED_ROOM.reset(token)
    assert (await inst.answer("turn on all the lights", True) or "").startswith("Lights on:")  # every room


def test_a_scene_names_a_room_by_whole_words() -> None:
    rooms = {"kitchen": {"name": "Kitchen", "light": {"on": True}}, "office": {"name": "Office", "light": {"on": True}}}
    assert plan("off", "it", rooms) == []  # before: the kitchen ("it" is inside "kitchen")
    assert [s["room"] for s in plan("off", "kitchen", rooms)] == ["kitchen"]
