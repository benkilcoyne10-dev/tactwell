"""Is the user alone in the house right now? One answer, ``Alone.read(room)``, from what the house already knows.

A shared voice station may be personal only while the user is alone. So a station is personal
only when every signal that can speak says alone, and discreet (answer and stop) on any doubt:

* presence: the user is home (a voice at home while they're away isn't theirs);
* guest mode ("we have company") is off;
* Home Assistant ``person.*`` entities: no more than one person home;
* motion: no other room has motion right now;
* Bluetooth: no phone but theirs is connected to this PC;
* the station mics: no speech that wasn't for Basil in the last 15 minutes (a guest, a call, a TV);
* the calendar: nothing today that reads as visitors.

A signal that isn't wired (no motion sensors, no calendar) is left out. A wired signal that can't be read, or raises,
counts as doubt. With nothing that can speak about other people, the answer is unknown, which is discreet. The reason
goes to the debug log and is never spoken.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)

OVERHEARD_S = 15 * 60
CALENDAR_CACHE_S = 15 * 60
CALENDAR_WAIT_S = 1.0  # a spoken turn never waits longer than this on the calendar
SKIP = "n/a"  # this signal isn't wired here
ABOUT_OTHERS = ("people", "motion", "bluetooth", "calendar")  # at least one of these has to say alone
VISITORS = re.compile(r"\b(guests?|visit(?:s|ing|ors?)?|company|hosting|party|staying|in town|coming over|sleepover|"
                      r"cleaners?|contractor|plumber|electrician|sitter|showing|open house)\b", re.I)


class Alone:
    def __init__(self, clock: Any, presence: Any = None, guest: Any = None, home: Any = None, bluetooth: Any = None,
                 voice: Any = None, google: Any = None, time_fn: Any = time.time) -> None:
        self.clock, self.presence, self.guest, self.home = clock, presence, guest, home
        self.bluetooth, self.voice, self.google, self._time = bluetooth, voice, google, time_fn
        self._calendar: tuple[float, Any] = (0.0, None)

    # each signal: True (alone, as far as it can tell), False (someone else), None (can't tell), SKIP (not wired)
    def _presence(self) -> Any:
        if self.presence is None:
            return SKIP
        return {"home": True, "away": False}.get(getattr(self.presence, "state", ""))

    def _guest(self) -> Any:
        return SKIP if self.guest is None else not self.guest.status()["on"]

    def _people(self) -> Any:
        states = getattr(self.home, "states", None) or {}
        people = [str(s.get("state", "")) for key, s in states.items() if str(key).startswith("person.")]
        if not people:
            return SKIP
        if any(p in ("unknown", "unavailable", "") for p in people):
            return None
        return people.count("home") <= 1

    async def _motion(self, room: str | None) -> Any:
        if self.home is None:
            return SKIP
        state = await self.home.get_state()
        if state.get("connected") is False:
            return None
        rooms = {k: r for k, r in (state.get("rooms") or {}).items() if r.get("motion") or r.get("last_motion")}
        if not rooms:
            return SKIP
        busy = [k for k, r in rooms.items() if r.get("motion") and k != room]
        return len(busy) <= (0 if room in rooms else 1)  # with no sensor where they're talking, one busy room is theirs

    def _bluetooth(self) -> Any:
        bt = self.bluetooth
        if bt is None or not bt.available:
            return SKIP
        if bt.error:
            return None
        mine = bt.phone()
        return not [d for d in bt.connected() if d.get("kind") == "phone" and d is not mine]

    def _heard(self) -> Any:
        if self.voice is None:
            return SKIP
        return self._time() - float(getattr(self.voice, "overheard_at", 0.0) or 0.0) > OVERHEARD_S

    async def _visitors(self) -> Any:
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return SKIP
        at, value = self._calendar
        if self._time() - at < CALENDAR_CACHE_S:
            return value
        now = self.clock.now()
        start = datetime.combine(now.date(), datetime.min.time(), tzinfo=now.tzinfo)
        events = await asyncio.wait_for(self.google.events(start, start + timedelta(days=1)), CALENDAR_WAIT_S)
        value = not any(VISITORS.search(str(e.get("title", ""))) for e in events)
        self._calendar = (self._time(), value)
        return value

    async def read(self, room: str | None = None) -> dict[str, Any]:
        """``{"alone": bool, "reason": str, "signals": {...}}``. ``alone`` is True only when nothing says otherwise."""
        signals: dict[str, Any] = {}
        for name, fn in (("presence", self._presence), ("guest", self._guest), ("people", self._people),
                         ("motion", lambda: self._motion(room)), ("bluetooth", self._bluetooth),
                         ("heard", self._heard), ("calendar", self._visitors)):
            try:
                value = fn()
                signals[name] = await value if asyncio.iscoroutine(value) else value
            except Exception as exc:  # noqa: BLE001 - a signal that fails is doubt, never "alone"
                log.debug("alone: the %s signal failed: %r", name, exc)
                signals[name] = None
        someone = [n for n, v in signals.items() if v is False]
        unsure = [n for n, v in signals.items() if v is None]
        if someone:
            alone, reason = False, "discreet: " + ", ".join(someone) + " says someone else may be here"
        elif unsure:
            alone, reason = False, "discreet: couldn't read " + ", ".join(unsure)
        elif not any(signals.get(n) is True for n in ABOUT_OTHERS):
            alone, reason = False, "discreet: nothing here can tell whether anyone else is home"
        else:
            clear = ", ".join(n for n, v in signals.items() if v is True)
            alone, reason = True, f"personal: {clear} all say alone"
        log.debug("alone: %s (station %s)", reason, room or "?")
        return {"alone": alone, "reason": reason, "signals": signals}
