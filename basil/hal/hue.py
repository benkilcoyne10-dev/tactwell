"""Philips Hue lights straight from the bridge (local API v2), without Home Assistant.

Pair once with the round button on the bridge (``python -m basil hue-pair <bridge address>``). The key and the
bridge's certificate fingerprint are saved in the data folder; later calls refuse any other certificate. Lights
only: a Hue bridge has no locks, garage or thermostat. Not tested on a real bridge.

shortcut: no live event stream, a change made in the Hue app shows at the next state read.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
from pathlib import Path
from typing import Any

import aiohttp

from ..events import EventBus
from .base import SmartHomeProvider, normalize_key
from .offline import HouseOffline, offline_state, unreachable_note

FILE = "hue.json"
# CIE xy points for the colours the rest of the app can ask for
XY = {"warm": (0.4578, 0.4101), "white": (0.3805, 0.3768), "daylight": (0.3127, 0.3290),
      "red": (0.675, 0.322), "green": (0.215, 0.711), "blue": (0.167, 0.040),
      "purple": (0.272, 0.109), "orange": (0.5614, 0.4156)}


class HueError(RuntimeError):
    pass


def load(data_dir: Path) -> dict[str, str] | None:
    try:
        saved = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
        return saved if saved.get("host") and saved.get("key") else None
    except (OSError, ValueError, AttributeError):
        return None


def _local(host: str) -> str:
    """Only an address on the home network: the key is never sent anywhere else."""
    try:
        private = ipaddress.ip_address(host.strip()).is_private
    except ValueError:
        private = False
    if not private:
        raise HueError("Give the bridge's home-network address, such as 192.168.1.20 (the Hue app shows it).")
    return host.strip()


async def fingerprint(host: str) -> str:
    """The SHA-256 of the bridge's own (self-signed) certificate, remembered at pairing."""
    import hashlib
    import ssl

    pem = await asyncio.to_thread(ssl.get_server_certificate, (host, 443), timeout=10)
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


async def pair(host: str, data_dir: Path, *, base: str = "", wait_s: float = 30.0, poll_s: float = 2.0) -> None:
    """Ask the bridge for a key until the button is pressed or ``wait_s`` runs out, then save it."""
    pinned = ""
    if not base:  # (a test passes a plain local base instead)
        host = _local(host)
        base, pinned = f"https://{host}", await fingerprint(host)
    ssl_check: Any = aiohttp.Fingerprint(bytes.fromhex(pinned)) if pinned else True
    deadline = asyncio.get_running_loop().time() + wait_s
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        while True:
            body = {"devicetype": "tactwell#pc", "generateclientkey": True}
            async with session.post(f"{base}/api", json=body, ssl=ssl_check) as reply:
                answer = (await reply.json(content_type=None) or [{}])[0]
            if "success" in answer:
                break
            error = answer.get("error") or {}
            if error.get("type") != 101:  # 101: the button hasn't been pressed
                raise HueError(f"The bridge refused: {error.get('description') or answer}")
            if asyncio.get_running_loop().time() >= deadline:
                raise HueError("The button on the bridge wasn't pressed in time. Press it, then run this again.")
            await asyncio.sleep(poll_s)
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    saved = {"host": host, "key": answer["success"]["username"], "sha256": pinned}
    (Path(data_dir) / FILE).write_text(json.dumps(saved), encoding="utf-8")


class HueHome(SmartHomeProvider):
    mode = "live"

    def __init__(self, bus: EventBus, saved: dict[str, str], *, base: str = "") -> None:
        super().__init__(bus)
        self.key = saved["key"]
        self.base = base or f"https://{_local(saved['host'])}"
        if not base and not saved.get("sha256"):
            raise HueError("pair the bridge again: its certificate wasn't saved")
        self.ssl: Any = aiohttp.Fingerprint(bytes.fromhex(saved["sha256"])) if saved.get("sha256") else True
        self.house_mode = "home"
        self._session: aiohttp.ClientSession | None = None

    async def stop(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        async with self._session.request(method, f"{self.base}/clip/v2/resource/{path}", json=body,
                                         headers={"hue-application-key": self.key}, ssl=self.ssl) as reply:
            reply.raise_for_status()
            answer = await reply.json(content_type=None)
        if answer.get("errors"):
            raise HueError(str(answer["errors"][0].get("description") or "the bridge refused"))
        return answer.get("data") or []

    async def _rooms(self) -> dict[str, dict[str, Any]]:
        """``{room key: {"name", "lights": [light resources]}}``; a light in no Hue room is its own room."""
        lights = await self._call("GET", "light")
        room_of = {child["rid"]: room["metadata"]["name"]
                   for room in await self._call("GET", "room") for child in room.get("children", [])}
        rooms: dict[str, dict[str, Any]] = {}
        for light in lights:
            name = room_of.get(light.get("owner", {}).get("rid")) or light["metadata"]["name"]
            rooms.setdefault(normalize_key(name), {"name": name, "lights": []})["lights"].append(light)
        return rooms

    async def get_state(self) -> dict[str, Any]:
        try:
            found = await self._rooms()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, HueError, ValueError, KeyError) as exc:
            return offline_state(unreachable_note(f"the Hue bridge isn't answering ({type(exc).__name__})"))
        rooms = {}
        for key, room in found.items():
            on = [x for x in room["lights"] if x.get("on", {}).get("on")]
            levels = [x["dimming"]["brightness"] for x in (on or room["lights"]) if "dimming" in x]
            rooms[key] = {"name": room["name"], "motion": False, "last_motion": None,
                          "light": {"on": bool(on), "brightness": round(sum(levels) / len(levels)) if levels else 100,
                                    "color": "warm"}}
        return {"mode": self.house_mode, "rooms": rooms, "locks": {},
                "garage": {"open": False, "available": False},
                "thermostat": {"current_f": None, "target_f": None, "mode": "off", "available": False},
                "scene": {}, "hardware": "hue"}

    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "user") -> dict[str, Any]:
        if brightness is not None and not 0 <= int(brightness) <= 100:
            raise ValueError("brightness must be 0 to 100")
        if color is not None and color.lower() not in XY:
            raise ValueError(f"color must be one of {', '.join(XY)}")
        key = normalize_key(room)
        found = await self._rooms()
        if key not in found:
            raise ValueError(f"unknown room '{room}'. Rooms: {', '.join(found)}")
        if brightness == 0:
            on = False
        elif on is None and (brightness is not None or color):
            on = True
        for light in found[key]["lights"]:
            body: dict[str, Any] = {} if on is None else {"on": {"on": bool(on)}}
            if brightness and "dimming" in light:
                body["dimming"] = {"brightness": int(brightness)}
            if color and on and "color" in light:  # a white-only bulb keeps its own colour
                x, y = XY[color.lower()]
                body["color"] = {"xy": {"x": x, "y": y}}
            if body:
                await self._call("PUT", f"light/{light['id']}", body)
        state = {"on": on, "brightness": brightness, "color": color}
        await self._changed("light", key, state, source)
        return {"room": key, "requested": state}

    async def _no(self, what: str) -> dict[str, Any]:
        raise HouseOffline(f"A Hue bridge only runs lights: there is no {what} to change.")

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
