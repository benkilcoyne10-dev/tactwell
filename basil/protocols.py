"""Protocols: named routines you trigger by name ("Basil, goodnight protocol"), JARVIS-style.

Each one is a fixed list of safe steps: lock doors, close the garage, lights, house mode.
None can unlock or open anything; those always need you to confirm. Protocols run straight
from the voice pipeline without a model call, so they're instant, work offline, and cost
nothing. Basil reports back what it did in one line.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .hal.base import normalize_key

log = logging.getLogger(__name__)


@dataclass
class Protocol:
    key: str
    name: str
    icon: str
    summary: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    aliases: tuple[str, ...] = ()


PROTOCOLS: dict[str, Protocol] = {p.key: p for p in [
    Protocol("goodnight", "Goodnight", "moon",
             "Lock up, close the garage, lights out (bedroom low), lamps off, night mode, then a read-only door check.", [
        {"do": "lock_all"}, {"do": "garage_closed"}, {"do": "lights_off", "except": ["bedroom"]},
        {"do": "light", "room": "bedroom", "on": True, "brightness": 12, "color": "warm"}, {"do": "plugs_off"},
        {"do": "mode", "mode": "night"}, {"do": "door_check"},
    ], ("bedtime", "good night", "night")),
    Protocol("leaving", "Leaving", "away", "Lock up, close the garage, lights off, away mode.", [
        {"do": "lock_all"}, {"do": "garage_closed"}, {"do": "lights_off"}, {"do": "mode", "mode": "away"},
    ], ("away", "heading out", "out")),
    Protocol("home", "Home", "home", "Home mode, and the main lights on if it's dark.", [
        {"do": "mode", "mode": "home"},
        {"do": "light", "room": "living_room", "on": True, "brightness": 70, "color": "warm", "if_dark": True},
        {"do": "light", "room": "kitchen", "on": True, "brightness": 80, "color": "white", "if_dark": True},
    ], ("arrival", "welcome", "i'm home")),
    Protocol("lockdown", "Lockdown", "shield", "Lock every door, close the garage, porch light on.", [
        {"do": "lock_all"}, {"do": "garage_closed"}, {"do": "light", "room": "porch", "on": True, "brightness": 100},
    ], ("security", "secure the house", "lock down")),
    Protocol("morning", "Morning", "sun", "Sunrise in the bedroom over 10 minutes, then home mode and your briefing.", [
        {"do": "ramp", "room": "bedroom", "minutes": 10}, {"do": "mode", "mode": "home"}, {"do": "briefing"},
    ], ("wake up", "sunrise", "good morning", "wake")),
    Protocol("training", "Training", "gym", "Home gym bright for a client session, porch light on.", [
        {"do": "light", "room": "gym", "on": True, "brightness": 100, "color": "daylight"},
        {"do": "light", "room": "porch", "on": True, "brightness": 80},
    ], ("gym", "session", "client")),
]}

_STATUS = {"status", "status report", "sitrep", "system status", "house status", "report", "give me a status report",
           "what's the status", "whats the status", "status update"}


_ACK = {"got it", "i got it", "i'm on it", "im on it", "on it", "i know", "noted", "acknowledged", "ok got it",
        "okay got it", "leave it", "it's fine", "its fine", "that's fine", "thats fine", "i'll handle it", "ill handle it"}


def is_acknowledgement(text: str) -> bool:
    norm = re.sub(r"[^a-z' ]+", " ", text.lower()).strip()
    return re.sub(r"\s+", " ", norm) in _ACK


# "snooze that for an hour": the alert just said (Dec 8, alert manager). An alarm's snooze isn't this, and
# "snooze garage alerts for an hour" names an area: that's the snooze_alerts tool (basil/autonomy/snooze.py).
_SNOOZE = re.compile(r"^(?:hey )?(?:basil )?snooze(?: (?:it|that|this|them|those|the alerts?|alerts?|that alert|this alert))?"
                     r"(?: for (?P<n>an?|one|two|three|four|five|six|\d{1,3}) ?(?P<unit>hours?|hrs?|minutes?|mins?))?"
                     r"(?: please)?$")
_SNOOZE_N = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def snooze_request(text: str) -> int | None:
    """Seconds to snooze the alert for ("snooze that" is an hour), or None when it isn't an alert snooze."""
    norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", (text or "").lower())).strip()
    m = _SNOOZE.match(norm)
    if not m:
        return None
    if not m["n"]:
        return 3600
    n = int(m["n"]) if m["n"].isdigit() else _SNOOZE_N[m["n"]]
    seconds = n * (3600 if m["unit"].startswith("h") else 60)
    return seconds if 0 < seconds <= 24 * 3600 else None


def snooze_span(seconds: int) -> str:
    """3600 -> "an hour", 1800 -> "30 minutes", 7200 -> "2 hours"."""
    if seconds % 3600 == 0:
        hours = seconds // 3600
        return "an hour" if hours == 1 else f"{hours} hours"
    minutes = max(1, round(seconds / 60))
    return "a minute" if minutes == 1 else f"{minutes} minutes"


_NEXT_MOVE = {"what's next", "whats next", "what's my next move", "whats my next move", "next move",
              "what should i do next", "what's my one move", "whats my one move", "one move", "basil what's next",
              "basil whats next", "what's the next step", "whats the next step", "what's my next step",
              "whats my next step", "next step"}


def is_next_move_request(text: str) -> bool:
    norm = re.sub(r"[^a-z' ]+", " ", text.lower()).strip()
    return re.sub(r"\s+", " ", norm) in _NEXT_MOVE


def is_status_request(text: str) -> bool:
    norm = re.sub(r"[^a-z' ]+", " ", text.lower()).strip()
    return re.sub(r"\s+", " ", norm) in _STATUS


_CALL = re.compile(r"^(?:engage |run |start |activate |initiate )?(?:the )?(.+?)(?: protocol)$")


def match(text: str) -> Protocol | None:
    """'goodnight protocol', 'engage leaving protocol', 'run the lockdown protocol' -> Protocol."""
    norm = re.sub(r"[^a-z' ]+", " ", text.lower()).strip()
    norm = re.sub(r"\s+", " ", norm)
    m = _CALL.match(norm)
    if not m:
        return None
    word = m.group(1).strip()
    for p in PROTOCOLS.values():
        if word == p.key or word == p.name.lower() or word in p.aliases:
            return p
    return None


_ramps: dict[str, Any] = {}


async def _sunrise(home: Any, room: str, minutes: float, then: list[dict[str, Any]], hooks: dict[str, Any],
                   source: str, step_s: float = 20.0) -> None:
    """Bring a light up from barely-on warm to full daylight, then run the steps that follow."""
    steps = max(3, int(minutes * 60 / step_s))
    missed = 0
    seen_on = False
    for i in range(steps + 1):
        if i:
            try:
                on = (await home.get_state())["rooms"][room]["light"]["on"]
            except Exception:  # noqa: BLE001 - an unreadable house doesn't end the morning
                on = None
            # off after being on means someone switched it off: leave it, keep the time of the steps after.
            # shortcut: only "off" ends the ramp (bulbs report brightness unevenly); a dimmed light is raised again
            if on is False and seen_on:
                log.info("sunrise: the %s light was turned off, so the ramp ends", room)
                await asyncio.sleep(minutes * 60 / steps * (steps - i))
                break
            seen_on = seen_on or bool(on)
        frac = i / steps
        brightness = max(1, int(1 + 99 * frac ** 1.8))  # slow start, like real dawn
        color = "warm" if frac < 0.55 else "white" if frac < 0.9 else "daylight"
        try:
            await home.set_light(room, True, brightness, color, source=source)
        except Exception as exc:  # noqa: BLE001 - one blip never costs the rest of the morning
            missed += 1
            if missed == 1:
                log.warning("sunrise: the %s light didn't take a step (%s); carrying on", room, exc)
        if i < steps:
            await asyncio.sleep(minutes * 60 / steps)
    for step in then:
        try:
            if step["do"] == "mode":
                await home.set_house_mode(step["mode"], source=source)
            elif step["do"] == "briefing" and hooks.get("briefing"):
                await hooks["briefing"]()
        except Exception:  # noqa: BLE001 - the briefing still comes if the house doesn't answer
            log.exception("the step after the sunrise failed: %s", step["do"])


async def run(protocol: Protocol, home: Any, clock: Any, source: str = "protocol",
              hooks: dict[str, Any] | None = None) -> dict[str, Any]:
    hooks = hooks or {}
    state = await home.get_state()
    dark = clock.now().hour >= 17 or clock.now().hour < 7
    done: list[str] = []
    failed: list[str] = []
    checked: list[str] = []  # read-only findings, said after what was done

    async def attempt(label: str, coro: Any) -> None:
        try:
            await coro
            done.append(label)
        except Exception as exc:  # noqa: BLE001  (one broken device mustn't stop the rest)
            failed.append(f"{label} ({exc})")

    offline = state.get("connected") is False  # an empty house would read as "doors already locked"
    for index, step in enumerate(protocol.steps):
        kind = step["do"]
        if offline and kind != "briefing":
            if not failed:
                failed.append("anything in the house (it isn't connected)")
            continue
        if kind == "ramp":  # runs in the background; the steps after it wait for the sunrise to finish
            old = _ramps.pop(step["room"], None)
            if old is not None:
                old.cancel()
            _ramps[step["room"]] = asyncio.get_running_loop().create_task(
                _sunrise(home, step["room"], float(hooks.get("ramp_minutes", step["minutes"])), protocol.steps[index + 1:],
                         hooks, source), name=f"sunrise-{step['room']}")
            done.append(f"{step['room'].replace('_', ' ')} sunrise over {int(step['minutes'])} minutes, then your briefing")
            break
        if kind == "briefing":
            if hooks.get("briefing"):
                await attempt("briefing", hooks["briefing"]())
            continue
        if kind == "lock_all":
            open_doors = [d for d, info in state.get("locks", {}).items() if not info.get("locked")]
            for door in open_doors:
                await attempt(f"{door} door locked", home.set_lock(door, True, source=source))
            if not open_doors:
                done.append("doors already locked" if state.get("locks") else "no door locks I can read")
        elif kind == "garage_closed":
            garage = state.get("garage", {})
            if garage.get("open") is False and garage.get("available", True):
                done.append("garage already closed")
            elif garage.get("available", True):  # open, or unreadable: closing is the safe way
                await attempt("garage closed", home.set_garage(False, source=source))
        elif kind == "lights_off":
            keep = set(step.get("except", []))
            on = [r for r, info in state.get("rooms", {}).items() if info.get("light", {}).get("on") and r not in keep]
            for room in on:
                await attempt(f"{room.replace('_', ' ')} light off", home.set_light(room, False, source=source))
            done.append("lights off" if on else "lights already off")
        elif kind == "light":
            if step.get("if_dark") and not dark:
                continue
            if step["room"] not in state.get("rooms", {}) or state["rooms"][step["room"]].get("no_light"):
                continue  # a room with no bulb (the user's bedroom has only a motion sensor) is not a failure
            await attempt(f"{step['room'].replace('_', ' ')} light {step.get('brightness', '')}%".replace(" %", ""),
                          home.set_light(step["room"], step.get("on", True), step.get("brightness"), step.get("color"),
                                         source=source))
        elif kind == "plugs_off":  # the plugs named in the map's "goodnight_off", e.g. {"plug 4": "office lamp"}
            plugs = hooks.get("goodnight_plugs") or {}
            switches = state.get("switches", {})
            for name, label in (plugs.items() if isinstance(plugs, dict) else ((n, n) for n in plugs)):
                if switches.get(normalize_key(name), {}).get("on"):
                    await attempt(f"{label} off", home.set_switch(name, False, source=source))
        elif kind == "door_check":  # read-only: says what the contact sensors read, never changes a door
            doors = state.get("doors", {})
            opened = [str(info.get("name") or d).lower() for d, info in doors.items() if info.get("open")]
            if opened:
                checked.append(" and ".join(opened) + (" read open" if len(opened) > 1 else " reads open"))
            elif doors:
                checked.append("doors read closed")
        elif kind == "mode":
            if state.get("mode") != step["mode"]:
                await attempt(f"{step['mode']} mode", home.set_house_mode(step["mode"], source=source))
            else:
                done.append(f"already in {step['mode']} mode")
    # A single tidy line, like a status readout
    collapsed = [d for d in done if not d.endswith(" light off")]
    if any(d.endswith(" light off") for d in done) and "lights off" not in collapsed:
        collapsed.append("lights off")
    line = f"{protocol.name} protocol engaged."
    if collapsed:
        line += " " + ", ".join(collapsed).capitalize() + "."
    if checked:
        line += " " + ", ".join(checked).capitalize() + "."
    if failed:
        line += " Couldn't do: " + "; ".join(failed) + "."
    return {"protocol": protocol.key, "text": line, "done": done, "failed": failed, "checked": checked}


class WakeUp:
    """Starts the Morning protocol at BASIL_WAKE_TIME on the chosen days (off when no time is set)."""

    DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

    def __init__(self, clock: Any, db: Any, wake_time: str, days: str, start: Any, is_away: Any = None) -> None:
        self.clock, self.db, self.wake_time, self.start_fn, self.is_away = clock, db, wake_time.strip(), start, is_away
        picked = days.strip().lower() or "mon-fri"
        if "-" in picked:
            ends = [x.strip()[:3] for x in picked.split("-", 1)]
            if all(x in self.DAYS for x in ends):
                a, b = (self.DAYS.index(x) for x in ends)
                self.days = set(self.DAYS[a:b + 1])
            else:
                self.days = set()
        else:
            self.days = {d.strip()[:3] for d in picked.split(",") if d.strip()[:3] in self.DAYS}
        if self.wake_time and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d(:\d\d)?", self.wake_time):
            log.warning("the wake time %r isn't a time like 06:45: no wake-up until it is", self.wake_time)
            self.wake_time = ""
        if self.wake_time and not self.days:
            log.warning("the wake days %r name no day: no wake-up until they do", days)
        self._task: Any = None

    def due(self) -> bool:
        if not self.wake_time:
            return False
        now = self.clock.now()
        hour, minute = (int(x) for x in self.wake_time.split(":")[:2])
        if self.DAYS[now.weekday()] not in self.days or not 0 <= (now.hour * 60 + now.minute) - (hour * 60 + minute) < 15:
            return False
        if self.is_away is not None and self.is_away():
            return False  # nobody to wake
        return self.db.get_setting("wake.last", "") != now.date().isoformat()

    async def tick(self) -> bool:
        if not self.due():
            return False
        self.db.set_setting("wake.last", self.clock.now().date().isoformat())
        await self.start_fn()
        return True

    def start(self, interval: float = 30.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("the wake-up failed")
                await asyncio.sleep(interval)

        if self.wake_time:
            self._task = asyncio.get_running_loop().create_task(loop(), name="wake-up")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_tools(registry: Any, home: Any, clock: Any, bus: Any, hooks: dict[str, Any] | None = None,
                   journal: Any = None, skip: tuple[str, ...] = ()) -> None:
    from .skills.registry import Tool, ToolContext, obj_schema

    offered = {k: p for k, p in PROTOCOLS.items() if k not in skip}

    async def run_protocol(a: dict[str, Any], c: ToolContext) -> Any:
        p = offered.get(str(a.get("name", "")).lower())
        if p is None:
            return {"error": f"no protocol called {a.get('name')!r}", "available": list(offered)}
        before = await journal.snapshot() if journal is not None else None
        result = await run(p, home, clock, source=c.source, hooks=hooks)
        if journal is not None:  # "undo" puts the lights and mode back (never unlocks what it locked)
            await journal.record_house(f"{p.key} protocol", before, source=c.source)
        await bus.publish("protocol.ran", result)
        return result

    registry.register(Tool("run_protocol", "Run a named house protocol: " + "; ".join(
        f"{p.key} ({p.summary})" for p in offered.values()) + ". Only safe steps; never unlocks or opens.",
        obj_schema({"name": {"type": "string", "enum": list(offered)}}, ["name"]), run_protocol, category="house"))
