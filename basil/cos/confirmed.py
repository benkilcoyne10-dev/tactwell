"""Instant house commands that say what really happened (Settings → "Check devices after a command").

The instant lights, plug and thermostat commands (cos/instant.py) hand over to these while the setting is on: the
same command goes out the same way, then the device is read back (hal/readback.py) and the reply is what the read
shows. "Turn off the light" in a house with lights in several rooms asks which room unless the screen or station
that heard it is named after one. Locks, the alarm and the garage are never touched from here.
"""
from __future__ import annotations

from typing import Any

from .. import measure
from ..hal import readback
from ..hal.offline import NotResponding
from ..memory.store import light_action


def _asked_room() -> str | None:
    from .hold import ASKED_ROOM

    return ASKED_ROOM.get()


async def lights(inst: Any, room: str, on: bool, pct: int | None, text: str, state: dict[str, Any]) -> str:
    rooms: dict[str, Any] = state.get("rooms") or {}
    lit = [r for r in await inst.home.light_ids() if r in rooms]
    if not lit:
        return "No lights are set up yet."
    pick = readback.pick_light_room(inst.home, room, text, rooms, lit, _asked_room())
    if pick.ask:
        measure.note("house", "unknown")
        return pick.ask
    targets = [r for r in pick.rooms if r in lit]
    if not targets:
        return f"There's no light set up for {room}."
    before = await inst.undo.snapshot() if inst.undo is not None else None
    silent: list[str] = []
    sent: list[str] = []
    for r in targets:
        try:
            await inst.home.set_light(r, on=on, brightness=pct if on else None, source="voice")
        except NotResponding:  # every bulb of the room unavailable: nothing was sent there
            silent.append(r)
            continue
        sent.append(r)
        if inst.memory is not None:
            inst.memory.log_action(f"light.{r}", light_action(on, pct), source="voice")
    if inst.undo is not None and sent:
        await inst.undo.record_house(f"lights {'on' if on else 'off'}", before, source="voice")
    checks = await readback.check_lights(inst.home, sent, on, pct, rooms)
    measure.note("house", "success" if sent and all(c.outcome == readback.OK for c in checks) and not silent
                 else "failure")
    return readback.words(checks, silent) + inst._tail()


async def plug(inst: Any, key: str, on: bool, state: dict[str, Any]) -> str:
    before = await inst.undo.snapshot() if inst.undo is not None else None
    already = state["switches"][key].get("on") is on
    await inst.home.set_switch(key, on, source="voice")
    if inst.undo is not None:
        await inst.undo.record_house(f"{key.replace('_', ' ')} plug {'on' if on else 'off'}", before, source="voice")
    check = await readback.read_back(inst.home, "switch", key, {"on": on}, key.replace("_", " "))
    check.was_already = already
    measure.note("house", "success" if check.outcome == readback.OK else "failure")
    return readback.words([check]) + inst._tail()


async def thermostat(inst: Any, deg: int) -> str:
    before = await inst.undo.snapshot() if inst.undo is not None else None
    await inst.home.set_thermostat(target_f=float(deg), source="voice")
    if inst.memory is not None:
        inst.memory.log_action("thermostat", f"{deg}F", source="voice")
    if inst.undo is not None:
        await inst.undo.record_house(f"thermostat to {deg}", before, source="voice")
    check = await readback.read_back(inst.home, "thermostat", "thermostat", {"target_f": float(deg)}, "thermostat")
    measure.note("house", "success" if check.outcome == readback.OK else "failure")
    return readback.words([check]) + inst._tail()
