"""Driving mode: Basil in the truck. The user (2026-11-28) picked "Basil in the truck": "Hey Basil" over the truck's
Bluetooth through his phone, with a driving mode of short answers and no lists.

On with "Basil, I'm driving", "driving mode" or "I'm in the truck" (or the chip on the HUD); off with "I'm parked",
"driving mode off", on getting home (presence), or by itself after three hours. While it's on, every turn tells the
brain: one or two short spoken sentences, nothing to read, no lists, no links, nothing that needs his eyes; anything
long goes on Today for later. Only the user switches it: it changes how Basil talks to him, never what Basil may do.

Music in the truck is Spotify on his phone (basil/integrations/spotify.py), which plays through the truck's Bluetooth.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

KEY = "driving.since"
LIMIT_S = 3 * 3600
PERSON_SOURCES = {"chat", "voice", "hud", "cli", "user"}

_ON = re.compile(r"^(?:i'?m driving|i am driving|driving mode(?: on)?|(?:turn on|start) driving mode|"
                 r"i'?m in the (?:truck|car)|(?:i'?m )?(?:heading|headed) out in the (?:truck|car)|i'?m on the road)$", re.I)
_OFF = re.compile(r"^(?:i'?m parked|i'?ve parked|i'?m out of the (?:truck|car)|driving mode off|"
                  r"(?:turn off|stop|end) driving mode|i'?m done driving|i'?m not driving(?: anymore)?)$", re.I)


class DrivingMode:
    def __init__(self, db: Any, bus: Any = None, time_fn: Any = time.time) -> None:
        self.db, self.bus, self._time = db, bus, time_fn

    def _since(self) -> float | None:
        try:
            raw = float(self.db.get_setting(KEY, "") or 0)
        except ValueError:
            return None
        return raw or None

    @property
    def active(self) -> bool:
        since = self._since()
        if since is None:
            return False
        if self._time() - since > LIMIT_S:  # three hours: nobody drives that long without saying
            self.db.set_setting(KEY, "")
            return False
        return True

    async def set(self, on: bool, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            return {"ok": False, "reason": "Only the user turns driving mode on or off."}
        was = self.active
        self.db.set_setting(KEY, str(self._time()) if on else "")
        if self.bus is not None and was != on:
            await self.bus.publish("driving.changed", {"active": on})
        return {"ok": True, "active": on}

    def status(self) -> dict[str, Any]:
        since = self._since() if self.active else None
        return {"active": since is not None, "since": since}

    def context_line(self) -> str:
        since = self._since()
        at = datetime.fromtimestamp(since).strftime("%I:%M %p").lstrip("0") if since else ""
        return (f"the user is DRIVING (driving mode since {at}). Answer in one or two short spoken sentences. No lists, no "
                "links, no numbers he has to hold onto unless he asked for one, nothing to read or look at. If a real "
                "answer needs his eyes or runs long, say you'll put it on Today for when he's parked. Never ask him to "
                "tap, type or check his phone.")

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if _ON.match(t):
            if not person:
                return None
            await self.set(True, "voice")
            return "Driving mode on. I'll keep it short.", "driving_on"
        if _OFF.match(t):
            if not person:
                return None
            if not self.active:
                return "Driving mode was already off.", "driving_off"
            await self.set(False, "voice")
            return "Driving mode off.", "driving_off"
        return None

    async def on_presence(self, event: Any) -> None:
        """Getting home ends the drive."""
        data = getattr(event, "data", None) or {}
        if data.get("state") == "home" and self.active:
            self.db.set_setting(KEY, "")
            if self.bus is not None:
                await self.bus.publish("driving.changed", {"active": False})
