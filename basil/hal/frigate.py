"""Live cameras: RTSP streams (OpenCV), Frigate snapshots over HTTP, Frigate events over MQTT, and stills from
Home Assistant camera entities (the entity map's ``camera_images``)."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Awaitable, Callable

import aiohttp

from ..events import EventBus
from .base import CameraProvider

log = logging.getLogger(__name__)
RETRY_S = 60.0  # between tries while Frigate's camera list is still empty


def parse_frigate_event(payload: bytes | str) -> dict[str, Any] | None:
    """Turn a ``frigate/events`` MQTT message into a Basil ``vision.detection`` payload."""
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        return None
    after = data.get("after") or {}
    if not after.get("camera") or not after.get("label"):
        return None
    if data.get("type") not in ("new", "update", "end"):
        return None
    return {
        "camera": after["camera"],
        "label": after["label"],
        "score": after.get("top_score") or after.get("score"),
        "zones": after.get("current_zones") or [],
        "event_id": after.get("id"),
        "phase": data["type"],
        "stationary": bool(after.get("stationary")),
        "source": "frigate",
    }


class FrigateCameras(CameraProvider):
    mode = "live"

    def __init__(self, bus: EventBus, rtsp: dict[str, str] | None = None, frigate_url: str = "",
                 mqtt: dict[str, Any] | None = None, session: aiohttp.ClientSession | None = None,
                 ha_images: dict[str, str] | None = None,
                 ha_fetch: Callable[[str], Awaitable[bytes | None]] | None = None) -> None:
        super().__init__(bus)
        self.rtsp = dict(rtsp or {})
        self.ha_images = dict(ha_images or {}) if ha_fetch else {}
        self._ha_fetch = ha_fetch
        self.frigate_url = frigate_url.rstrip("/")
        self.mqtt_cfg = mqtt or {}
        self._session = session
        self._own = session is None
        self._captures: dict[str, Any] = {}
        self._frigate_cameras: list[str] = []
        self._tried_at = float("-inf")
        self._mqtt: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._own = True
        return self._session

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self.frigate_url:
            await self._read_frigate_cameras()
        if self.mqtt_cfg.get("host"):
            self._start_mqtt()

    async def _read_frigate_cameras(self) -> None:
        self._tried_at = time.monotonic()
        try:
            async with self.session.get(f"{self.frigate_url}/api/config",
                                        timeout=aiohttp.ClientTimeout(total=5)) as resp:
                resp.raise_for_status()
                config = await resp.json()
            self._frigate_cameras = sorted(config.get("cameras", {}))
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read Frigate config: %s", exc)

    def _start_mqtt(self) -> None:
        try:
            import paho.mqtt.client as mqtt  # type: ignore[import-not-found]
        except ImportError:
            log.warning("paho-mqtt is not installed; Frigate events are off (pip install basil[live])")
            return
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="basil")
        if self.mqtt_cfg.get("username"):
            client.username_pw_set(self.mqtt_cfg["username"], self.mqtt_cfg.get("password") or None)
        topic = self.mqtt_cfg.get("topic", "frigate/events")

        def on_connect(c: Any, userdata: Any, flags: Any, reason: Any, properties: Any = None) -> None:
            c.subscribe(topic)

        def on_message(c: Any, userdata: Any, msg: Any) -> None:
            event = parse_frigate_event(msg.payload)
            if event and self._loop is not None:
                asyncio.run_coroutine_threadsafe(self.bus.publish("vision.detection", event), self._loop)

        client.on_connect = on_connect
        client.on_message = on_message
        client.connect_async(self.mqtt_cfg["host"], int(self.mqtt_cfg.get("port", 1883)))
        client.loop_start()
        self._mqtt = client

    async def stop(self) -> None:
        if self._mqtt is not None:
            self._mqtt.loop_stop()
            self._mqtt.disconnect()
        for cap in self._captures.values():
            cap.release()
        self._captures.clear()
        if self._own and self._session is not None:
            await self._session.close()

    async def list_cameras(self) -> list[dict[str, Any]]:
        if self.frigate_url and not self._frigate_cameras and time.monotonic() - self._tried_at >= RETRY_S:
            await self._read_frigate_cameras()  # it was unreachable when Basil started
        cams = [{"id": cid, "name": cid.replace("_", " ").title(), "room": None, "source": "rtsp"}
                for cid in self.rtsp]
        cams += [{"id": cid, "name": cid.replace("_", " ").title(), "room": None, "source": "home_assistant"}
                 for cid in self.ha_images if cid not in self.rtsp]
        for cid in self._frigate_cameras:
            if cid not in self.rtsp and cid not in self.ha_images:
                cams.append({"id": cid, "name": cid.replace("_", " ").title(), "room": None, "source": "frigate"})
        return cams

    def _grab_rtsp(self, camera_id: str) -> bytes | None:
        try:
            import cv2  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("opencv-python is needed for RTSP cameras (pip install basil[vision])") from exc
        cap = self._captures.get(camera_id)
        if cap is None or not cap.isOpened():
            cap = cv2.VideoCapture(self.rtsp[camera_id])
            self._captures[camera_id] = cap
        cap.grab()  # drop one buffered frame so the picture is current
        ok, frame = cap.read()
        if not ok:
            cap.release()
            self._captures.pop(camera_id, None)
            return None
        ok, jpg = cv2.imencode(".jpg", frame)
        return bytes(jpg) if ok else None

    async def get_frame(self, camera_id: str) -> bytes | None:
        if camera_id in self.rtsp:
            return await asyncio.to_thread(self._grab_rtsp, camera_id)
        if camera_id in self.ha_images:
            return await self._ha_fetch(self.ha_images[camera_id])
        if self.frigate_url:
            async with self.session.get(f"{self.frigate_url}/api/{camera_id}/latest.jpg") as resp:
                if resp.status == 404:
                    raise ValueError(f"unknown camera '{camera_id}'")
                resp.raise_for_status()
                return await resp.read()
        raise ValueError(f"unknown camera '{camera_id}'")
