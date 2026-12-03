"""Guest mode: "Basil, we have company" curtains the shared screens and sets company lights.

The curtain is the HUD's (hud/src/components/GuestCurtain.tsx): shared screens show only the time and the weather,
so a new card can never leak by being forgotten. It covers screens only: spoken answers and announcements are not
filtered. Lights go through Scenes (lights only, in the undo journal): The user's saved "company" scene, else warm
light in the living, dining and kitchen rooms. Only the user's own requests turn it on or off. No model call.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from ..security import PERSON_SOURCES
from .scenes import plan

log = logging.getLogger(__name__)

KEY = "guest.mode"
SCENE = "company"
SHARED_ROOMS = ("living", "dining", "kitchen")

_LEAD = r"^(?:hey |ok |okay )?(?:basil[, ]+)?(?:please )?"
_ON = re.compile(_LEAD + r"(?:(?:turn on |start |switch to )?guest mode(?: on)?|turn guest mode on|"
                 r"(?:we(?:'ve| have| have got|'ve got| got)) (?:company|guests)(?: over)?|"
                 r"(?:company|guests?)(?:'s| is| are) here)$")
_OFF = re.compile(_LEAD + r"(?:(?:turn off |end |stop |exit )guest mode|(?:turn )?guest mode off|"
                  r"(?:company|(?:the )?guests?)(?:'s| is| are| has| have)? (?:gone|left))$")
_ASK = re.compile(_LEAD + r"(?:is guest mode on|guest mode status)$")


def parse(text: str) -> str | None:
    """'on', 'off', 'status', or None when the words aren't about guest mode."""
    t = " ".join(str(text or "").replace("’", "'").lower().split()).rstrip("?.! ")
    t = re.sub(r"(?: please| basil| thanks)+$", "", t)
    return "on" if _ON.match(t) else "off" if _OFF.match(t) else "status" if _ASK.match(t) else None


class GuestMode:
    def __init__(self, db: Any, bus: Any, clock: Any, scenes: Any = None) -> None:
        self.db, self.bus, self.clock, self.scenes = db, bus, clock, scenes

    def status(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            data = {"on": True}  # unreadable: keep the curtain up rather than show private cards
        on = bool(data.get("on")) if isinstance(data, dict) else True
        return {"on": on, "since": data.get("since") if on and isinstance(data, dict) else None}

    async def _lights(self) -> str:
        s = self.scenes
        if s is None or s.home is None or s.simulated:
            return "The house lights aren't connected, so I left them."
        try:
            steps = s.saved().get(SCENE)
            if not steps:
                rooms = (await s.home.get_state()).get("rooms") or {}
                shared = {k: v for k, v in rooms.items() if any(w in k.lower() for w in SHARED_ROOMS)}
                steps = plan("dinner", "", shared)
            if not steps:
                return "I found no living, dining or kitchen lights to set."
            n = await s.apply(SCENE, steps)
        except Exception:  # noqa: BLE001 - a house that's down must never keep the curtain from going up
            log.warning("guest mode: lights not set", exc_info=True)
            return "The house didn't answer, so check the lights."
        return f"{n} light{'s' if n != 1 else ''} set for company."

    async def set(self, on: bool, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            raise PermissionError("Only the user changes guest mode.")
        was = self.status()["on"]
        since = self.clock.now().isoformat(timespec="seconds") if on else None
        if on and was:
            return {**self.status(), "text": "Guest mode is already on."}
        self.db.set_setting(KEY, json.dumps({"on": on, "since": since}))
        await self.bus.publish("guest.changed", {"on": on, "since": since})
        if on:
            text = f"Guest mode's on: shared screens show only the time and weather. {await self._lights()}"
        else:
            text = "Guest mode's off. Your screens are back." if was else "Guest mode wasn't on."
        return {"on": on, "since": since, "text": text}

    async def answer(self, text: str, source: str) -> str | None:
        if source not in PERSON_SOURCES:
            return None
        asked = parse(text)
        if asked is None:
            return None
        if asked == "status":
            return "Guest mode is on." if self.status()["on"] else "Guest mode is off."
        return (await self.set(asked == "on", source))["text"]
