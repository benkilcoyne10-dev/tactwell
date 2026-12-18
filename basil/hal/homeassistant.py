"""Live smart-home provider backed by Home Assistant (REST for commands, WebSocket for state).

State arrives over ``/api/websocket`` (``get_states``, then ``state_changed``). While the socket is down the
states are polled over REST and the socket is retried with backoff.

Basil's room/door names map onto your Home Assistant entity ids through a small
JSON file (``config/ha_entities.json``, see ``config/ha_entities.example.json``)::

    {
      "rooms": {"living_room": {"light": "light.living_room", "motion": "binary_sensor.living_room_motion"},
                "bedroom": {"light": ["light.bed_left", "light.bed_right"]}},
      "locks": {"front": "lock.front_door", "back": "lock.back_door"},
      "garage": "cover.garage_door",
      "thermostat": "climate.thermostat",
      "house_mode": "input_select.house_mode",
      "cameras": {"driveway": "binary_sensor.driveway_person"},
      "camera_images": {"driveway": "camera.driveway"},
      "switches": {"fan": "switch.fan_plug"}
    }
"""
from __future__ import annotations

import asyncio
import colorsys
import json
import logging
import re
import socket
import time
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from ..events import EventBus
from ..security import PERSON_SOURCES
from .base import DOOR_NAMES, ROOM_NAMES, SmartHomeProvider, normalize_key
from .offline import HouseOffline, NotResponding, offline_state, unreachable_note

log = logging.getLogger(__name__)

KELVIN = {"warm": 2700, "white": 4000, "daylight": 6500}


START_TIMEOUT_S = 5.0  # the most Basil's startup waits for Home Assistant
# an address that isn't answering fails fast; a slow command (a Z-Wave lock) still gets its time
READ_TIMEOUT = aiohttp.ClientTimeout(total=10, sock_connect=4)
COMMAND_TIMEOUT = aiohttp.ClientTimeout(total=30, sock_connect=4)
WS_SETUP_TIMEOUT_S = 15.0  # connect, sign in and first full read; a silent server counts as down
WS_HEARTBEAT_S = 30.0  # ping interval; no pong within half of it closes a dead socket
WS_MAX_MESSAGE = 64 * 1024 * 1024  # get_states of a large house is past aiohttp's 4 MB default
WS_RETRY_S, WS_RETRY_MAX_S = 1.0, 60.0
POLL_S = 10.0  # REST reads while the socket is down


def _why(exc: BaseException) -> str:
    if isinstance(exc, PermissionError):
        return "Home Assistant rejected Basil's token (check HA_TOKEN)"
    return "Home Assistant isn't answering"


def _person_only(source: str, what: str) -> None:
    """Last line of defense on the real house: unlocking and opening only ever run for a person.

    The tools already gate these behind the user's confirmation; this stops any other code path (an
    automation, a schedule, a scenario) from reaching the real lock or garage directly.
    """
    if source not in PERSON_SOURCES:
        raise PermissionError(f"Only the user can {what}; '{source}' can't.")


def _color(attrs: dict[str, Any]) -> str:
    """A bulb's color in set_light's words. Home Assistant reports kelvin or RGB, not a name."""
    if attrs.get("color_name"):
        return attrs["color_name"]
    kelvin, rgb = attrs.get("color_temp_kelvin"), attrs.get("rgb_color")
    if kelvin and attrs.get("color_mode") in (None, "color_temp"):
        return "warm" if kelvin < 3300 else "white" if kelvin < 5000 else "daylight"
    if rgb:  # in color_temp mode the RGB is only a rendering, so kelvin is read first
        hue, saturation, _ = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
        if saturation >= 0.2:
            degrees = hue * 360
            return next((name for top, name in ((15, "red"), (50, "orange"), (180, "green"), (260, "blue"),
                                                (330, "purple")) if degrees < top), "red")
    return "white"


def _ids(value: Any) -> list[str]:
    """A room's "light" is one entity id or a list of them."""
    values = value if isinstance(value, list) else [value]
    return [v for v in values if isinstance(v, str) and v]


# a relay can drive a lock, a garage opener or a siren: those never count as plugs, whatever the map says,
# so the confirmation gate on unlocking and opening can't be walked around through a switch
_NOT_A_PLUG = re.compile(r"(?<!c)lock|garage|door|gate|opener|alarm|siren|security|valve", re.I)


def is_plug(name: str, entity_id: str) -> bool:
    return entity_id.startswith("switch.") and not _NOT_A_PLUG.search(f"{name} {entity_id}")


def _plugs(entity_map: dict[str, Any]) -> dict[str, str]:
    taken = {*entity_map.get("locks", {}).values(), entity_map.get("garage")}
    return {normalize_key(k): v for k, v in entity_map.get("switches", {}).items()
            if isinstance(v, str) and v not in taken and is_plug(k, v)}


def load_entity_map(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"Home Assistant entity map not found at {path}. Copy config/ha_entities.example.json "
            "to config/ha_entities.json and fill in your entity ids."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("rooms", {})
    data.setdefault("locks", {})
    return data


def ha_connector(url: str) -> aiohttp.TCPConnector | None:
    """For a ".local" address, IPv4 only. mDNS also hands out the Green's IPv6 global address, and over that it sees a
    visitor from outside: a local-only user's token was refused as "cannot authenticate remotely". Call it from inside
    the event loop."""
    if (urlsplit(url).hostname or "").endswith(".local"):
        return aiohttp.TCPConnector(family=socket.AF_INET)
    return None


class HomeAssistantHome(SmartHomeProvider):
    mode = "live"

    def __init__(self, bus: EventBus, url: str, token: str, entity_map: dict[str, Any],
                 session: aiohttp.ClientSession | None = None) -> None:
        super().__init__(bus)
        if not url or not token:
            raise ValueError("HA_URL and HA_TOKEN are required in live mode")
        self.url = url.rstrip("/")
        self.token = token
        self.map = entity_map
        self._session = session
        self._own_session = session is None
        self.enabled: Any = lambda: True  # the app ties this to the optional-integration switch
        self.states: dict[str, dict[str, Any]] = {}
        self._ws_task: asyncio.Task[Any] | None = None
        self._msg_id = 0
        self._reverse = self._build_reverse()
        self.problem = "Home Assistant isn't answering"  # why there are no states, while there are none
        self.stale = False  # the connection dropped: the states are old until a fresh read
        self._linked: bool | None = None  # what the screens were last told
        # what was asked of the house, for the undo journal: a slow device reports after the command returns
        self._asks: deque[tuple[int, str, str, dict[str, Any]]] = deque(maxlen=200)
        self._ask_seq = 0
        self.asked_by: dict[tuple[str, str], tuple[str, float]] = {}  # who last asked for a change, and when

    #------------------------------------------------------------------ plumbing
    def _build_reverse(self) -> dict[str, tuple[str, str]]:
        reverse: dict[str, tuple[str, str]] = {}
        for room, entities in self.map.get("rooms", {}).items():
            for light in _ids(entities.get("light")):
                reverse[light] = ("light", room)
            if entities.get("motion"):
                reverse[entities["motion"]] = ("motion", room)
        for door, entity in self.map.get("locks", {}).items():
            reverse[entity] = ("lock", door)
        for door, entity in self.map.get("doors", {}).items():  # contact sensors: read-only, open or closed
            reverse[entity] = ("door", door)
        if self.map.get("garage"):
            reverse[self.map["garage"]] = ("garage", "garage")
        if self.map.get("thermostat"):
            reverse[self.map["thermostat"]] = ("thermostat", "thermostat")
        if self.map.get("house_mode"):
            reverse[self.map["house_mode"]] = ("house_mode", "house")
        for camera, entity in self.map.get("cameras", {}).items():
            reverse[entity] = ("camera", camera)
        for name, entity in _plugs(self.map).items():
            reverse[entity] = ("switch", name)
        return reverse

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(connector=ha_connector(self.url))
            self._own_session = True
        return self._session

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    async def _get(self, path: str) -> Any:
        if not self.enabled():
            raise HouseOffline("House automations are switched off (Settings, optional integrations).")
        async with self.session.get(f"{self.url}{path}", headers=self.headers, timeout=READ_TIMEOUT) as resp:
            if resp.status == 401:
                raise PermissionError("Home Assistant rejected the token (401). Check HA_TOKEN.")
            resp.raise_for_status()
            return await resp.json()

    async def call_service(self, domain: str, service: str, data: dict[str, Any]) -> Any:
        if not self.enabled():
            raise HouseOffline("House automations are switched off (Settings, optional integrations).")
        try:
            async with self.session.post(f"{self.url}/api/services/{domain}/{service}",
                                         headers=self.headers, json=data, timeout=COMMAND_TIMEOUT) as resp:
                if resp.status == 401:
                    raise PermissionError("Home Assistant rejected the token (401). Check HA_TOKEN.")
                if resp.status >= 400:
                    raise RuntimeError(
                        f"Home Assistant {domain}.{service} failed: {resp.status} {await resp.text()}")
                return await resp.json()
        except aiohttp.ClientConnectorError as exc:  # never connected, so nothing was sent
            raise HouseOffline("I can't reach Home Assistant, so that didn't go through.") from exc
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as exc:  # sent or not: unknown
            raise HouseOffline("Home Assistant didn't confirm that, so check the device before counting on it.") from exc

    async def camera_image(self, entity_id: str) -> bytes | None:
        """A still from a Home Assistant camera entity, or None when there isn't one to be had."""
        try:
            async with self.session.get(f"{self.url}/api/camera_proxy/{entity_id}", headers=self.headers,
                                        timeout=READ_TIMEOUT) as resp:
                if resp.status != 200 or not resp.content_type.startswith("image/"):
                    return None
                return await resp.read() or None
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None

    async def refresh(self) -> None:
        # a new dict: a device missing from this read must not keep its old reading (a lock still "locked")
        self.states = {item["entity_id"]: item for item in await self._get("/api/states")}

    async def start(self) -> None:
        """Read the house and follow its changes. An unreachable Home Assistant doesn't stop Basil: the house
        reads as not connected while the background task keeps trying."""
        try:
            await asyncio.wait_for(self.refresh(), START_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            self.problem = _why(exc)
            log.warning("%s (%s); Basil starts without the house and keeps trying", self.problem,
                        type(exc).__name__)
        self._ws_task = asyncio.get_running_loop().create_task(self._ws_loop(), name="ha-websocket")

    async def stop(self) -> None:
        if self._ws_task:
            self._ws_task.cancel()
            await asyncio.gather(self._ws_task, return_exceptions=True)
        if self._own_session and self._session is not None:
            await self._session.close()

    async def _ws_loop(self) -> None:
        ws_url = self.url.replace("http://", "ws://").replace("https://", "wss://") + "/api/websocket"
        backoff = WS_RETRY_S
        current = bool(self.states)  # the states were true a moment ago, so a difference is a change to announce
        while True:
            if not self.enabled():  # off: no connection until it is switched on
                await asyncio.sleep(5)
                continue
            try:
                connection = self.session.ws_connect(ws_url, heartbeat=WS_HEARTBEAT_S, max_msg_size=WS_MAX_MESSAGE)
                ws = await asyncio.wait_for(connection.__aenter__(), WS_SETUP_TIMEOUT_S)
                try:
                    before = self.states
                    await asyncio.wait_for(self._ws_sync(ws), WS_SETUP_TIMEOUT_S)
                    self.stale = False
                    backoff = WS_RETRY_S
                    await self._link(True)
                    if current:
                        await self._announce_changes(before)
                    current = True
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await self.handle_ws_message(json.loads(msg.data))
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
                finally:
                    await connection.__aexit__(None, None, None)
            except asyncio.CancelledError:
                raise
            except PermissionError as exc:
                rejected = exc
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("Home Assistant WebSocket down (%s); polling, retrying in %.0fs",
                            str(exc) or type(exc).__name__, backoff)
            self.problem, self.stale = "Home Assistant isn't answering", True
            try:
                current = await self._poll(backoff, current)
            except PermissionError as exc:
                rejected = exc
                break
            except Exception:  # noqa: BLE001 - one bad reading never ends the watch
                log.warning("Home Assistant poll stopped on an error; retrying", exc_info=True)
                current = False
            backoff = min(backoff * 2, WS_RETRY_MAX_S)
        await self._give_up(rejected)  # only a rejected token leaves the loop

    async def _give_up(self, exc: PermissionError) -> None:
        """A rejected token stays rejected, and repeating it can get this PC banned by Home Assistant."""
        self.problem, self.stale = _why(exc), True
        log.error("Home Assistant rejected the token; not retrying")
        await self._link(False)

    async def _poll(self, seconds: float, current: bool) -> bool:
        """Read over REST until it is time to try the socket again. True if the last read worked."""
        loop = asyncio.get_running_loop()
        retry_at = loop.time() + seconds
        while True:
            before = self.states
            try:
                await self.refresh()
            except PermissionError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.debug("Home Assistant poll failed (%s)", type(exc).__name__)
                self.problem, self.stale, current = _why(exc), True, False
                await self._link(False)
            else:
                self.stale = False
                await self._link(True)
                if current:
                    await self._announce_changes(before)
                current = True
            left = retry_at - loop.time()
            if left <= 0:
                return current
            await asyncio.sleep(min(left, POLL_S))

    async def _link(self, up: bool) -> None:
        """Tell the screens once when the house goes out of reach or comes back, so none keeps old lock states."""
        if up != self._linked:
            self._linked = up
            await self.bus.publish("device.link", {"connected": up, **({} if up else {"note": self.problem})})

    async def _ws_sync(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Sign in, subscribe, then read every state once. Subscribing first leaves no gap between the two."""
        hello = await ws.receive_json()
        if hello.get("type") != "auth_required":
            raise RuntimeError(f"unexpected HA greeting: {hello.get('type')}")
        await ws.send_json({"type": "auth", "access_token": self.token})
        reply = await ws.receive_json()
        if reply.get("type") == "auth_invalid":
            raise PermissionError("Home Assistant WebSocket auth failed")
        if reply.get("type") != "auth_ok":
            raise RuntimeError(f"unexpected HA auth reply: {reply.get('type')}")
        self._msg_id += 1
        await ws.send_json({"id": self._msg_id, "type": "subscribe_events", "event_type": "state_changed"})
        self._msg_id += 1
        wanted = self._msg_id
        await ws.send_json({"id": wanted, "type": "get_states"})
        while True:
            # events ahead of the get_states result are older than it, so they are dropped
            reply = await ws.receive_json()
            if reply.get("type") != "result":
                continue
            if not reply.get("success"):
                raise RuntimeError("Home Assistant refused the state subscription")
            if reply.get("id") == wanted:
                self.states = {item["entity_id"]: item for item in reply["result"]}
                return

    async def ws_command(self, payload: dict[str, Any], timeout: float = 15.0) -> Any:
        """One read-only WebSocket command (e.g. ``zwave_js/node_status``) on its own short connection.

        Returns the command's ``result``. Used for lookups the REST API doesn't offer; never for services.
        """
        if str(payload.get("type", "")).startswith("call_service"):
            raise ValueError("ws_command is for lookups; services go through call_service")
        ws_url = self.url.replace("http://", "ws://").replace("https://", "wss://") + "/api/websocket"

        async def run() -> Any:
            async with self.session.ws_connect(ws_url) as ws:
                hello = await ws.receive_json()
                if hello.get("type") != "auth_required":
                    raise RuntimeError(f"unexpected HA greeting: {hello}")
                await ws.send_json({"type": "auth", "access_token": self.token})
                if (await ws.receive_json()).get("type") != "auth_ok":
                    raise PermissionError("Home Assistant WebSocket auth failed")
                await ws.send_json({"id": 1, **payload})
                while True:
                    reply = await ws.receive_json()
                    if reply.get("id") == 1 and reply.get("type") == "result":
                        if not reply.get("success"):
                            err = reply.get("error") or {}
                            raise RuntimeError(f"{payload.get('type')} failed: {err.get('message', err)}")
                        return reply.get("result")

        return await asyncio.wait_for(run(), timeout)

    async def handle_ws_message(self, message: dict[str, Any]) -> None:
        if message.get("type") != "event":
            return
        data = message.get("event", {}).get("data", {})
        entity_id = data.get("entity_id")
        if not entity_id or "new_state" not in data:
            return
        old = self.states.get(entity_id, {}).get("state")
        new_state = data["new_state"] or {}  # null: the entity was removed
        if new_state:
            self.states[entity_id] = new_state
        elif self.states.pop(entity_id, None) is None:
            return
        await self._announce(entity_id, old, new_state)

    async def _announce_changes(self, before: dict[str, dict[str, Any]]) -> None:
        """Publish what a full read changed, as the events that were missed would have."""
        for entity_id in self._reverse:
            old, new = before.get(entity_id, {}), self.states.get(entity_id, {})
            if (old.get("state"), old.get("attributes")) != (new.get("state"), new.get("attributes")):
                await self._announce(entity_id, old.get("state"), new)

    async def _announce(self, entity_id: str, old: str | None, new_state: dict[str, Any]) -> None:
        mapped = self._reverse.get(entity_id)
        if not mapped:
            return
        kind, key = mapped
        source = "home_assistant"
        if (new_state.get("context") or {}).get("parent_id"):  # one of Home Assistant's own automations did it
            self.asked_by[(kind, key)] = ("automation", time.monotonic())
        if kind == "camera":  # a camera's person sensor: the event Frigate sends, once per off-to-on change
            if old == "off" and new_state.get("state") == "on":
                await self.bus.publish("vision.detection", {
                    "camera": key, "label": "person", "score": None, "zones": [], "event_id": None,
                    "phase": "new", "stationary": False, "source": source})
            return
        if kind == "motion":
            active = new_state.get("state") == "on"
            if active != (old == "on"):
                await self.bus.publish("sensor.motion", {"room": key, "active": active, "source": source})
        await self._changed(kind, key, self._describe(kind, key), source)

    # ------------------------------------------------------------------ mapping
    def _state(self, entity_id: str | None) -> dict[str, Any]:
        return self.states.get(entity_id or "", {}) if entity_id else {}

    def _describe(self, kind: str, key: str) -> dict[str, Any]:
        if kind == "light":
            return self._light(self.map["rooms"][key].get("light"))
        if kind == "switch":
            return {"name": key.replace("_", " ").capitalize(),
                    "on": self._state(_plugs(self.map)[key]).get("state") == "on"}
        if kind == "motion":
            st = self._state(self.map["rooms"][key].get("motion"))
            return {"motion": st.get("state") == "on", "last_motion": st.get("last_changed")}
        if kind == "lock":
            state = self._state(self.map["locks"][key]).get("state")  # None: unavailable, unknown, locking or missing
            locked = True if state == "locked" else \
                False if state in ("unlocked", "unlocking", "open", "opening", "jammed") else None
            return {"name": DOOR_NAMES.get(key, key), "locked": locked}
        if kind == "door":
            st = self._state(self.map["doors"][key])
            since = st.get("last_changed")
            return {"name": DOOR_NAMES.get(key, key.replace("_", " ").capitalize() + " door"),
                    "open": {"on": True, "off": False}.get(st.get("state")), **({"changed_at": since} if since else {})}
        if kind == "garage":
            st = self._state(self.map.get("garage"))
            since = st.get("last_changed")  # the open-too-long rule times the door from here
            return {"open": {"open": True, "opening": True, "closing": True, "closed": False}.get(st.get("state")), **({"changed_at": since} if since else {})}
        if kind == "thermostat":
            return self._thermostat()
        if kind == "house_mode":
            return {"mode": self._state(self.map.get("house_mode")).get("state", "home")}
        return {}

    def _light(self, value: str | list[str] | None) -> dict[str, Any]:
        """One reading for the room: on if any bulb is on, the lit bulbs' average brightness, the first one's color."""
        states = [self._state(e) for e in _ids(value)]
        lit = [s for s in states if s.get("state") == "on"]
        shown = [s.get("attributes", {}) for s in lit or states]
        levels = [a["brightness"] for a in shown if isinstance(a.get("brightness"), (int, float))]
        first = shown[0] if shown else {}
        kelvin = first.get("color_temp_kelvin") if first.get("color_mode") == "color_temp" else None
        return {
            "on": bool(lit),
            "brightness": round(sum(levels) / len(levels) / 255 * 100) if levels else 0,
            "color": _color(first) if shown else "white",
            **({"kelvin": int(kelvin)} if kelvin else {}),  # the exact warmth, so an undo puts back 2400, not 2700
            **({"partly": True} if 0 < len(lit) < len(states) else {}),  # so "on" isn't called "already on"
            # a bulb with its wall switch off reads "unavailable": that is unknown, never "off"
            **({"unreachable": True} if states and not any(s.get("state") in ("on", "off") for s in states) else {}),
        }

    def _temp_f(self, entity_id: str | None) -> float | None:
        """A room temperature sensor's reading in °F (converted from °C when HA reports Celsius)."""
        st = self._state(entity_id)
        try:
            value = float(st.get("state"))
        except (TypeError, ValueError):
            return None  # unavailable / unknown / not mapped
        unit = str(st.get("attributes", {}).get("unit_of_measurement") or "°F")
        return round(value * 9 / 5 + 32, 1) if "C" in unit else round(value, 1)

    def _thermostat(self) -> dict[str, Any]:
        st = self._state(self.map.get("thermostat"))
        attrs = st.get("attributes", {})
        return {
            "current_f": attrs.get("current_temperature"),
            "target_f": attrs.get("temperature"),
            "mode": st.get("state", "off"),
            "humidity": attrs.get("current_humidity"),
        }

    async def room_ids(self) -> list[str]:
        return list(self.map["rooms"])  # from the map, so a command still names its rooms while HA is away

    async def light_ids(self) -> list[str]:
        return [room for room, entities in self.map["rooms"].items() if entities.get("light")]

    async def door_ids(self) -> list[str]:
        return list(self.map["locks"])

    async def get_state(self) -> dict[str, Any]:
        if self.stale or not self.states:
            if self._ws_task is not None:  # the background task is retrying: a turn never waits on it
                return offline_state(unreachable_note(self.problem))
            try:
                await self.refresh()
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                return offline_state(unreachable_note(_why(exc)))
        rooms = {}
        for room, entities in self.map["rooms"].items():
            motion = self._state(entities.get("motion"))
            rooms[room] = {
                "name": ROOM_NAMES.get(room, room.replace("_", " ").title()),
                "light": self._light(entities.get("light")),
                **({} if entities.get("light") else {"no_light": True}),  # a room with no bulb gets no switch
                "motion": motion.get("state") == "on",
                "last_motion": motion.get("last_changed"),
            }
            if entities.get("motion") and motion.get("state") not in ("on", "off"):
                rooms[room]["motion_unreadable"] = True  # offline reads "no motion" above; say so instead
            temp = self._temp_f(entities.get("temperature"))
            if temp is not None:  # only rooms with a real sensor mapped ("temperature": "sensor.x") get one
                rooms[room]["temp_f"] = temp
        switches = {name: self._describe("switch", name) for name, entity in _plugs(self.map).items()
                    if self._state(entity).get("state") in ("on", "off")}  # an unplugged one has no reading
        return {
            **({"switches": switches} if switches else {}),
            "mode": self._describe("house_mode", "house")["mode"],
            "rooms": rooms,
            "locks": {door: self._describe("lock", door) for door in self.map["locks"]},
            **({"doors": {d: self._describe("door", d) for d in self.map["doors"]}} if self.map.get("doors") else {}),
            "garage": self._describe("garage", "garage") if self.map.get("garage") else {"open": None, "available": False},
            "thermostat": self._thermostat() if self.map.get("thermostat") else {},
            "scene": {},
            "hardware": "home_assistant",
            "asked_seq": self._ask_seq,
        }

    def _entity(self, section: str, key: str, field: str | None = None) -> Any:
        normalized = normalize_key(key).replace("_door", "") if section == "locks" else normalize_key(key)
        entry = self.map.get(section, {}).get(normalized)
        if field and isinstance(entry, dict):
            entry = entry.get(field)
        if not entry:
            raise ValueError(f"'{key}' is not mapped in the Home Assistant entity map")
        return entry

    # ------------------------------------------------------------------ actuators
    def _asked(self, kind: str, key: str, **want: Any) -> None:
        self._ask_seq += 1
        self._asks.append((self._ask_seq, kind, key, {k: v for k, v in want.items() if v is not None}))

    def asked_since(self, seq: int) -> list[tuple[str, str, dict[str, Any]]]:
        """Commands sent after the state that carried ``asked_seq == seq`` was read."""
        return [(kind, key, want) for n, kind, key, want in self._asks if n > seq]

    def _answering(self, entity: str, what: str) -> None:
        """Home Assistant answers 200 and does nothing for an unavailable device: never report that as done."""
        if self.states and self._state(entity).get("state") in (None, "unavailable"):
            raise HouseOffline(f"The {what} isn't responding, so nothing was sent.")

    def _answering_lights(self, value: Any, room: str) -> Any:
        """The room's bulbs Home Assistant still has and can reach: a renamed, removed or unavailable bulb gets 200
        and nothing happens, so it isn't sent, and a room with none left says so (D15-9)."""
        ids = _ids(value)
        if not self.states:
            return value
        live = [e for e in ids if self._state(e).get("state") not in (None, "unavailable")]
        if not live:
            raise NotResponding(f"The {normalize_key(room).replace('_', ' ')} light isn't responding, "
                                "so nothing was sent.")
        return value if len(live) == len(ids) else (live if isinstance(value, list) else live[0])

    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "user") -> dict[str, Any]:
        if normalize_key(room) in self.map["rooms"] and not self.map["rooms"][normalize_key(room)].get("light"):
            raise ValueError(f"There's no bulb in the {room.replace('_', ' ')} yet, so there's nothing to switch there.")
        entity = self._answering_lights(self._entity("rooms", room, "light"), room)
        if on is False or brightness == 0:
            await self.call_service("light", "turn_off", {"entity_id": entity})
            self._asked("light", normalize_key(room), on=False)
            self.asked_by[("light", normalize_key(room))] = (source, time.monotonic())
        else:
            data: dict[str, Any] = {"entity_id": entity}
            glow = self.map.get("light_default") or {}  # "turn the light on" with no level or colour named
            # ...only for a light that's off: Home Assistant's live state is the truth, and a plain "on" never writes
            # the saved default over a colour or level already set (Dec 7, fix list item 10: a colour flipped back)
            lit = any(self._state(e).get("state") == "on" for e in (entity if isinstance(entity, list) else [entity]))
            if brightness is None and not color and glow and not lit:
                data.update({k: glow[k] for k in ("brightness_pct", "color_temp_kelvin") if k in glow})
            if brightness is not None:
                data["brightness_pct"] = int(brightness)
            if color:
                if color in KELVIN:
                    data["color_temp_kelvin"] = KELVIN[color]
                elif re.fullmatch(r"\d{4}K", color):  # an exact warmth, from undo
                    data["color_temp_kelvin"] = int(color[:-1])
                else:
                    data["color_name"] = color
            await self.call_service("light", "turn_on", data)
            self._asked("light", normalize_key(room), on=True, brightness=brightness, color=color)
            self.asked_by[("light", normalize_key(room))] = (source, time.monotonic())
        return {"room": normalize_key(room), "requested": {"on": on, "brightness": brightness, "color": color}}

    def _show_bulbs(self) -> list[str]:
        return [e for e in self.map.get("light_show") or [] if isinstance(e, str) and e.startswith("light.")]

    def light_show_bulbs(self) -> int:
        return len(self._show_bulbs())

    async def light_show(self, data: dict[str, Any], bulb: int | None = None) -> None:
        """One step of a light show: ``light.turn_on`` on the bulbs listed under "light_show" in the map (all, or the
        ``bulb``-th), with colour, level, warmth and fade only. Lights only, so it can never touch anything else."""
        bulbs = self._show_bulbs()
        if not bulbs:
            raise ValueError("no bulbs are set for the light show")
        keep = {k: data[k] for k in ("rgb_color", "brightness_pct", "color_temp_kelvin", "transition") if k in data}
        await self.call_service("light", "turn_on", {"entity_id": bulbs if bulb is None else bulbs[bulb % len(bulbs)],
                                                     **keep})

    async def set_switch(self, name: str, on: bool, source: str = "user") -> dict[str, Any]:
        # a plug is only switched when the user asks (or takes it back), or on leaving/arriving if they listed it for that
        listed = {normalize_key(n) for k in ("leave_off", "arrive_on") for n in (self.map.get(k) or {})}
        if source != "undo" and not (source == "presence" and normalize_key(name) in listed):
            _person_only(source, "switch a plug")
        entity = _plugs(self.map).get(normalize_key(name))
        if not entity:
            raise ValueError(f"'{name}' is not a plug in the Home Assistant entity map")
        await self.call_service("switch", "turn_on" if on else "turn_off", {"entity_id": entity})
        self._asked("switch", normalize_key(name), on=bool(on))
        self.asked_by[("switch", normalize_key(name))] = (source, time.monotonic())
        return {"switch": normalize_key(name), "requested_on": on}

    async def set_lock(self, door: str, locked: bool, source: str = "user") -> dict[str, Any]:
        entity = self._entity("locks", door)
        if not locked:
            _person_only(source, "unlock a door")
        self._answering(entity, f"{normalize_key(door).replace('_', ' ')} lock")
        await self.call_service("lock", "lock" if locked else "unlock", {"entity_id": entity})
        self._asked("lock", normalize_key(door).replace("_door", ""), locked=bool(locked))
        return {"door": normalize_key(door), "requested_locked": locked}

    async def set_garage(self, open: bool, source: str = "user") -> dict[str, Any]:
        entity = self.map.get("garage")
        if not entity:
            raise ValueError("no garage cover in the Home Assistant entity map")
        if open:
            _person_only(source, "open the garage")
        self._answering(entity, "garage opener")
        await self.call_service("cover", "open_cover" if open else "close_cover", {"entity_id": entity})
        self._asked("garage", "garage", open=bool(open))
        return {"requested_open": open}

    async def set_thermostat(self, target_f: float | None = None, mode: str | None = None,
                             source: str = "user") -> dict[str, Any]:
        entity = self.map.get("thermostat")
        if not entity:
            raise ValueError("no thermostat in the Home Assistant entity map")
        self._answering(entity, "thermostat")
        if mode is not None:
            await self.call_service("climate", "set_hvac_mode", {"entity_id": entity, "hvac_mode": mode})
            self._asked("thermostat", "thermostat", mode=mode)
        if target_f is not None:
            await self.call_service("climate", "set_temperature", {"entity_id": entity, "temperature": target_f})
            self._asked("thermostat", "thermostat", target_f=target_f)
        return {"requested": {"target_f": target_f, "mode": mode}}

    async def set_house_mode(self, mode: str, source: str = "user") -> dict[str, Any]:
        entity = self.map.get("house_mode")
        if not entity:
            raise ValueError("no input_select for the house mode in the Home Assistant entity map")
        await self.call_service("input_select", "select_option", {"entity_id": entity, "option": mode})
        self._asked("mode", "house", mode=mode)
        return {"mode": mode}
