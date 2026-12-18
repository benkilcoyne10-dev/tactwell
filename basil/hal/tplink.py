"""TP-Link Kasa and Tapo lamps and plugs, through the python-kasa library the user installs themself.

python-kasa is GPL-3.0-or-later, so Tactwell never ships it: ``pip install python-kasa``. Add each device by its
home-network address (``python -m basil kasa-add <address>``); nothing scans the network. Newer devices (most Tapo)
want the TP-Link account they are registered to, read from KASA_USERNAME and KASA_PASSWORD. A plug counts as a light,
so "all lights" switches it: add only plugs that run lamps. Not tested on a real device.

shortcut: no live event stream, a change made in the Kasa or Tapo app shows at the next state read.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from ..addons import how_to_add
from ..events import EventBus
from .base import SmartHomeProvider, normalize_key
from .hue import HueError, _local
from .offline import HouseOffline, offline_state, unreachable_note

log = logging.getLogger("basil.hal.tplink")

FILE = "kasa.json"
HUES = {"red": (0, 100), "green": (120, 100), "blue": (240, 100), "purple": (280, 100), "orange": (30, 100)}
KELVIN = {"warm": 2700, "white": 4000, "daylight": 5500}


class KasaError(RuntimeError):
    pass


def load(data_dir: Path) -> list[str]:
    try:
        return [h for h in json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))["hosts"] if isinstance(h, str)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _address(host: str) -> str:
    """Only an address on the home network: the account password is never sent anywhere else."""
    try:
        return _local(host)
    except HueError:
        raise KasaError("Give the device's home-network address, such as 192.168.1.30 "
                        "(the Kasa or Tapo app shows it).") from None


async def connect(host: str) -> Any:
    """The device at one address, read once. Asks that address only, never the whole network."""
    try:
        from kasa import Discover
    except ImportError:
        raise KasaError(how_to_add("python-kasa", "Kasa and Tapo")) from None
    user, password = os.environ.get("KASA_USERNAME"), os.environ.get("KASA_PASSWORD")
    login = {"username": user, "password": password} if user and password else {}
    device = await Discover.discover_single(_address(host), **login)
    if device is None:
        raise KasaError("That device isn't a kind python-kasa can control.")
    try:
        await device.update()
    except BaseException:
        await device.disconnect()
        raise
    return device


def _switches(device: Any) -> list[Any]:
    """A power strip is its sockets; anything else is itself."""
    return list(device.children) or [device]


# Older plugs take a new name over the home network with no sign-in, and the house state is read as the user's own
# words: a name has to look like one (the Kasa app's own limit is 32 characters), or the plug goes by its address.
_NAME = re.compile(r"\w[\w '&-]{0,31}")


def _name(part: Any, host: str) -> str:
    alias = str(part.alias or "").strip()
    return alias if _NAME.fullmatch(alias) and len(alias.split()) <= 4 else host


def _light(device: Any) -> Any:
    return device.modules.get("Light")


async def add(host: str, data_dir: Path) -> list[str]:
    """Check the device answers, then remember its address. Returns the names it will show as."""
    host = _address(host)
    device = await connect(host)
    try:
        names = [_name(d, host) for d in _switches(device)]
    finally:
        await device.disconnect()
    hosts = load(data_dir)
    if host not in hosts:
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        (Path(data_dir) / FILE).write_text(json.dumps({"hosts": [*hosts, host]}), encoding="utf-8")
    return names


class KasaHome(SmartHomeProvider):
    mode = "live"

    def __init__(self, bus: EventBus, hosts: list[str]) -> None:
        super().__init__(bus)
        self.hosts = hosts
        self.house_mode = "home"
        self._devices: dict[str, Any] = {}
        self._lock = asyncio.Lock()  # two callers must not open the same device twice

    async def stop(self) -> None:
        for host in list(self._devices):
            await self._drop(host)

    async def _drop(self, host: str) -> None:
        device = self._devices.pop(host, None)
        if device is not None:
            try:
                await device.disconnect()
            except Exception:  # noqa: BLE001 - it is being thrown away anyway
                log.debug("disconnect failed", exc_info=True)

    async def _read(self, host: str) -> Any:
        try:
            if host in self._devices:
                await self._devices[host].update()
            else:
                self._devices[host] = await connect(host)
            return self._devices[host]
        except Exception:
            await self._drop(host)
            raise

    async def _rooms(self) -> tuple[dict[str, dict[str, Any]], str]:
        """``({room key: {"name", "lights": [devices]}}, why the first failed device failed)``."""
        async with self._lock:
            found = await asyncio.gather(*(self._read(h) for h in self.hosts), return_exceptions=True)
        rooms: dict[str, dict[str, Any]] = {}
        why = ""
        for host, device in zip(self.hosts, found):
            if isinstance(device, BaseException):
                why = why or (str(device) if isinstance(device, KasaError) else type(device).__name__)
                log.warning("the Kasa device at %s isn't answering: %s", host, type(device).__name__)
                continue
            for part in _switches(device):
                name = _name(part, host)
                rooms.setdefault(normalize_key(name), {"name": name, "lights": []})["lights"].append(part)
        return rooms, why

    async def get_state(self) -> dict[str, Any]:
        found, why = await self._rooms()
        if not found:
            return offline_state(unreachable_note(f"no Kasa or Tapo device is answering ({why})"))
        rooms = {}
        for key, room in found.items():
            on = [d for d in room["lights"] if d.is_on]
            levels = [light.brightness for d in (on or room["lights"])
                      if (light := _light(d)) is not None and light.has_feature("brightness")]
            rooms[key] = {"name": room["name"], "motion": False, "last_motion": None,
                          "light": {"on": bool(on), "brightness": round(sum(levels) / len(levels)) if levels else 100,
                                    "color": "warm"}}
        return {"mode": self.house_mode, "rooms": rooms, "locks": {},
                "garage": {"open": False, "available": False},
                "thermostat": {"current_f": None, "target_f": None, "mode": "off", "available": False},
                "scene": {}, "hardware": "kasa"}

    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "user") -> dict[str, Any]:
        if brightness is not None and not 0 <= int(brightness) <= 100:
            raise ValueError("brightness must be 0 to 100")
        if color is not None and color.lower() not in HUES and color.lower() not in KELVIN:
            raise ValueError(f"color must be one of {', '.join([*KELVIN, *HUES])}")
        key = normalize_key(room)
        found, why = await self._rooms()
        if key not in found:
            if not found:
                raise HouseOffline(f"No Kasa or Tapo device is answering ({why}).")
            raise ValueError(f"unknown room '{room}'. Rooms: {', '.join(found)}")
        if brightness == 0:
            on = False
        elif on is None and (brightness is not None or color):
            on = True
        for device in found[key]["lights"]:
            if on is False:
                await device.turn_off()
                continue
            if on:
                await device.turn_on()
            light = _light(device)
            if light is None:  # a plug only switches
                continue
            if brightness and light.has_feature("brightness"):
                await light.set_brightness(int(brightness))
            if color and on:
                await self._color(light, color.lower())
        state = {"on": on, "brightness": brightness, "color": color}
        await self._changed("light", key, state, source)
        return {"room": key, "requested": state}

    @staticmethod
    async def _color(light: Any, color: str) -> None:
        """A bulb that can't show the colour keeps its own."""
        if color in HUES and light.has_feature("hsv"):
            await light.set_hsv(*HUES[color])
        elif color in KELVIN and (span := light.get_feature("color_temp")):
            await light.set_color_temp(max(span.minimum_value, min(span.maximum_value, KELVIN[color])))

    async def _no(self, what: str) -> dict[str, Any]:
        raise HouseOffline(f"Kasa and Tapo devices here are lamps and plugs: there is no {what} to change.")

    async def set_lock(self, door: str, locked: bool, source: str = "user") -> dict[str, Any]:
        return await self._no("lock")

    async def set_garage(self, open: bool, source: str = "user") -> dict[str, Any]:
        return await self._no("garage door")

    async def set_thermostat(self, target_f: float | None = None, mode: str | None = None,
                             source: str = "user") -> dict[str, Any]:
        return await self._no("thermostat")

    async def set_house_mode(self, mode: str, source: str = "user") -> dict[str, Any]:
        self.house_mode = mode
        await self._changed("house_mode", "house", {"mode": mode}, source)
        return {"mode": mode}
