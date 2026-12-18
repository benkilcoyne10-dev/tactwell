"""No house connected yet: home features are off until Home Assistant is live at the new place.

Rather than a simulated house whose demo readings, demo buttons and demo clock can
be taken for real, everything home-related reports "not connected" until Home Assistant is set up at
your home. Nothing here invents a reading: the state is empty and says ``connected: False``, every
change raises :class:`HouseOffline` with the plain reason, and there are no cameras. Speakers are not
part of this: Basil's voice still plays on the HUD.

Turn it back with ``python -m basil house simulator`` (or the Systems switch); setting
``HARDWARE_MODE=live`` once Home Assistant is running takes over on its own.
"""
from __future__ import annotations

from typing import Any

from .base import CameraProvider, SmartHomeProvider

OFFLINE_NOTE = ("The house isn't connected to Basil yet. Home Assistant itself may be up and reachable: check "
                "green_setup_next before saying anything about it. There are no live readings for lights, locks, "
                "the garage, cameras or the temperature, so say that plainly and never guess at them.")
MODE_KEY = "house.mode"  # "off" overrides the default simulator; a live HARDWARE_MODE always wins
CHOICE_KEY = "house.choice"  # the first-run / Settings answer; used only when HARDWARE_MODE is not set
ANSWERED_KEY = "house.asked"


class HouseOffline(RuntimeError):
    """A house change asked for while no house is connected."""


class NotResponding(HouseOffline):
    """One device doesn't answer; the rest of the house does. A change to several rooms skips it and says so."""


def not_responding(rooms: list[str]) -> str:
    """" The office light isn't responding." to add to a reply; empty when every room answered."""
    names = [r.replace("_", " ") for r in rooms]
    if not names:
        return ""
    return (f" The {names[0]} light isn't responding." if len(names) == 1 else
            f" The {', '.join(names[:-1])} and {names[-1]} lights aren't responding.")


def unreachable_note(why: str) -> str:
    """The note for a live house Basil can't read (no device map, Home Assistant not answering...)."""
    return (f"The house can't be reached: {why}. There are no live readings for lights, locks, the garage or the "
            "temperature, so say that plainly and never guess at them.")


def offline_state(note: str) -> dict[str, Any]:
    """The state of a house nobody can read: empty, ``connected: False``, nothing made up."""
    return {"connected": False, "note": note, "rooms": {}, "locks": {},
            "garage": {"open": False, "available": False},
            "thermostat": {"current_f": None, "target_f": None, "mode": "off", "available": False},
            "mode": "home"}


class NoHome(SmartHomeProvider):
    mode = "off"

    def __init__(self, bus: Any, note: str = OFFLINE_NOTE) -> None:
        super().__init__(bus)
        self.note = note

    async def get_state(self) -> dict[str, Any]:
        return offline_state(self.note)

    async def _offline(self) -> dict[str, Any]:
        raise HouseOffline(self.note)

    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "user") -> dict[str, Any]:
        return await self._offline()

    async def set_switch(self, name: str, on: bool, source: str = "user") -> dict[str, Any]:
        return await self._offline()

    async def set_lock(self, door: str, locked: bool, source: str = "user") -> dict[str, Any]:
        return await self._offline()

    async def set_garage(self, open: bool, source: str = "user") -> dict[str, Any]:
        return await self._offline()

    async def set_thermostat(self, target_f: float | None = None, mode: str | None = None,
                             source: str = "user") -> dict[str, Any]:
        return await self._offline()

    async def set_house_mode(self, mode: str, source: str = "user") -> dict[str, Any]:
        return await self._offline()

    def reset(self) -> None:
        """Nothing to reset: there's no house state."""


class NoCameras(CameraProvider):
    mode = "off"

    async def list_cameras(self) -> list[dict[str, Any]]:
        return []

    async def get_frame(self, camera_id: str) -> bytes | None:
        return None


def chosen_mode(env_mode: str, db: Any, defaulted: bool = False) -> str:
    """The mode to run: a live HARDWARE_MODE always wins; otherwise the user's switch can turn the simulator off.
    With no HARDWARE_MODE at all (``defaulted``), the first-run answer decides."""
    if env_mode == "live":
        return "live"
    try:
        saved = (db.get_setting(MODE_KEY, "") or "").strip().lower()
        if not saved and defaulted:
            saved = db.get_setting(CHOICE_KEY, "") or ""
    except Exception:  # noqa: BLE001 - a fresh database: the default stands
        saved = ""
    return saved if saved in ("off", "simulator") else env_mode
