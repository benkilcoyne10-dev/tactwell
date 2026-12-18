"""Confirm what really happened: after a device command, read the device back and say what is true.

Off unless Basil → Settings → "Check devices after a command" is on (``switch.confirm_device_state``). With it on:

* every light, plug, thermostat, lock and garage command is followed by a fresh read of the device, with a short
  time limit (``LIMIT_S``). The reply says what that read shows: it worked, it did not answer, or it is still on
  (still off, still at the old level). A room with several lamps names the lamp that failed. Nothing is reported as
  done that the read-back didn't show.
* a light command with no room said ("turn off the light") in a house with lights in several rooms, and no room
  known for the screen or station that heard it, asks which room instead of guessing. A name that fits several
  rooms or lamps asks which one. A name that fits nothing asks too, with the rooms it has.

Standard library only. Home Assistant is read entity by entity over its REST API (``GET /api/states/<id>``); any
other house (the simulator, a Hue bridge) is read through its own ``get_state``. Locks, the garage, the alarm and
cameras keep the app's own confirmations: this module never sends a command, it only reads and words.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

SETTING = "switch.confirm_device_state"  # the Switchboard's override row; "on" (JSON) turns this on
LIMIT_S = 1.5  # the longest a read-back waits for the device to show the change
SLOW_LIMIT_S = {"lock": 5.0, "garage": 2.0}  # a Z-Wave lock can take seconds; a garage door shows "closing" at once
POLL_S = 0.1

OK, NO_ANSWER, UNCHANGED = "worked", "no_answer", "unchanged"
_ALL = re.compile(r"\b(?:all|every|everything|everywhere|whole house|house)\b")


def enabled(db: Any) -> bool:
    """The one setting. Anything unreadable counts as off."""
    try:
        raw = db.get_setting(SETTING, "") or ""
        return json.loads(raw) == "on" if raw else False
    except Exception:  # noqa: BLE001 - a closed or fresh database: off
        return False


def is_on(home: Any) -> bool:
    """True when the app tied this house to the setting and the setting is on."""
    try:  # read only what the app set; never wake a home's own attribute hook
        fn = object.__getattribute__(home, "confirm_fn")
    except AttributeError:
        return False
    try:
        return bool(fn()) if callable(fn) else False
    except Exception:  # noqa: BLE001
        return False


def said_all(text: str) -> bool:
    """"all the lights", "every light", "lights everywhere", "the whole house"."""
    return bool(_ALL.search(text.lower()))


# ------------------------------------------------------------------ what each device should read
@dataclass
class Lamp:
    entity: str
    name: str
    outcome: str = NO_ANSWER
    state: str | None = None


@dataclass
class Check:
    kind: str  # light, switch, thermostat, lock, garage
    key: str  # room, plug name, door, "thermostat", "garage"
    label: str  # "kitchen", "fan", "front door"
    want: dict[str, Any]
    lamps: list[Lamp] = field(default_factory=list)
    was_already: bool = False
    ms: float = 0.0

    @property
    def outcome(self) -> str:
        outs = {lamp.outcome for lamp in self.lamps}
        if not outs:
            return NO_ANSWER
        if outs == {OK}:
            return OK
        return UNCHANGED if outs == {UNCHANGED} else NO_ANSWER if OK not in outs else "partly"

    def to_dict(self) -> dict[str, Any]:
        return {"device": f"{self.kind}.{self.key}", "outcome": self.outcome, "checked_ms": round(self.ms),
                "lamps": [{"name": lamp.name, "outcome": lamp.outcome, "reads": lamp.state} for lamp in self.lamps]}


def _matches(kind: str, want: dict[str, Any], st: dict[str, Any]) -> bool:
    state, attrs = st.get("state"), st.get("attributes") or {}
    if kind in ("light", "switch"):
        if state not in ("on", "off"):
            return False
        if (state == "on") != bool(want.get("on")):
            return False
        pct = want.get("brightness")
        if kind == "light" and want.get("on") and pct is not None and isinstance(attrs.get("brightness"), (int, float)):
            return abs(round(attrs["brightness"] / 255 * 100) - int(pct)) <= 2
        return True
    if kind == "thermostat":
        target = attrs.get("temperature")
        return isinstance(target, (int, float)) and abs(float(target) - float(want.get("target_f", -999))) < 0.6
    if kind == "lock":
        return state == ("locked" if want.get("locked") else "unlocked")
    if kind == "garage":
        return state == ("open" if want.get("open") else "closed")
    return False


def _unreadable(st: dict[str, Any] | None) -> bool:
    return not st or st.get("state") in (None, "unavailable", "unknown")


def _name(entity: str, st: dict[str, Any] | None) -> str:
    friendly = str(((st or {}).get("attributes") or {}).get("friendly_name") or "").strip()
    return friendly.lower() if friendly else entity.split(".", 1)[-1].replace("_", " ")


def entities(home: Any, kind: str, key: str) -> list[str]:
    """The Home Assistant entity ids behind one of Basil's names; [] for a house without an entity map."""
    hmap = getattr(home, "map", None)
    if not isinstance(hmap, dict):
        return []
    if kind == "light":
        value = (hmap.get("rooms", {}).get(key) or {}).get("light")
        values = value if isinstance(value, list) else [value]
        return [v for v in values if isinstance(v, str) and v]
    if kind == "switch":
        value = (hmap.get("switches") or {}).get(key) or next(
            (v for k, v in (hmap.get("switches") or {}).items() if k.strip().lower().replace(" ", "_") == key), None)
        return [value] if isinstance(value, str) else []
    if kind == "thermostat":
        return [hmap["thermostat"]] if isinstance(hmap.get("thermostat"), str) else []
    if kind == "lock":
        value = (hmap.get("locks") or {}).get(key)
        return [value] if isinstance(value, str) else []
    if kind == "garage":
        return [hmap["garage"]] if isinstance(hmap.get("garage"), str) else []
    return []


async def _read_one(home: Any, entity: str, limit_s: float) -> dict[str, Any] | None:
    try:
        got = await asyncio.wait_for(home._get(f"/api/states/{entity}"), max(0.05, limit_s))
        return got if isinstance(got, dict) else None
    except Exception:  # noqa: BLE001 - no answer in time, gone (404) or unreachable: all "didn't answer"
        return None


async def _generic(home: Any, kind: str, key: str) -> dict[str, Any] | None:
    """A house with no entity map (the simulator, Hue): its own reading, in Home Assistant's words."""
    try:
        state = await home.get_state()
    except Exception:  # noqa: BLE001
        return None
    if state.get("connected") is False:
        return None
    if kind == "light":
        light = ((state.get("rooms") or {}).get(key) or {}).get("light") or {}
        if light.get("unreachable") or "on" not in light:
            return None
        return {"state": "on" if light.get("on") else "off",
                "attributes": {"brightness": round(int(light.get("brightness") or 0) * 255 / 100)}}
    if kind == "switch":
        plug = (state.get("switches") or {}).get(key)
        return None if not plug else {"state": "on" if plug.get("on") else "off", "attributes": {}}
    if kind == "thermostat":
        t = state.get("thermostat") or {}
        return {"state": t.get("mode"), "attributes": {"temperature": t.get("target_f")}} if t else None
    if kind == "lock":
        lock = (state.get("locks") or {}).get(key) or {}
        locked = lock.get("locked")
        return None if locked is None else {"state": "locked" if locked else "unlocked", "attributes": {}}
    if kind == "garage":
        g = state.get("garage") or {}
        return None if g.get("open") is None else {"state": "open" if g.get("open") else "closed", "attributes": {}}
    return None


async def read_back(home: Any, kind: str, key: str, want: dict[str, Any], label: str = "",
                    limit_s: float | None = None, poll_s: float = POLL_S,
                    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep
                    ) -> Check:
    """Read the device until it shows ``want`` or ``limit_s`` runs out. Every lamp of a room is read, so the one
    that failed is named even when the command skipped it."""
    started = clock()
    limit_s = SLOW_LIMIT_S.get(kind, LIMIT_S) if limit_s is None else limit_s
    check = Check(kind, key, label or key.replace("_", " "), dict(want))
    ids = entities(home, kind, key) if callable(getattr(home, "_get", None)) else []
    if not ids:  # no entity map: one reading for the whole device
        ids = [f"{kind}.{key}"]
        reader = lambda entity, left: _generic(home, kind, key)  # noqa: E731
    else:
        reader = lambda entity, left: _read_one(home, entity, left)  # noqa: E731
    check.lamps = [Lamp(e, e.split(".", 1)[-1].replace("_", " ")) for e in ids]
    pending = list(check.lamps)
    while pending:
        left = limit_s - (clock() - started)
        if left <= 0:
            break
        reads = await asyncio.gather(*(reader(lamp.entity, left) for lamp in pending))
        still: list[Lamp] = []
        for lamp, st in zip(pending, reads):
            if st is not None:
                lamp.name = _name(lamp.entity, st)
            lamp.state = None if st is None else st.get("state")
            if st is not None and _matches(kind, want, st):
                lamp.outcome = OK
                continue
            lamp.outcome = NO_ANSWER if _unreadable(st) else UNCHANGED
            if st is not None and _unreadable(st):
                continue  # it answered "unavailable": no use waiting for it
            still.append(lamp)
        pending = still
        if pending and limit_s - (clock() - started) > poll_s:
            await sleep(poll_s)
        elif pending:
            break
    check.ms = (clock() - started) * 1000
    return check


# ------------------------------------------------------------------ the words
def _how(check: Check) -> str:
    w = check.want
    if check.kind in ("light", "switch"):
        return f"at {w['brightness']}%" if check.kind == "light" and w.get("on") and w.get("brightness") else (
            "on" if w.get("on") else "off")
    if check.kind == "thermostat":
        return f"set to {round(float(w.get('target_f', 0)))}"
    if check.kind == "lock":
        return "locked" if w.get("locked") else "unlocked"
    return "open" if w.get("open") else "closed"


def _opposite(check: Check, lamp: Lamp) -> str:
    if lamp.state in ("locking", "unlocking", "closing", "opening"):
        return f"reads {lamp.state}, not {_how(check)} yet"
    if check.kind in ("light", "switch"):
        if lamp.state in ("on", "off") and (lamp.state == "on") == bool(check.want.get("on")):
            return f"is {lamp.state}, but not at {check.want.get('brightness')}%"
        return f"is still {lamp.state}"
    if check.kind == "thermostat":
        return "still shows the old setting"
    return f"still reads {lamp.state}"


def _noun(check: Check) -> str:
    return {"light": "light", "switch": "plug", "thermostat": "", "lock": "", "garage": "door"}[check.kind]


def _thing(check: Check) -> str:
    noun = _noun(check)
    if check.kind == "thermostat":
        return "the thermostat"
    if check.kind == "lock":
        return f"the {check.label}"
    if check.kind == "garage":
        return "the garage door"
    return f"the {check.label} {noun}".rstrip()


def words(checks: list[Check], skipped: list[str] | None = None) -> str:
    """One reply from the read-backs: what is true now, room by room. Never a yes the read didn't show."""
    parts: list[str] = []
    done = [c for c in checks if c.outcome == OK]
    if done:
        hows = {_how(c) for c in done}
        if all(c.was_already for c in done) and len(hows) == 1:
            parts.append(f"Already {hows.pop()}: {_list([c.label for c in done], 'and', 99)}.")
        elif len(done) > 1 and len(hows) == 1 and {c.kind for c in done} == {"light"}:
            parts.append(f"{hows.pop().capitalize()} now: {_list([c.label for c in done], 'and', 99)}.")
        else:
            parts.extend(f"{_thing(c)[0].upper()}{_thing(c)[1:]} is {_how(c)}." for c in done)
    for c in checks:
        if c.outcome == OK:
            continue
        if len(c.lamps) > 1:
            good = sum(lamp.outcome == OK for lamp in c.lamps)
            bad = [lamp for lamp in c.lamps if lamp.outcome != OK]
            why = "; ".join(f"the {lamp.name} " + ("didn't answer" if lamp.outcome == NO_ANSWER else _opposite(c, lamp))
                            for lamp in bad)
            parts.append(f"{c.label[0].upper()}{c.label[1:]}: {good} of {len(c.lamps)} lamps {_how(c)}; {why}.")
            continue
        if c.outcome == NO_ANSWER or not c.lamps:
            parts.append(f"I sent it, but {_thing(c)} didn't answer, so I can't say it's {_how(c)}.")
            continue
        parts.append(f"I sent it, but {_thing(c)} {_opposite(c, c.lamps[0])}.")
    for room in skipped or []:
        parts.append(f"The {room.replace('_', ' ')} light isn't responding, so nothing was sent there.")
    return " ".join(parts)


# ------------------------------------------------------------------ which room was meant
@dataclass
class Pick:
    rooms: list[str]
    ask: str = ""  # a question to ask instead of acting


def _lamp_names(home: Any, room: str) -> list[tuple[str, str]]:
    """(entity, friendly name) of a room's lamps from Home Assistant's last read; [] elsewhere."""
    states = getattr(home, "states", None)
    if not isinstance(states, dict):
        return []
    return [(e, _name(e, states.get(e))) for e in entities(home, "light", room)]


def _list(names: list[str], word: str = "or", cap: int = 5) -> str:
    names = [n.replace("_", " ") for n in names]
    if len(names) > cap:
        return ", ".join(names[:4]) + f" {word} {len(names) - 4} more"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {word} " + names[-1]


def pick_light_room(home: Any, said: str, text: str, rooms: dict[str, Any], lit: list[str],
                    asked_room: str | None = None) -> Pick:
    """The room a light command means, or the question to ask. ``said`` is the room words ("" for none), ``text``
    the whole command, ``rooms`` the house's rooms, ``lit`` the rooms with a light, ``asked_room`` the screen or
    station that heard it (a station named after a room counts as being in it)."""
    from .devicematch import match

    said = said.strip().lower()
    if said in ("all", "all the", "every", "everywhere", "house", "whole house", "the house") or (
            not said and said_all(text)):
        return Pick(list(lit))
    if not said:
        if len(lit) == 1:
            return Pick(list(lit))
        here = (asked_room or "").strip().lower().replace(" ", "_").replace("-", "_")
        if here in lit:
            return Pick([here])
        return Pick([], f"Which room: {_list(lit)}?")
    key = said.replace(" ", "_")
    exact = [r for r in rooms if r == key or str(rooms[r].get("name", "")).lower() == said or r.replace("_", " ") == said]
    if exact:
        return Pick(exact)
    pool = [{"entity_id": f"light.{r}", "name": r.replace("_", " ")} for r in lit]
    pool += [{"entity_id": f"light.{r}", "name": str(rooms[r].get("name") or "")} for r in lit if rooms[r].get("name")]
    pool += [{"entity_id": f"lamp.{r}|{e}", "name": n} for r in lit for e, n in _lamp_names(home, r)]
    found = match(said, pool)
    hits: list[tuple[str, str]] = []  # (room, lamp entity or "")
    for m in found["matches"]:
        dom, rest = m.split(".", 1)
        room, _, lamp = rest.partition("|")
        if (room, lamp) not in hits:
            hits.append((room, lamp))
    whole = {room for room, lamp in hits if not lamp}
    hits = [h for h in hits if not h[1] or h[0] not in whole]  # the room itself beats its own lamp
    if found["result"] == "one" and len(hits) == 1 and found["tier"] in (1, 2, 3, 4):
        room, lamp = hits[0]
        if not lamp or len(entities(home, "light", room)) == 1:
            return Pick([room])
        return Pick([], f"I switch the {room.replace('_', ' ')} light as one, all {len(entities(home, 'light', room))} "
                        f"lamps. Do you want the whole {room.replace('_', ' ')} light?")
    if hits and len(hits) > 1:
        names = [f"the {n}" for n in dict.fromkeys(
            (room.replace("_", " ") + " light") if not lamp else next(
                (n for e, n in _lamp_names(home, room) if e == lamp), lamp) for room, lamp in hits)]
        return Pick([], f"Which one: {_list(names[:4])}?")
    return Pick([], f"I have no light called {said}. Which room: {_list(lit)}?")


async def check_lights(home: Any, rooms: list[str], on: bool, pct: int | None, before: dict[str, Any],
                       limit_s: float | None = None) -> list[Check]:
    """Read back every room a light command went to, all at once."""
    want = {"on": on, **({"brightness": pct} if on and pct is not None else {})}

    async def one(room: str) -> Check:
        check = await read_back(home, "light", room, want, room.replace("_", " "), limit_s)
        light = (before.get(room) or {}).get("light") or {}
        check.was_already = (light.get("on") is on and not light.get("partly")
                             and (not on or pct is None or abs(int(light.get("brightness") or 0) - pct) <= 1))
        return check

    return list(await asyncio.gather(*(one(r) for r in rooms)))


SAY_NOTE = "This is the device read back after the command. Tell the user what 'say' says; never report more."


async def tool_result(home: Any, result: Any, kind: str, key: str, want: dict[str, Any], label: str = "") -> Any:
    """A house tool's result with the read-back added, for the model to word (``say`` is the plain truth)."""
    check = await read_back(home, kind, key, want, label or key.replace("_", " "))
    out = dict(result) if isinstance(result, dict) else {"result": result}
    return {**out, "checked": check.to_dict(), "say": words([check]), "note": SAY_NOTE}


async def tool_lights(home: Any, results: list[dict[str, Any]], on: bool, pct: int | None) -> dict[str, Any]:
    """set_light's results with every room that was sent read back, and the rooms that didn't answer at all named."""
    sent = [r["room"] for r in results if "error" not in r and r.get("room")]
    skipped = [r["room"] for r in results if "error" in r and r.get("room")]
    checks = await check_lights(home, sent, on, pct, {})
    return {"results": results, "checked": [c.to_dict() for c in checks], "say": words(checks, skipped),
            "note": SAY_NOTE}
