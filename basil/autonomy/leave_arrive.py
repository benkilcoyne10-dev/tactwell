"""Leaving and arriving, on Basil's presence state. Only a real home <-> away change counts: unknown, or the first
sighting after a restart, does nothing.

Home -> away: the lights and plugs in the map's "leave_off" go off, then one private push, only if a door reads open.
Away -> home after dark: the ones in "arrive_on" come on. Locks, the garage, the alarm and cameras are only read.

    "leave_off": {"living_room": "downstairs lights", "plug 4": "office lamp"},
    "arrive_on": {"plug 4": "office lamp"}
"""
from __future__ import annotations

import logging
from typing import Any

from ..events import Event, EventBus
from ..hal.base import normalize_key
from .motion_lights import sun_down

log = logging.getLogger(__name__)


class LeaveArrive:
    def __init__(self, bus: EventBus, home: Any, notifier: Any) -> None:
        self.bus, self.home, self.notifier = bus, home, notifier
        self.enabled = True  # Settings: Leaving and arriving

    def attach(self) -> list[Any]:
        return [self.bus.subscribe("presence.changed", self.on_presence)]

    def _map(self, key: str) -> dict[str, str]:
        return (getattr(self.home, "map", None) or {}).get(key) or {}

    async def on_presence(self, event: Event) -> dict[str, Any] | None:
        new, old = event.data.get("state"), event.data.get("previous")
        if not self.enabled or {new, old} != {"home", "away"}:
            return None
        if new == "home" and not sun_down(self.home):
            return None
        try:
            state = await self.home.get_state()
        except Exception:  # noqa: BLE001 - an unreadable house changes nothing
            log.warning("leave/arrive: couldn't read the house", exc_info=True)
            return None
        if state.get("hardware") == "simulator":
            return None  # the pretend house has nothing to switch
        changed = await self._switch(state, self._map("leave_off" if new == "away" else "arrive_on"), new == "home")
        open_doors = [str(d.get("name") or k) for k, d in (state.get("doors") or {}).items() if d.get("open")] \
            if new == "away" else []
        if open_doors:
            many = len(open_doors) > 1
            names = ", ".join(open_doors[:-1]) + " and " + open_doors[-1] if many else open_doors[0]
            await self.notifier.notify("presence", f"You're out and the {names.lower()} read{'' if many else 's'} "
                                       "open.", speak=False)
        return {"switched": changed, "open_doors": open_doors}

    async def _switch(self, state: dict[str, Any], names: dict[str, str], on: bool) -> list[str]:
        """Each named plug or room light to ``on``, skipping ones already there; a failure never stops the rest."""
        switches, rooms = state.get("switches") or {}, state.get("rooms") or {}
        done = []
        for name in names:
            key = normalize_key(name)
            try:
                if key in switches:
                    if switches[key].get("on") != on:
                        await self.home.set_switch(name, on, source="presence")
                        done.append(name)
                elif key in rooms:
                    if bool((rooms[key].get("light") or {}).get("on")) != on:
                        await self.home.set_light(key, on=on, source="presence")
                        done.append(name)
            except Exception:  # noqa: BLE001 - offline or refused: logged, the others still run
                log.warning("leave/arrive: %s didn't switch", name, exc_info=True)
        return done
