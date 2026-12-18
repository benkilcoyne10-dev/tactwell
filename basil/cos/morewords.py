"""More ways to say a house command, read in code so they work with the model stopped or the internet down.

Part of Settings -> "Check devices after a command" (off by default): "shut off the kitchen light", "kill the bathroom
light", "put the porch light on", "turn on the bedroom lamp", "brighten the bathroom light to 100%", "turn the kitchen
light off now", "shut off the kettle", "put the thermostat at 69", "make it 71 degrees in here", and the safe direction
for doors: "lock the front door", "lock the doors", "close the garage". Unlocking and opening are never read here; they
stay with the model and their confirmation. "Turn on the plug" with several plugs and "dim it" ask which one.
A delay ("in ten minutes") or a question never matches.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from .. import measure
from ..hal import readback

_ROOM1 = r"(?:the |all (?:the )?)?(?:(?P<room1>[a-z ]{2,30}?) )?"
_ROOM2 = r"(?: in (?:the )?(?P<room2>[a-z ]{2,30}?))?"
_LIGHT = r"(?:lights?|lamps?)"
_NOW = r"(?: now| right now)?"
_MORE_LIGHTS = [re.compile(p) for p in (
    rf"^(?:shut|switch|turn|flip|put) (?P<on>on|off) {_ROOM1}{_LIGHT}{_ROOM2}{_NOW}$",
    rf"^(?:shut|switch|turn|flip|put) {_ROOM1}{_LIGHT} (?P<on>on|off){_ROOM2}{_NOW}$",
    rf"^(?:{_ROOM1[:-1]}){_LIGHT} (?P<on>on|off){_ROOM2}{_NOW}$",
    rf"^(?P<kill>kill) {_ROOM1}{_LIGHT}{_ROOM2}{_NOW}$",
    rf"^(?:dim|set|turn|put|brighten) {_ROOM1}{_LIGHT}{_ROOM2} (?:to |down to |up to |at )?(?P<pct>\d{{1,3}}) ?(?:%|percent)$",
)]
_LATER = re.compile(r"\b(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|tonight|tomorrow|later|bit|while|moment)\b")
_MORE_PLUG = re.compile(r"^shut (?:(?P<on>off) (?:the )?(?P<name>[a-z ]{2,30})|(?:the )?(?P<name2>[a-z ]{2,30}?) (?P<on2>off))$")
_MORE_THERMO = re.compile(r"^(?:(?:set|turn|put) (?:the )?(?:heat|heating|thermostat|temperature|temp)(?: up| down)? "
                          r"at (?P<deg>\d{2})(?: degrees)?|make it (?P<deg2>\d{2}) degrees(?: in here| inside)?)$")
# the safe direction only: locking and closing. Unlocking and opening stay with the model and their confirmation.
_LOCK = re.compile(r"^lock (?:the |all (?:the )?|both (?:the )?)?(?:(?P<door>[a-z ]{2,20}?) )?(?P<many>doors|door)$")
_CLOSE_GARAGE = re.compile(r"^(?:close|shut) (?:the )?garage(?: door)?$")
_PLUG_WORDS = {"plug", "the plug", "outlet", "socket", "smart plug"}
_DIM_IT = re.compile(r"^dim (?:it|that|this)(?: down)?(?: to (?:\d{1,3}) ?(?:%|percent))?$")


def parse_light(t: str) -> tuple[str, bool, int | None] | None:
    """(room words, on, level) for a light command said one of the ways above, else None."""
    for rx in _MORE_LIGHTS:
        m = rx.match(t)
        if not m:
            continue
        g = m.groupdict()
        room = (g.get("room1") or g.get("room2") or "").strip()
        if _LATER.search(room):
            return None
        if g.get("pct") is not None:
            pct = min(100, int(g["pct"]))
            return room, pct > 0, pct
        return room, not g.get("kill") and (g.get("on") or "on") == "on", None
    return None


def parse_plug(t: str) -> tuple[str, bool] | None:
    m = _MORE_PLUG.match(t)
    return (m.group("name") or m.group("name2"), False) if m else None


def parse_thermostat(t: str) -> int | None:
    m = _MORE_THERMO.match(t)
    return int(m.group("deg") or m.group("deg2")) if m else None


async def safe_direction(inst: Any, t: str) -> str | None:
    """"lock the front door", "lock the doors", "close the garage": done in code, read back. None for anything else."""
    m = _LOCK.match(t)
    if m:
        return await lock(inst, (m.group("door") or "").strip(), m.group("many") == "doors")
    if _CLOSE_GARAGE.match(t):
        return await close_garage(inst)
    return None


async def ask_which(inst: Any, t: str) -> str | None:
    """"turn on the plug" with several plugs, "dim it" with no light named: ask, never guess."""
    m = re.match(r"^(?:turn|switch) (?:on|off) (?P<name>.+)$|^(?:turn|switch) (?P<name2>.+) (?:on|off)$", t)
    name = (m.group("name") or m.group("name2")) if m else ""
    if name in _PLUG_WORDS:
        plugs = sorted(((await inst.home.get_state()).get("switches") or {}))
        if len(plugs) > 1:
            return f"Which plug: {readback._list(plugs)}?"
    if _DIM_IT.match(t):
        lit = await inst.home.light_ids()
        if len(lit) > 1:
            return f"Which light: {readback._list(lit)}?"
    return None


async def lock(inst: Any, door: str, many: bool) -> str | None:
    state = await inst.home.get_state()
    locks = state.get("locks") or {}
    if not locks:
        return None
    if door in ("", "all", "both") and (many or len(locks) == 1):
        keys = list(locks)
    else:
        keys = [k for k, d in locks.items() if door in (k.replace("_", " "), str(d.get("name") or "").lower().removesuffix(" door"))]
        if not keys:
            names = [str(d.get("name") or k).lower() for k, d in locks.items()]
            return f"Which door: {readback._list(names)}?" if not door else (
                f"I have no lock on a {door} door. Which door: {readback._list(names)}?")
    before = await inst.undo.snapshot() if inst.undo is not None else None
    for k in keys:
        await inst.home.set_lock(k, True, source="voice")
        if inst.memory is not None:
            inst.memory.log_action(f"lock.{k}", "locked", source="voice")
    if inst.undo is not None:
        await inst.undo.record_house("lock the doors" if len(keys) > 1 else f"lock the {keys[0]} door", before,
                                     source="voice")
    checks = list(await asyncio.gather(*(readback.read_back(
        inst.home, "lock", k, {"locked": True}, str(locks[k].get("name") or f"{k} door").lower()) for k in keys)))
    measure.note("house", "success" if all(c.outcome == readback.OK for c in checks) else "failure")
    return readback.words(checks) + inst._tail()


async def close_garage(inst: Any) -> str | None:
    garage = (await inst.home.get_state()).get("garage") or {}
    if garage.get("available") is False:
        return None
    before = await inst.undo.snapshot() if inst.undo is not None else None
    await inst.home.set_garage(False, source="voice")
    if inst.memory is not None:
        inst.memory.log_action("garage", "closed", source="voice")
    if inst.undo is not None:
        await inst.undo.record_house("close the garage", before, source="voice")
    check = await readback.read_back(inst.home, "garage", "garage", {"open": False}, "garage door")
    measure.note("house", "success" if check.outcome == readback.OK else "failure")
    return readback.words([check]) + inst._tail()


async def answer(inst: Any, t: str, follow_up: bool = False) -> tuple[str, str] | None:
    """The instant path's hook: (reply, name) for a command said one of the ways above, while the setting is on.
    ``follow_up``: the sentence answers a question just asked, so it is left to the model."""
    if follow_up or not readback.is_on(inst.home):
        return None
    said = parse_light(t)  # "shut off the kitchen light", "turn on the bedroom lamp"
    if said:
        return await inst._lights(*said, t), "lights"
    plug = parse_plug(t)  # "shut off the kettle"
    if plug and (reply := await inst._plug(*plug)):
        return reply, "plug"
    deg = parse_thermostat(t)  # "put the thermostat at 69"
    if deg is not None:
        return await inst._thermostat(deg), "thermostat"
    reply = await safe_direction(inst, t)  # "lock the front door", "close the garage": never unlocks or opens
    if reply:
        return reply, "doors"
    reply = await ask_which(inst, t)  # "turn on the plug" with three plugs, "dim it"
    return (reply, "lights") if reply else None
