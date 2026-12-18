"""Lights that follow the house's own sensors: motion in a room, or a door opening, turns a mapped light on after
dark. On only: nothing here switches a light off, because the motion sensors miss someone sitting still.

The entity map says which sensor lights which room (both optional; none mapped means nothing happens):
    "lights_on_motion": {"kitchen": "living_room", "office": "office"},
    "lights_on_door": {"front": "living_room"}
"""
from __future__ import annotations

import logging
from typing import Any

from ..events import Event, EventBus

log = logging.getLogger(__name__)


def sun_down(home: Any) -> bool:
    """Only when Home Assistant says the sun is down; no reading means no automatic light."""
    return (getattr(home, "states", None) or {}).get("sun.sun", {}).get("state") == "below_horizon"


class MotionLights:
    def __init__(self, bus: EventBus, home: Any) -> None:
        self.bus, self.home = bus, home
        self.enabled = True  # Settings: Sensor lights

    def attach(self) -> list[Any]:
        return [self.bus.subscribe("sensor.motion", self._on_motion), self.bus.subscribe("device.changed", self._on_door)]

    def _map(self, key: str) -> dict[str, str]:
        return (getattr(self.home, "map", None) or {}).get(key) or {}

    def dark(self) -> bool:
        return sun_down(self.home)

    async def _on_motion(self, event: Event) -> None:
        if event.data.get("active"):
            await self.light(self._map("lights_on_motion").get(str(event.data.get("room") or "")))

    async def _on_door(self, event: Event) -> None:
        d = event.data
        if d.get("kind") == "door" and (d.get("state") or {}).get("open"):
            await self.light(self._map("lights_on_door").get(str(d.get("id") or "")))

    async def light(self, room: str | None) -> bool:
        if not room or not self.enabled or not self.dark():
            return False
        try:
            state = await self.home.get_state()
            if state.get("mode") == "away" or ((state.get("rooms") or {}).get(room, {}).get("light") or {}).get("on"):
                return False  # away has its own alert; a light already on keeps the level the user gave it
            await self.home.set_light(room, on=True, source="motion")
            return True
        except Exception:  # noqa: BLE001 - a light that didn't answer never breaks the sensor events
            log.warning("motion light for %s failed", room, exc_info=True)
            return False
