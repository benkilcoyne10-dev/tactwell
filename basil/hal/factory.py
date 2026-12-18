"""Pick the simulator or the live providers from ``HARDWARE_MODE``."""
from __future__ import annotations

import importlib.util
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..clock import Clock
from ..config import Settings
from ..events import EventBus
from .base import CameraProvider, SmartHomeProvider, SpeakerProvider

log = logging.getLogger(__name__)


@dataclass
class Hardware:
    home: SmartHomeProvider
    cameras: CameraProvider
    speakers: SpeakerProvider
    mode: str

    @property
    def simulated(self) -> bool:
        return self.mode == "simulator"

    async def start(self) -> None:
        await self.home.start()
        await self.cameras.start()
        await self.speakers.start()

    async def stop(self) -> None:
        for part in (self.cameras, self.home):
            await part.stop()
        await self.speakers.stop_all()


def build_hardware(settings: Settings, bus: EventBus, clock: Clock, **overrides: Any) -> Hardware:
    if settings.hardware_mode == "off":
        # no house until Home Assistant is live; the HUD speaker stays, it's how Basil's voice plays
        from .offline import NoCameras, NoHome
        from .simulator import SimulatedSpeakers

        home = overrides.get("home") or NoHome(bus)
        cameras = overrides.get("cameras") or NoCameras(bus)
        speakers = overrides.get("speakers") or SimulatedSpeakers(bus, local_playback=settings.local_playback)
        return Hardware(home, cameras, speakers, "off")
    if settings.hardware_mode == "simulator":
        from .simulator import SimulatedCameras, SimulatedHome, SimulatedSpeakers

        home = overrides.get("home") or SimulatedHome(bus, clock)
        cameras = overrides.get("cameras") or SimulatedCameras(bus, home, use_webcam=settings.local_webcam)
        speakers = overrides.get("speakers") or SimulatedSpeakers(bus, local_playback=settings.local_playback)
        return Hardware(home, cameras, speakers, "simulator")

    from .frigate import FrigateCameras

    home = overrides.get("home") or _live_home(settings, bus)
    ha_images = getattr(home, "map", {}).get("camera_images") or {}  # no house, or a stand-in: none
    cameras = overrides.get("cameras") or FrigateCameras(
        bus,
        ha_images=ha_images,
        ha_fetch=getattr(home, "camera_image", None),
        rtsp=settings.rtsp_cameras,
        frigate_url=settings.frigate_url,
        mqtt={"host": settings.mqtt_host, "port": settings.mqtt_port, "username": settings.mqtt_username,
              "password": settings.mqtt_password, "topic": settings.frigate_topic},
    )
    speakers = overrides.get("speakers") or _live_speakers(settings, bus)
    return Hardware(home, cameras, speakers, "live")


def _live_home(settings: Settings, bus: EventBus) -> SmartHomeProvider:
    """Home Assistant, or a house that says why it isn't there. A setup gap never stops Basil starting."""
    from .homeassistant import HomeAssistantHome, load_entity_map
    from .offline import NoHome, unreachable_note

    path = Path(settings.ha_entity_map)
    if not settings.ha_url:  # no Home Assistant: a paired Hue bridge, else added Kasa/Tapo devices
        from . import hue

        saved = hue.load(settings.data_dir)
        if saved:
            try:
                return hue.HueHome(bus, saved)
            except (hue.HueError, ValueError):
                log.warning("the saved Hue pairing couldn't be used", exc_info=True)
        from . import tplink

        hosts = tplink.load(settings.data_dir)
        if hosts:
            return tplink.KasaHome(bus, hosts)
    if not settings.ha_url or not settings.ha_token:
        why = "HA_URL or HA_TOKEN isn't set in .env"
    elif not path.is_file():
        why = f"the device map ({path.name}) doesn't exist yet"
    else:
        try:
            return HomeAssistantHome(bus, settings.ha_url, settings.ha_token, load_entity_map(path))
        except Exception:  # noqa: BLE001 - bad JSON or the wrong shape
            log.warning("the device map %s couldn't be used", path, exc_info=True)
            why = f"the device map ({path.name}) couldn't be read"
    log.warning("live mode without a house: %s", why)
    return NoHome(bus, note=unreachable_note(why))


def _live_speakers(settings: Settings, bus: EventBus) -> SpeakerProvider:
    """Cast speakers when some are configured; otherwise the PC / HUD speaker, exactly as in ``off`` mode (the speakerphone, the main speaker and the PC mic's echo handling all live there)."""
    from .simulator import SimulatedSpeakers

    if settings.cast_speakers:
        if importlib.util.find_spec("pychromecast") is not None:
            from .cast import CastSpeakers

            return CastSpeakers(bus, settings.cast_speakers, settings.data_dir / "media",
                                settings.public_base_url or f"http://{settings.host}:{settings.port}")
        log.warning("CAST_SPEAKERS is set but pychromecast isn't installed; Basil speaks on the PC / HUD instead")
    return SimulatedSpeakers(bus, local_playback=settings.local_playback)
