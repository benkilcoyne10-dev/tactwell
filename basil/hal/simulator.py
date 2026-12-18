"""The virtual house: lights, locks, garage, thermostat, motion, cameras and speakers.

Everything is in memory and every change goes out on the event bus as
``device.changed``, exactly like the live Home Assistant provider, so the HUD,
autonomy rules and gym mode cannot tell the difference.
"""
from __future__ import annotations

import asyncio
import base64
import copy
import io
import logging
import os
import re
import threading
import time
from contextvars import ContextVar
from typing import Any

from PIL import Image

from ..clock import Clock
from ..events import EventBus
from .base import DOOR_NAMES, ROOM_NAMES, CameraProvider, SmartHomeProvider, SpeakerProvider, normalize_key
from .render import render_scene

log = logging.getLogger(__name__)

HOUSE_MODES = ("home", "away", "night")
THERMOSTAT_MODES = ("heat", "cool", "auto", "off")
COLORS = ("warm", "white", "daylight", "red", "green", "blue", "purple", "orange")


class SimulatedHome(SmartHomeProvider):
    mode = "simulator"

    def __init__(self, bus: EventBus, clock: Clock | None = None) -> None:
        super().__init__(bus)
        self.clock = clock or Clock()
        self.scene: dict[str, Any] = {}  # what the virtual cameras "see": package, courier, visitor...
        self._lock = asyncio.Lock()
        self.reset()

    def reset(self) -> None:
        self.rooms: dict[str, dict[str, Any]] = {
            key: {
                "name": name,
                "light": {"on": False, "brightness": 80, "color": "warm"},
                "motion": False,
                "last_motion": None,
            }
            for key, name in ROOM_NAMES.items()
        }
        self.locks = {key: {"name": name, "locked": True} for key, name in DOOR_NAMES.items()}
        self.garage = {"open": False, "changed_at": time.time()}
        self.thermostat = {"current_f": 68.0, "target_f": 68.0, "mode": "heat", "humidity": 40}
        self.house_mode = "home"
        self.scene = {}

    # ------------------------------------------------------------------ helpers
    def _room(self, room: str) -> str:
        key = normalize_key(room)
        aliases = {"living": "living_room", "lounge": "living_room", "front_porch": "porch",
                   "garage": "gym", "home_gym": "gym"}
        key = aliases.get(key, key)
        if key not in self.rooms:
            raise ValueError(f"unknown room '{room}'. Rooms: {', '.join(self.rooms)}")
        return key

    def _door(self, door: str) -> str:
        key = normalize_key(door).replace("_door", "")
        if key not in self.locks:
            raise ValueError(f"unknown door '{door}'. Doors: {', '.join(self.locks)}")
        return key

    async def get_state(self) -> dict[str, Any]:
        return {
            "mode": self.house_mode,
            "time": self.clock.now().isoformat(timespec="seconds"),
            "rooms": copy.deepcopy(self.rooms),
            "locks": copy.deepcopy(self.locks),
            "garage": copy.deepcopy(self.garage),
            "thermostat": copy.deepcopy(self.thermostat),
            "scene": copy.deepcopy(self.scene),
            "hardware": "simulator",
        }

    # ------------------------------------------------------------------ actuators
    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "user") -> dict[str, Any]:
        key = self._room(room)
        light = self.rooms[key]["light"]
        if color is not None and color.lower() not in COLORS:  # check before changing anything
            raise ValueError(f"color must be one of {', '.join(COLORS)}")
        if brightness is not None:
            if not 0 <= int(brightness) <= 100:
                raise ValueError("brightness must be 0 to 100")
            light["brightness"] = int(brightness)
            if on is None:
                on = int(brightness) > 0
        if color is not None:
            light["color"] = color.lower()
        if on is not None:
            light["on"] = bool(on)
        await self._changed("light", key, dict(light), source)
        return {"room": key, **light}

    async def set_lock(self, door: str, locked: bool, source: str = "user") -> dict[str, Any]:
        key = self._door(door)
        self.locks[key]["locked"] = bool(locked)
        await self._changed("lock", key, dict(self.locks[key]), source)
        return {"door": key, **self.locks[key]}

    async def set_garage(self, open: bool, source: str = "user") -> dict[str, Any]:
        if self.garage["open"] != bool(open):
            self.garage["changed_at"] = self.clock.now().timestamp()
        self.garage["open"] = bool(open)
        await self._changed("garage", "garage", dict(self.garage), source)
        return dict(self.garage)

    async def set_thermostat(self, target_f: float | None = None, mode: str | None = None,
                             source: str = "user") -> dict[str, Any]:
        if target_f is not None:
            if not 50 <= float(target_f) <= 90:
                raise ValueError("target temperature must be 50 to 90 °F")
            self.thermostat["target_f"] = round(float(target_f), 1)
        if mode is not None:
            if mode not in THERMOSTAT_MODES:
                raise ValueError(f"mode must be one of {', '.join(THERMOSTAT_MODES)}")
            self.thermostat["mode"] = mode
        await self._changed("thermostat", "thermostat", dict(self.thermostat), source)
        return dict(self.thermostat)

    async def set_house_mode(self, mode: str, source: str = "user") -> dict[str, Any]:
        if mode not in HOUSE_MODES:
            raise ValueError(f"house mode must be one of {', '.join(HOUSE_MODES)}")
        self.house_mode = mode
        await self._changed("house_mode", "house", {"mode": mode}, source)
        return {"mode": mode}

    # ------------------------------------------------------------------ sensors
    async def trigger_motion(self, room: str, active: bool = True, source: str = "simulator") -> dict[str, Any]:
        key = self._room(room)
        entry = self.rooms[key]
        entry["motion"] = bool(active)
        if active:
            entry["last_motion"] = self.clock.now().timestamp()
        await self.bus.publish("sensor.motion", {"room": key, "active": bool(active),
                                                 "ts": entry["last_motion"], "source": source})
        await self._changed("motion", key, {"motion": entry["motion"], "last_motion": entry["last_motion"]}, source)
        return {"room": key, "motion": entry["motion"]}

    async def set_scene(self, camera_scene: dict[str, Any], source: str = "simulator") -> None:
        self.scene.update(camera_scene)
        for key in [k for k, v in self.scene.items() if not v]:
            del self.scene[key]
        await self.bus.publish("scene.changed", {"scene": dict(self.scene), "source": source})

    async def tick(self, minutes: float = 1.0) -> dict[str, Any]:
        """Advance the physics a little: the room temperature drifts toward the target."""
        t = self.thermostat
        if t["mode"] != "off":
            step = 0.5 * minutes
            diff = t["target_f"] - t["current_f"]
            heating = t["mode"] in ("heat", "auto") and diff > 0
            cooling = t["mode"] in ("cool", "auto") and diff < 0
            if heating or cooling:
                t["current_f"] = round(t["current_f"] + max(-step, min(step, diff)), 1)
                await self._changed("thermostat", "thermostat", dict(t), "simulator")
        return dict(t)


class SimulatedCameras(CameraProvider):
    """Virtual cameras rendered from house state, plus uploaded images and the PC webcam."""

    mode = "simulator"
    CAMERAS = (
        {"id": "front_porch", "name": "Front porch", "room": "porch"},
        {"id": "garage", "name": "Garage", "room": "gym"},
        {"id": "backyard", "name": "Backyard", "room": "kitchen"},
        {"id": "gym", "name": "Home gym", "room": "gym"},
    )

    def __init__(self, bus: EventBus, home: SimulatedHome, use_webcam: bool = False) -> None:
        super().__init__(bus)
        self.home = home
        self.use_webcam = use_webcam
        self.uploads: dict[str, bytes] = {}
        self._webcam: Any = None

    async def list_cameras(self) -> list[dict[str, Any]]:
        cams = [dict(c, source="upload" if c["id"] in self.uploads else "virtual") for c in self.CAMERAS]
        if self.use_webcam or "webcam" in self.uploads:
            cams.append({"id": "webcam", "name": "PC webcam", "room": "living_room",
                         "source": "upload" if "webcam" in self.uploads else "webcam"})
        return cams

    async def upload(self, camera_id: str, data: bytes) -> dict[str, Any]:
        """Use an uploaded picture as the camera's feed (converted to JPEG)."""
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"not an image: {exc}") from exc
        image = image.convert("RGB")
        image.thumbnail((1280, 1280))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
        self.uploads[camera_id] = buffer.getvalue()
        await self.bus.publish("camera.upload", {"camera": camera_id, "bytes": len(self.uploads[camera_id])})
        return {"camera": camera_id, "width": image.width, "height": image.height}

    def clear_upload(self, camera_id: str) -> bool:
        return self.uploads.pop(camera_id, None) is not None

    def _grab_webcam(self) -> bytes | None:
        try:
            import cv2  # type: ignore[import-not-found]
        except ImportError:
            log.warning("opencv-python is not installed; the webcam feed is unavailable")
            self.use_webcam = False
            return None
        if self._webcam is None:
            self._webcam = cv2.VideoCapture(0)
        ok, frame = self._webcam.read()
        if not ok:
            return None
        ok, jpg = cv2.imencode(".jpg", frame)
        return bytes(jpg) if ok else None

    async def get_frame(self, camera_id: str) -> bytes | None:
        if camera_id in self.uploads:
            return self.uploads[camera_id]
        if camera_id == "webcam":
            if not self.use_webcam:
                return None
            return await asyncio.to_thread(self._grab_webcam)
        if camera_id not in {c["id"] for c in self.CAMERAS}:
            raise ValueError(f"unknown camera '{camera_id}'")
        state = await self.home.get_state()
        return await asyncio.to_thread(render_scene, camera_id, state, self.home.scene, self.home.clock.now())

    async def stop(self) -> None:
        if self._webcam is not None:
            self._webcam.release()
            self._webcam = None


class SimulatedSpeakers(SpeakerProvider):
    """A virtual Nest speaker per room. Audio goes to the HUD (and optionally the PC speakers)."""

    mode = "simulator"

    def __init__(self, bus: EventBus, rooms: list[str] | None = None, local_playback: bool = False) -> None:
        super().__init__(bus)
        self.rooms = rooms or list(ROOM_NAMES)
        self.local_playback = local_playback
        # () -> the Bluetooth speaker on this PC that Windows plays through (the main speaker D12 on the user's desk), or None.
        # While there is one, Basil's announcements play from the PC itself, so he's heard with no HUD open, and the
        # HUD on this PC stays quiet for them ("local" on the event) so nothing plays twice.
        self.local_fn: Any = None
        self._play, self._stop_play = play_locally, stop_locally  # tests swap them
        # until when (time.monotonic) this PC is saying something out loud on a speaker the speakerphone can't cancel (the main speaker): the PC mic ignores anything that starts in that time, so Basil never answers his own voice
        # (basil/voice/local_mic.py)
        self.busy_until = 0.0
        # ...and until when he's talking on the speakerphone itself, whose echo cancelling takes his voice out of its own mic:
        # only a sound that started after he began and ends inside this is dropped, so the user's question that began
        # before or over "Yes?" is kept
        self.conv_until = 0.0
        self.conv_since = 0.0
        # what he's saying in that stretch, sentence by sentence: a "hey basil" heard while he says his own name may be
        # him, so the PC mic doesn't stop him for it (barge-in)
        self.conv_texts: list[str] = []
        # A two-way speakerphone for conversation, another speaker for music and announcements.
# A name ("desk mic"): answers to the PC mic play on that device, one sentence
        # after another; "" plays them like everything else (Windows' default output).
        self.conversation_device = ""
        self._play_on = play_on_device  # tests swap it
        # Basil's own voice (announcements and answers alike) plays on the speakerphone and nowhere else, so the main
        # speaker stays free for music and games. While on and a conversation device is named, nothing goes to
        # Windows' default output or another desk speaker; no desk mic means silence and a notice, never a fallback.
        self.desk_mic_only = DESK_MIC_ONLY
        self._conv: Any = None  # one player thread, so streamed sentences keep their order
        self._local: Any = None  # the same for queued clips on this PC's own speakers (supports_queue)
        self.playing: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []
        self.stations_fn: Any = None  # () -> names of the station screens online (basil/app.py), for the log

    def _bt_speaker(self) -> bool:
        try:
            return bool(self.local_fn is not None and self.local_fn())
        except Exception:  # noqa: BLE001 - a failed check never blocks Basil's voice
            log.debug("bluetooth speaker check failed", exc_info=True)
            return False

    async def list_speakers(self) -> list[dict[str, Any]]:
        return [{"id": f"{room}_speaker", "name": f"{ROOM_NAMES.get(room, room)} speaker", "room": room}
                for room in self.rooms]

    @property
    def supports_queue(self) -> bool:
        """The HUD plays queued clips back to back; PC playback (winsound) can't queue, so not then, unless the faster
        first sound is on (brain/firstsound.py): then this PC plays queued clips one after another on its own player
        thread, so the first sentence is heard while the rest of the reply is still being written."""
        from ..brain import firstsound

        return not self.local_playback or firstsound.enabled()

    async def speak(self, room: str | None, text: str, audio: bytes | None = None,
                    mime: str = "audio/wav", queue: bool = False, client: str | None = None,
                    volume: float = 1.0) -> dict[str, Any]:
        targets = self.rooms if room in (None, "", "all", "everywhere") else [normalize_key(room)]
        # a timer or reminder set at the tablet or phone carries that name, which is no speaker: everywhere instead,
        # and every station screen gets its own copy so the tablet hears it
        station = targets[0] not in self.rooms and targets[0] in {
            "tablet", "phone", *(self.stations_fn() if self.stations_fn is not None else [])}
        if station:
            targets = self.rooms
        for target in targets:
            if target not in self.rooms:
                raise ValueError(f"no speaker in '{room}'")
        entry = {"rooms": targets, "text": text, "ts": time.time(), "has_audio": audio is not None}
        self.history.append(entry)
        del self.history[:-200]  # runs for months: keep the newest
        for target in targets:
            self.playing[target] = entry
        volume = max(0.0, min(1.0, float(volume)))
        pinned = self.desk_mic_only and bool(self.conversation_device)
        pc_voice = client == PC_MIC_CLIENT or ASKED_AT_PC.get() or (
            pinned and (client is None or self.local_playback))
        # an urgent alert nobody asked for also goes to every station screen with its own copy, whatever this PC plays
        # it on (the user may be on the other floor); the HUD on this PC stays quiet, so no room hears it twice
        urgent = {"urgent": True} if (URGENT.get() or station) and client is None else {}
        if urgent:
            online = self.stations_fn() if self.stations_fn is not None else []
            log.info("urgent alert: this PC and station screens (online: %s)", ", ".join(online) or "none")
        if audio and self.conversation_device and pc_voice:
            # an answer to someone at this PC (its own mic, or the HUD here): on the conversation speaker (the speakerphone,
            # whose echo cancelling then keeps Basil out of its own mic), never the announcement speaker
            clip = softer(audio, volume) if volume < 0.999 else audio
            # the clip, plus what waits in the speaker's buffer ahead of it (StandingStream.LATENCY_S)
            self._conv_talk(wav_seconds(clip) + 0.2 + StandingStream.LATENCY_S, text)
            await self.bus.publish("speaker.play", {
                "rooms": targets, "text": text, "mime": mime,
                "audio_b64": base64.b64encode(audio).decode() if urgent else None,
                "queue": queue, "client": client, "volume": volume, "local": True, **urgent})
            self._conversation_player().submit(self._play_on, clip, self.conversation_device, *self._pin())
            return {"spoken": True, "rooms": targets, "local": True, **urgent}
        # the PC plays it itself: always with BASIL_LOCAL_PLAYBACK, and announcements while a Bluetooth speaker is
        # on (a reply to one HUD still plays on that HUD)
        local = bool(audio) and (self.local_playback or (client is None and self._bt_speaker()))
        await self.bus.publish("speaker.play", {
            "rooms": targets,
            "text": text,
            "mime": mime,
            # the PC is playing it: no HUD gets the clip (exactly one device speaks, and a HUD still on an older build
            # can't play it twice), and the flag keeps newer ones quiet too
            "audio_b64": base64.b64encode(audio).decode() if audio and (urgent or not local) else None,
            "queue": queue,
            "client": client,  # the HUD that asked; None = an announcement
            "volume": volume,  # night voice plays softer
            "local": local,
            **urgent,
        })
        if local and audio:
            clip = softer(audio, volume) if volume < 0.999 else audio
            # plus the Bluetooth speaker's own delay: the sound leaves the main speaker a beat after it leaves the PC
            self.busy_until = max(self.busy_until, time.monotonic()) + wav_seconds(clip) + 0.35
            if queue and self.local_playback and self.supports_queue:  # clip after clip, in order, never at once
                self._local_player().submit(self._play, clip)
            else:
                asyncio.get_running_loop().run_in_executor(None, self._play, clip)
        return {"spoken": True, "rooms": targets, **({"local": True} if local else {}), **urgent}

    def _pin(self) -> tuple[bool, ...]:
        """Extra play_on_device argument: strict (desk mic only, no fallback) while the pin is on."""
        return (True,) if self.desk_mic_only else ()

    def chime(self) -> bool:
        """A short two-note tone on the conversation speaker (the speakerphone) the moment "hey basil" is heard, like the
        tablet's beep: The user knows he was heard and asks right away, instead of waiting for a "Yes?". The speakerphone's echo cancelling keeps it out of its own mic. False when there's no conversation speaker."""
        if not self.conversation_device:
            return False
        clip = wake_chime()
        self._conv_talk(wav_seconds(clip) + 0.1)
        self._conversation_player().submit(self._play_on, clip, self.conversation_device, *self._pin())
        return True

    def _conv_talk(self, seconds: float, text: str = "") -> None:
        """Basil talks on the conversation speaker for this long more: when that stretch began, until when, and what
        he says in it."""
        now = time.monotonic()
        if self.conv_until < now:
            self.conv_since, self.conv_texts = now, []
        self.conv_until = max(self.conv_until, now) + seconds
        if text:
            self.conv_texts.append(text)

    def _local_player(self) -> Any:
        """One thread for queued clips on this PC's speakers (see supports_queue)."""
        if self._local is None:
            from concurrent.futures import ThreadPoolExecutor

            self._local = ThreadPoolExecutor(max_workers=1, thread_name_prefix="basil-pc-clips")
        return self._local

    def _conversation_player(self) -> Any:
        if self._conv is None:
            from concurrent.futures import ThreadPoolExecutor

            self._conv = ThreadPoolExecutor(max_workers=1, thread_name_prefix="basil-pc-voice")
        return self._conv

    async def stop(self, room: str | None = None) -> None:
        if room is None:
            self.playing.clear()
        else:
            self.playing.pop(normalize_key(room), None)
        # Cut short, never stretched: when nothing was playing, these stay in the past. Stopping
# that set them to "now" on every "Hey Basil", so the PC mic took the question the user was already asking for Basil's
        # own voice and dropped it; only "Hey Basil, what time is it" said in one breath got through.
        if self._conv is not None:  # what's queued for the conversation speaker goes too
            self._conv.shutdown(wait=False, cancel_futures=True)
            self._conv = None
            self.conv_until = min(self.conv_until, time.monotonic())
            asyncio.get_running_loop().run_in_executor(None, stop_device_playback)
        if self._local is not None:  # queued clips that haven't played yet go too
            self._local.shutdown(wait=False, cancel_futures=True)
            self._local = None
        if self.local_playback or self._bt_speaker():
            self.busy_until = min(self.busy_until, time.monotonic())  # the mic listens again right away
            asyncio.get_running_loop().run_in_executor(None, self._stop_play)
        await self.bus.publish("speaker.stop", {"room": room})


def wake_chime(rate: int = 22050) -> bytes:
    """The "I'm listening" tone: two soft rising notes, 0.18 s, as a 16-bit mono WAV."""
    import array
    import math
    import wave

    samples = array.array("h")
    for hz, start, length in ((660.0, 0.0, 0.08), (880.0, 0.09, 0.09)):
        n0, n = int(start * rate), int(length * rate)
        while len(samples) < n0:
            samples.append(0)
        for i in range(n):
            fade = min(1.0, i / (0.01 * rate), (n - i) / (0.02 * rate))  # no clicks at either end
            samples.append(int(0.22 * 32767 * fade * math.sin(2 * math.pi * hz * i / rate)))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return out.getvalue()


def wav_seconds(wav: bytes) -> float:
    """How long a WAV clip plays; 0 for anything that isn't one."""
    import wave

    try:
        with wave.open(io.BytesIO(wav)) as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except (wave.Error, EOFError, ValueError):
        return 0.0


def softer(wav: bytes, volume: float) -> bytes:
    """The night voice for PC playback: 16-bit PCM scaled down (winsound has no volume of its own). Anything else
    plays as it came."""
    import array
    import wave

    try:
        with wave.open(io.BytesIO(wav)) as w:
            params, frames = w.getparams(), w.readframes(w.getnframes())
        if params.sampwidth != 2:
            return wav
        k = max(0.0, min(1.0, volume))
        samples = array.array("h", frames)
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setparams(params)
            w.writeframes(array.array("h", (int(s * k) for s in samples)).tobytes())
        return out.getvalue()
    except (wave.Error, EOFError, ValueError):
        return wav


def stop_locally() -> None:
    """Cut what the PC is saying (the user talked over Basil, or "stop")."""
    try:
        import winsound  # type: ignore[import-not-found]

        winsound.PlaySound(None, 0)
        return
    except ImportError:
        pass
    try:
        import sounddevice as sd  # type: ignore[import-not-found]

        sd.stop()
    except Exception:  # noqa: BLE001
        log.debug("stopping local playback failed", exc_info=True)


PC_MIC_CLIENT = "pc-mic"  # a turn the PC's own mic heard (basil/voice/local_mic.py): answered where it was heard
# The user asked at this PC itself: the HUD here (Talk, "Read it to me", the morning briefing). Basil answers on the
# conversation speaker (the speakerphone) too, like a turn the PC mic heard; the main speaker is for Spotify and the announcements
# nobody asked for.
ASKED_AT_PC: ContextVar[bool] = ContextVar("basil_asked_at_pc", default=False)
# set while an urgent notice is being spoken (basil/cos/checkins.py)
URGENT: ContextVar[bool] = ContextVar("basil_urgent_alert", default=False)


class StandingStream:
    """An output stream that stays open on one device: Basil's sentences are queued into it and silence plays between
    them. Opening a fresh stream for every sentence lost the start of each one while the speakerphone woke up ("some
    words like the first one are cut off"); a freshly opened stream also starts with a moment of silence."""

    RATE = 48000
    LEAD_S = 0.25
    # Half a second of sound waits at the device. The stream
    # is fed by a Python callback, and Basil's process (the brain streaming, the server, the wake word, Kokoro and
    # Parakeet) can keep Python busy past the 0.18 s Windows buffered by default: a silent test saw a 193 ms wait.
    LATENCY_S = 0.5

    def __init__(self, idx: int | None = None, sd_module: Any = None) -> None:
        import collections
        import threading

        import numpy as np

        self._np = np
        self._lock = threading.Lock()
        self._queue: collections.deque[Any] = collections.deque([np.zeros(int(self.RATE * self.LEAD_S), np.float32)])
        self._stream: Any = None
        self._filled_at = time.monotonic()
        self.dropouts, self.longest_wait = 0, 0.0  # underflows, and the longest wait between callbacks, since asked
        if sd_module is not None:
            self._stream = sd_module.OutputStream(samplerate=self.RATE, channels=1, dtype="float32", device=idx,
                                                  callback=self.fill, latency=self.LATENCY_S)
            self._stream.start()

    def take_dropouts(self) -> tuple[int, float]:
        """Underflows and the longest wait for a callback since the last call (each sentence asks), then zero."""
        out = (self.dropouts, self.longest_wait)
        self.dropouts, self.longest_wait = 0, 0.0
        return out

    def fill(self, outdata: Any, frames: int, time_info: Any = None, status: Any = None) -> None:
        """The device asks for ``frames`` samples: queued speech, then silence."""
        now = time.monotonic()
        self.longest_wait = max(self.longest_wait, now - self._filled_at)
        if status is not None and getattr(status, "output_underflow", False):
            self.dropouts += 1
        self._filled_at = now
        out = outdata[:, 0] if getattr(outdata, "ndim", 1) == 2 else outdata
        filled = 0
        with self._lock:
            while filled < frames and self._queue:
                chunk = self._queue[0]
                take = min(len(chunk), frames - filled)
                out[filled:filled + take] = chunk[:take]
                filled += take
                if take == len(chunk):
                    self._queue.popleft()
                else:
                    self._queue[0] = chunk[take:]
        out[filled:frames] = 0.0

    STALE_S = 2.0  # an open stream asks for sound every few milliseconds

    @property
    def alive(self) -> bool:
        """Open, and the device still asks for sound. Windows takes the devices away from a session that leaves the
        screen and the stream never says so: it stays "active" while its callbacks have stopped."""
        return (self._stream is not None and bool(getattr(self._stream, "active", False))
                and time.monotonic() - self._filled_at < self.STALE_S)

    def play(self, samples: Any, rate: int) -> float:
        """Queue a clip; returns how long until everything queued has played."""
        np = self._np
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if rate != self.RATE and len(x):
            x = np.interp(np.arange(0, len(x), rate / self.RATE), np.arange(len(x)), x).astype(np.float32)
        with self._lock:
            pending = sum(len(c) for c in self._queue)
            self._queue.append(x)
        return (pending + len(x)) / self.RATE

    def clear(self) -> None:
        with self._lock:
            self._queue.clear()


_standing: dict[str, StandingStream] = {}


_closers: list[threading.Thread] = []  # dropped streams still inside abort/close


def _close_stream(stream: Any) -> None:
    inner = getattr(stream, "_stream", None)
    for step in ("abort", "close"):
        try:
            getattr(inner, step)()
        except Exception:  # noqa: BLE001 - it may be dead already
            pass


def _drop_stream(name: str) -> None:
    """Take a dead or failed stream out of use and close it on its own thread: a dead device can hang close."""
    _closers[:] = [t for t in _closers if t.is_alive()]
    stream = _standing.pop(name, None)
    if stream is not None:
        closer = threading.Thread(target=_close_stream, args=(stream,), daemon=True)
        closer.start()
        _closers.append(closer)


def close_standing_streams() -> None:
    """Close the speaker streams (PortAudio is about to re-read Windows' devices); the next sentence opens a new one.
    Waits for dropped ones too: PortAudio can't restart under a close that's still running."""
    for name in list(_standing):
        _close_stream(_standing.pop(name, None))
    for closer in list(_closers):
        closer.join()


# () -> the names of the Bluetooth audio devices connected to this PC ("desk speaker D12", "desk mic OfficeCore Luna"), from
# Basil's Bluetooth scan (app.py); and (text) -> a notice for the user when his desk answers change speaker
BLUETOOTH_NAMES: Any = None
DESK_NOTE: Any = None
_desk_route: dict[str, Any] = {"name": None}  # None: nothing said yet  # the speaker desk answers last went to, so a change of speaker is said once


def _endpoint_muted(name: str) -> bool:
    """Windows has this speaker muted (the laptop's own, on this PC): it would play Basil to no one."""
    try:
        from .. import wasapi

        owned = wasapi.com_init()
        try:
            return bool(wasapi.endpoint_volume(name).get("muted"))
        finally:
            wasapi.com_done(owned)
    except Exception:  # noqa: BLE001 - can't tell: as if it isn't
        return False


DESK_MIC_ONLY = os.environ.get("BASIL_DESK_MIC_ONLY", "true").strip().lower() not in ("0", "false", "no", "off")


def desk_speakers(devices: list[dict[str, Any]], want: str, bluetooth: list[str], muted: Any = None,
                  strict: bool = False) -> list[int]:
    """Where an answer to someone at this PC can play, best first: the conversation speaker as set (the speakerphone on
    USB), the PC's own wired speakers, the conversation speaker over Bluetooth (it's still at the desk), then other
    wired outputs (a monitor). Never another Bluetooth speaker: Otherwise, with the speakerphone's USB name missing,
    desk answers would go to the Windows default, which may be in
another room. Muted speakers are left out."""
    want = want.lower()
    base = want.replace("speakers (", "").strip(" (")  # "desk mic"
    bt = [b.lower() for b in bluetooth if b]
    host = next((d.get("hostapi") for d in devices if d.get("max_output_channels", 0) > 0), None)
    outs = [(i, str(d.get("name", ""))) for i, d in enumerate(devices)
            if d.get("max_output_channels", 0) > 0 and d.get("hostapi", host) == host
            and not re.search(r"sound mapper|primary sound", str(d.get("name", "")), re.I)]
    is_muted = muted or (lambda n: False)

    def on_bt(n: str) -> bool:
        low = n.lower()
        return any(b in low or low.split("(")[-1].strip(" )") in b for b in bt)

    tiers: list[list[int]] = [
        [i for i, n in outs if want in n.lower()],
        [i for i, n in outs if n.lower().startswith("speakers (") and not on_bt(n) and base not in n.lower()],
        [i for i, n in outs if base and base in n.lower() and want not in n.lower()],
        [i for i, n in outs if not on_bt(n) and not n.lower().startswith("speakers (") and base not in n.lower()],
    ]
    if strict:  # only the named speaker (USB, or the same one over Bluetooth): never the laptop, a monitor, another
        tiers = [tiers[0], tiers[2]]
    order: list[int] = []
    for tier in tiers:
        order += [i for i in tier if i not in order and not is_muted(dict(outs)[i])]
    return order


def desk_label(name: str, want: str) -> str:
    """A speaker the way the user would say it (Windows' MME names are cut at 31 characters): "the speakerphone over Bluetooth",
    "the PC's own speakers (Senary Audio)", "LG ULTRAGEAR+"."""
    low, base = name.lower(), want.lower().replace("speakers (", "").strip(" (")
    if base and base in low and want.lower() not in low:
        return f"the {base} over Bluetooth"
    if low.startswith("speakers ("):
        return f"the PC's own speakers ({name[len('Speakers ('):].rstrip(' )')})"
    return name.split(" (")[0].strip()


def _tell_desk_route(name: str, want: str, strict: bool = False) -> None:
    if _desk_route["name"] == name:
        return
    first, _desk_route["name"] = not _desk_route["name"], name
    if name and want in name.lower():
        if not first:
            log.info("desk answers: back on %s", name)
            _note(f"My answers at the desk are back on the {want.replace('speakers (', '').strip(' (')}.")
        return
    if strict and not name:
        log.warning("desk answers: %r isn't connected; staying silent (desk mic-only)", want)
        _note("The desk mic isn't connected (or is muted), so I'm staying silent: my voice only plays on the desk mic.")
    elif name:
        log.warning("desk answers: %r isn't connected; playing on %s", want, name)
        _note(f"The desk mic isn't on the PC's USB, so I'm answering at the desk through {desk_label(name, want)}.")
    else:
        log.warning("desk answers: no speaker at the desk can play (%r missing, the rest muted or elsewhere)", want)
        _note("No speaker at the desk can play my answers: plug the desk mic's USB in, or unmute the laptop's speakers.")


def _note(text: str) -> None:
    try:
        if callable(DESK_NOTE):
            DESK_NOTE(text)
    except Exception:  # noqa: BLE001
        log.debug("the desk speaker notice failed", exc_info=True)


def play_on_device(wav: bytes, name: str, strict: bool = False) -> None:
    """Play WAV bytes on the output device whose name has ``name`` in it (the PC's conversation speaker, the speakerphone),
    through the stream that stays open there, and wait till it's done so the next sentence follows. No such device:
    the next speaker at the desk (desk_speakers), never one in another room."""
    try:
        import sounddevice as sd  # type: ignore[import-not-found]

        from ..voice.audio import wav_to_pcm

        want = name.lower()
        devices = list(sd.query_devices())
        try:
            bluetooth = list(BLUETOOTH_NAMES() or []) if callable(BLUETOOTH_NAMES) else []
        except Exception:  # noqa: BLE001
            bluetooth = []
        order = desk_speakers(devices, want, bluetooth, muted=_endpoint_muted, strict=strict)
        idx = order[0] if order else None
        _tell_desk_route(str(devices[idx].get("name", "")) if idx is not None else "", want, strict)
        if idx is None:
            return  # nowhere at the desk to play it (the notice says so); never a speaker in another room
        samples, rate = wav_to_pcm(wav)
        key = str(devices[idx].get("name", "")).lower()
        stream = _standing.get(key)
        if stream is None or not stream.alive:
            _drop_stream(key)
            stream = _standing[key] = StandingStream(idx, sd)
            log.info("conversation speaker: a stream stays open on #%d %r", idx, devices[idx].get("name"))
        stream.take_dropouts()  # what came before this sentence (silence between answers) isn't counted
        time.sleep(stream.play(samples, rate))
        dropped, waited = stream.take_dropouts()
        if dropped:  # the breakup the user hears ("choppy"), in numbers
            log.warning("conversation speaker: %d dropout(s) in that sentence (Python kept the speaker waiting up to "
                        "%.0f ms)", dropped, waited * 1000)
        _desk_route["failed"] = False
    except Exception as exc:  # noqa: BLE001 - never lose Basil's voice over a sound-device hiccup
        log.warning("playing on %r failed (%s)", name, exc)
        if not _desk_route.get("failed"):  # said once per run of failures, not once per sentence
            _desk_route["failed"] = True
            _note("The desk speaker didn't play my answer. It's in the chat on the screen.")
        for key in list(_standing):
            if name.lower() in key or key in name.lower():
                _drop_stream(key)


def stop_device_playback() -> None:
    for stream in list(_standing.values()):
        try:
            stream.clear()  # what's still queued goes; the stream itself stays open
        except Exception:  # noqa: BLE001
            log.debug("clearing the conversation speaker failed", exc_info=True)
    try:
        import sounddevice as sd  # type: ignore[import-not-found]

        sd.stop()
    except Exception:  # noqa: BLE001
        log.debug("stopping the conversation speaker failed", exc_info=True)


def play_locally(wav: bytes) -> None:
    """Play WAV bytes on the PC speakers (winsound on Windows, sounddevice elsewhere)."""
    try:
        import winsound  # type: ignore[import-not-found]

        winsound.PlaySound(wav, winsound.SND_MEMORY)
        return
    except ImportError:
        pass
    try:
        import sounddevice as sd  # type: ignore[import-not-found]

        from ..voice.audio import wav_to_pcm

        samples, rate = wav_to_pcm(wav)
        sd.play(samples, rate)
        sd.wait()
    except Exception as exc:  # noqa: BLE001
        log.warning("local playback failed: %s", exc)
