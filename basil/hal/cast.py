"""Live speakers: Google Home / Nest devices over Cast (pychromecast).

A Cast device fetches audio from a URL, so Basil saves the TTS file in its media
folder and serves it at ``BASIL_PUBLIC_BASE_URL/media/<file>``. That base URL must
be reachable from the speakers (your PC's LAN address, not 127.0.0.1).
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from pathlib import Path

from ..medialinks import sign
from typing import Any

from ..events import EventBus
from .base import SpeakerProvider, normalize_key

log = logging.getLogger(__name__)


class CastSpeakers(SpeakerProvider):
    mode = "live"

    def __init__(self, bus: EventBus, rooms: dict[str, str], media_dir: Path, public_base_url: str,
                 cast_module: Any = None) -> None:
        super().__init__(bus)
        self.rooms = {normalize_key(room): name for room, name in rooms.items()}
        self.media_dir = Path(media_dir)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.public_base_url = public_base_url.rstrip("/")
        self._pychromecast = cast_module
        self._devices: dict[str, Any] = {}
        self._browser: Any = None

    def _module(self) -> Any:
        if self._pychromecast is None:
            try:
                import pychromecast  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("pychromecast is needed for Cast speakers (pip install basil[live])") from exc
            self._pychromecast = pychromecast
        return self._pychromecast

    def _discover(self) -> None:
        module = self._module()
        casts, browser = module.get_listed_chromecasts(friendly_names=list(self.rooms.values()))
        self._browser = browser
        by_name = {c.cast_info.friendly_name: c for c in casts}
        for room, name in self.rooms.items():
            device = by_name.get(name)
            if device is None:
                log.warning("Cast speaker '%s' for %s not found on the network", name, room)
                continue
            try:
                device.wait(timeout=10)  # found but never connecting would hold Basil's start for ever
            except Exception as exc:  # noqa: BLE001
                log.warning("Cast speaker '%s' for %s didn't connect: %s", name, room, exc)
                continue
            self._devices[room] = device

    async def start(self) -> None:
        if not self.public_base_url:
            log.warning("The PUBLIC_BASE_URL line in .env is empty; Cast speakers cannot fetch audio")
        try:
            await asyncio.to_thread(self._discover)
        except Exception as exc:  # noqa: BLE001 - no Cast, no network: Basil still starts
            log.warning("Cast speakers didn't start (%s); none are online", exc)

    async def list_speakers(self) -> list[dict[str, Any]]:
        return [{"id": name, "name": name, "room": room, "online": room in self._devices}
                for room, name in self.rooms.items()]

    def _save(self, audio: bytes, mime: str) -> str:
        ext = "mp3" if "mpeg" in mime or "mp3" in mime else "wav"
        name = f"tts-{int(time.time())}-{uuid.uuid4().hex[:6]}.{ext}"
        (self.media_dir / name).write_bytes(audio)
        self._cleanup()
        return f"{self.public_base_url}/media/{name}?{sign(name)}"  # the link stops working in 15 minutes

    def _cleanup(self, keep_s: float = 3600) -> None:
        cutoff = time.time() - keep_s
        for path in self.media_dir.glob("tts-*"):
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)

    def _play(self, room: str, url: str, mime: str) -> None:
        device = self._devices[room]
        controller = device.media_controller
        controller.play_media(url, mime)
        controller.block_until_active(timeout=10)

    async def speak(self, room: str | None, text: str, audio: bytes | None = None,
                    mime: str = "audio/wav") -> dict[str, Any]:
        targets = list(self._devices) if room in (None, "", "all", "everywhere") else [normalize_key(room)]
        if not targets:  # "all" with nothing found: an empty list would report spoken
            raise ValueError("no Cast speaker online")
        missing = [t for t in targets if t not in self._devices]
        if missing:
            raise ValueError(f"no Cast speaker online for {', '.join(missing)}")
        if audio is None:
            raise RuntimeError("Cast speakers need rendered TTS audio; check the TTS backend")
        url = self._save(audio, mime)
        await asyncio.gather(*(asyncio.to_thread(self._play, t, url, mime) for t in targets))
        await self.bus.publish("speaker.play", {"rooms": targets, "text": text, "url": url, "mime": mime})
        return {"spoken": True, "rooms": targets, "url": url}

    async def stop(self, room: str | None = None) -> None:
        targets = list(self._devices) if room is None else [normalize_key(room)]
        for target in targets:
            device = self._devices.get(target)
            if device is not None:
                await asyncio.to_thread(device.media_controller.stop)
        await self.bus.publish("speaker.stop", {"room": room})
