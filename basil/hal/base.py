"""Hardware abstraction layer: the interfaces every provider implements.

Basil only talks to these interfaces, so ``HARDWARE_MODE=simulator`` and
``HARDWARE_MODE=live`` run the exact same brain, tools, vision and voice code.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..events import EventBus

ROOM_NAMES = {
    "living_room": "Living room",
    "kitchen": "Kitchen",
    "bedroom": "Primary bedroom",
    "porch": "Front step",
    "gym": "Home gym",
}
DOOR_NAMES = {"front": "Front door", "back": "Back door"}


def normalize_key(value: str) -> str:
    return value.strip().lower().replace(" ", "_").replace("-", "_")


class SmartHomeProvider(ABC):
    mode: str = "abstract"

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus

    async def start(self) -> None:
        """Connect / begin streaming state changes."""

    async def stop(self) -> None:
        """Disconnect."""

    @abstractmethod
    async def get_state(self) -> dict[str, Any]:
        """Return the whole house as plain JSON-able data:

        ``{"rooms": {room: {"name", "light": {"on","brightness","color"}, "motion", "last_motion"}},
        "locks": {door: {"name","locked"}}, "garage": {"open"}, "thermostat": {...}, "mode": str}``
        """

    @abstractmethod
    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "user") -> dict[str, Any]: ...

    async def set_switch(self, name: str, on: bool, source: str = "user") -> dict[str, Any]:
        raise ValueError("there are no plugs in this house")

    def light_show_bulbs(self) -> int:
        """How many bulbs the light shows play on (cos/lightshow.py); none in a house without the list."""
        return 0

    async def light_show(self, data: dict[str, Any], bulb: int | None = None) -> None:
        raise ValueError("no bulbs are set for the light show")

    @abstractmethod
    async def set_lock(self, door: str, locked: bool, source: str = "user") -> dict[str, Any]: ...

    @abstractmethod
    async def set_garage(self, open: bool, source: str = "user") -> dict[str, Any]: ...

    @abstractmethod
    async def set_thermostat(self, target_f: float | None = None, mode: str | None = None,
                             source: str = "user") -> dict[str, Any]: ...

    @abstractmethod
    async def set_house_mode(self, mode: str, source: str = "user") -> dict[str, Any]: ...

    async def room_ids(self) -> list[str]:
        return list((await self.get_state())["rooms"].keys())

    async def light_ids(self) -> list[str]:
        """The rooms that have a light: "all lights" never touches a room with only a sensor."""
        return [room for room, r in (await self.get_state())["rooms"].items() if "light" in r]

    async def door_ids(self) -> list[str]:
        return list((await self.get_state())["locks"].keys())

    async def _changed(self, kind: str, key: str, state: dict[str, Any], source: str) -> None:
        await self.bus.publish("device.changed", {"kind": kind, "id": key, "state": state, "source": source})


class CameraProvider(ABC):
    mode: str = "abstract"

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    @abstractmethod
    async def list_cameras(self) -> list[dict[str, Any]]:
        """``[{"id", "name", "room", "source"}]``"""

    @abstractmethod
    async def get_frame(self, camera_id: str) -> bytes | None:
        """Latest JPEG frame, or None if the camera has nothing yet."""


class SpeakerProvider(ABC):
    mode: str = "abstract"

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus

    async def start(self) -> None:
        pass

    async def stop_all(self) -> None:
        await self.stop(None)

    @abstractmethod
    async def list_speakers(self) -> list[dict[str, Any]]:
        """``[{"id", "name", "room"}]``"""

    @abstractmethod
    async def speak(self, room: str | None, text: str, audio: bytes | None = None,
                    mime: str = "audio/wav") -> dict[str, Any]:
        """Say ``text`` in ``room`` (None = all rooms). ``audio`` is pre-rendered TTS if available."""

    @abstractmethod
    async def stop(self, room: str | None = None) -> None:
        """Stop playback (barge-in)."""
