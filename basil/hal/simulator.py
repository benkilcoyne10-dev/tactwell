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
                   "garage_gym": "gym", "garage": "gym", "home_gym": "gym"}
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
        if brightness is not None:
            if not 0 <= int(brightness) <= 100:
                raise ValueError("brightness must be 0 to 100")
            light["brightness"] = int(brightness)
            if on is None:
                on = int(brightness) > 0
        if color is not None:
            if color.lower() not in COLORS:
                raise ValueError(f"color must be one of {', '.join(COLORS)}")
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
        # () -> the Bluetooth speaker on this PC that Windows plays through (the Edifier D12 on the user's desk), or None.
        # While there is one, Basil's announcements play from the PC itself, so he's heard with no HUD open, and the
        # HUD on this PC stays quiet for them ("local" on the event) so nothing plays twice.
        self.local_fn: Any = None
        self._play, self._stop_play = play_locally, stop_locally  # tests swap them
        # until when (time.monotonic) this PC is saying something out loud on a speaker the EMEET can't cancel (the
        # Edifier): the PC mic ignores anything that starts in that time, so Basil never answers his own voice
        # (basil/voice/local_mic.py)
        self.busy_until = 0.0
        # ...and until when he's talking on the EMEET itself, whose echo cancelling takes his voice out of its own mic:
        # only a sound that started after he began and ends inside this is dropped, so the user's question that began
        # before or over "Yes?" is kept (Nov 28)
        self.conv_until = 0.0
        self.conv_since = 0.0
        # what he's saying in that stretch, sentence by sentence: a "hey basil" heard while he says his own name may be
        # him, so the PC mic doesn't stop him for it (barge-in, Nov 29)
        self.conv_texts: list[str] = []
        # The user, Nov 28: "the emeet connected to the PC should go to that emeet for two way audio; Edifier for Spotify
        # and full house announcements". A name ("EMEET"): answers to the PC mic play on that device, one sentence
        # after another; "" plays them like everything else (Windows' default output).
        self.conversation_device = ""
        self._play_on = play_on_device  # tests swap it
        # The user, Dec 2: Basil's own voice (announcements and answers alike) plays on the EMEET and nowhere else, so the
        # Edifier stays free for music and games. While on and a conversation device is named, nothing goes to
        # Windows' default output or another desk speaker; no EMEET means silence and a notice, never a fallback.
        self.emeet_only = EMEET_ONLY
        self._conv: Any = None  # one player thread, so streamed sentences keep their order
        self.playing: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []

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
        """The HUD plays queued clips back to back; PC playback (winsound) can't queue, so not then."""
        return not self.local_playback

    async def speak(self, room: str | None, text: str, audio: bytes | None = None,
                    mime: str = "audio/wav", queue: bool = False, client: str | None = None,
                    volume: float = 1.0) -> dict[str, Any]:
        targets = self.rooms if room in (None, "", "all", "everywhere") else [normalize_key(room)]
        for target in targets:
            if target not in self.rooms:
                raise ValueError(f"no speaker in '{room}'")
        entry = {"rooms": targets, "text": text, "ts": time.time(), "has_audio": audio is not None}
        self.history.append(entry)
        for target in targets:
            self.playing[target] = entry
        volume = max(0.0, min(1.0, float(volume)))
        pinned = self.emeet_only and bool(self.conversation_device)
        pc_voice = client == PC_MIC_CLIENT or ASKED_AT_PC.get() or (
            pinned and (client is None or self.local_playback))
        if audio and self.conversation_device and pc_voice:
            # an answer to someone at this PC (its own mic, or the HUD here): on the conversation speaker (the EMEET,
            # whose echo cancelling then keeps Basil out of its own mic), never the announcement speaker
            clip = softer(audio, volume) if volume < 0.999 else audio
            # the clip, plus what waits in the speaker's buffer ahead of it (StandingStream.LATENCY_S)
            self._conv_talk(wav_seconds(clip) + 0.2 + StandingStream.LATENCY_S, text)
            await self.bus.publish("speaker.play", {"rooms": targets, "text": text, "mime": mime, "audio_b64": None,
                                                    "queue": queue, "client": client, "volume": volume, "local": True})
            self._conversation_player().submit(self._play_on, clip, self.conversation_device, *self._pin())
            return {"spoken": True, "rooms": targets, "local": True}
        # the PC plays it itself: always with BASIL_LOCAL_PLAYBACK, and announcements while a Bluetooth speaker is
        # on (a reply to one HUD still plays on that HUD)
        local = bool(audio) and (self.local_playback or (client is None and self._bt_speaker()))
        await self.bus.publish("speaker.play", {
            "rooms": targets,
            "text": text,
            "mime": mime,
            # the PC is playing it: no HUD gets the clip (exactly one device speaks, and a HUD still on an older build
            # can't play it twice), and the flag keeps newer ones quiet too
            "audio_b64": base64.b64encode(audio).decode() if audio and not local else None,
            "queue": queue,
            "client": client,  # the HUD that asked; None = an announcement
            "volume": volume,  # night voice plays softer
            "local": local,
        })
        if local and audio:
            clip = softer(audio, volume) if volume < 0.999 else audio
            # plus the Bluetooth speaker's own delay: the sound leaves the Edifier a beat after it leaves the PC
            self.busy_until = max(self.busy_until, time.monotonic()) + wav_seconds(clip) + 0.35
            asyncio.get_running_loop().run_in_executor(None, self._play, clip)
        return {"spoken": True, "rooms": targets, **({"local": True} if local else {})}

    def _pin(self) -> tuple[bool, ...]:
        """Extra play_on_device argument: strict (EMEET only, no fallback) while the pin is on."""
        return (True,) if self.emeet_only else ()

    def chime(self) -> bool:
        """A short two-note tone on the conversation speaker (the EMEET) the moment "hey basil" is heard, like the
        tablet's beep: The user knows he was heard and asks right away, instead of waiting for a "Yes?" (Nov 28). The
        EMEET's echo cancelling keeps it out of its own mic. False when there's no conversation speaker."""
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
        # Cut short, never stretched: when nothing was playing, these stay in the past. Nov 28 (11:25 PM): stopping
        # set them to "now" on every "Hey Basil", so the PC mic took the question the user was already asking for Basil's
        # own voice and dropped it; only "Hey Basil, what time is it" said in one breath got through.
        if self._conv is not None:  # what's queued for the conversation speaker goes too
            self._conv.shutdown(wait=False, cancel_futures=True)
            self._conv = None
            self.conv_until = min(self.conv_until, time.monotonic())
            asyncio.get_running_loop().run_in_executor(None, stop_device_playback)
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
# conversation speaker (the EMEET) too, like a turn the PC mic heard; the Edifier is for Spotify and the announcements
# nobody asked for (the user, Nov 29, after "Read it to me": "Sound coming from DUMMY to edifer right now not EMEET").
ASKED_AT_PC: ContextVar[bool] = ContextVar("basil_asked_at_pc", default=False)


class StandingStream:
    """An output stream that stays open on one device: Basil's sentences are queued into it and silence plays between
    them. Opening a fresh stream for every sentence lost the start of each one while the EMEET woke up (Nov 28: "some
    words like the first one are cut off"); a freshly opened stream also starts with a moment of silence."""

    RATE = 48000
    LEAD_S = 0.25
    # Half a second of sound waits at the device. Nov 29, 13:2x, the user: "still choppy" on the EMEET's USB. The stream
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
        screen and the stream never says so (Nov 29): it stays "active" while its callbacks have stopped."""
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


def close_standing_streams() -> None:
    """Close the speaker streams (PortAudio is about to re-read Windows' devices); the next sentence opens a new one."""
    for name in list(_standing):
        inner = getattr(_standing.pop(name, None), "_stream", None)
        for step in ("abort", "close"):
            try:
                getattr(inner, step)()
            except Exception:  # noqa: BLE001 - it may be dead already
                pass


# () -> the names of the Bluetooth audio devices connected to this PC ("EDIFIER D12", "EMEET OfficeCore Luna"), from
# Basil's Bluetooth scan (app.py); and (text) -> a notice for the user when his desk answers change speaker
BLUETOOTH_NAMES: Any = None
DESK_NOTE: Any = None
_desk_route: dict[str, Any] = {"name": None}  # None: nothing said yet  # the speaker desk answers last went to, so a change of speaker is said once


def _endpoint_muted(name: str) -> bool:
    """Windows has this speaker muted (the laptop's own, on DUMMY): it would play Basil to no one."""
    try:
        from .. import wasapi

        owned = wasapi.com_init()
        try:
            return bool(wasapi.endpoint_volume(name).get("muted"))
        finally:
            wasapi.com_done(owned)
    except Exception:  # noqa: BLE001 - can't tell: as if it isn't
        return False


EMEET_ONLY = os.environ.get("BASIL_EMEET_ONLY", "true").strip().lower() not in ("0", "false", "no", "off")


def desk_speakers(devices: list[dict[str, Any]], want: str, bluetooth: list[str], muted: Any = None,
                  strict: bool = False) -> list[int]:
    """Where an answer to someone at this PC can play, best first: the conversation speaker as set (the EMEET on
    USB), the PC's own wired speakers, the conversation speaker over Bluetooth (it's still at the desk), then other
    wired outputs (a monitor). Never another Bluetooth speaker: Nov 29, 12:52, the EMEET was on Bluetooth only, its
    USB name wasn't there, and Basil's desk answers went to the Windows default, the Edifier a floor down, "choppy
    like its breaking up on the speaker". Muted speakers are left out."""
    want = want.lower()
    base = want.replace("speakers (", "").strip(" (")  # "emeet"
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
    """A speaker the way the user would say it (Windows' MME names are cut at 31 characters): "the EMEET over Bluetooth",
    "the PC's own speakers (Senary Audio)", "LG ULTRAGEAR+"."""
    low, base = name.lower(), want.lower().replace("speakers (", "").strip(" (")
    if base and base in low and want.lower() not in low:
        return f"the {base.upper()} over Bluetooth"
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
            _note(f"My answers at the desk are back on the {want.replace('speakers (', '').strip(' (').upper()}.")
        return
    if strict and not name:
        log.warning("desk answers: %r isn't connected; staying silent (EMEET-only)", want)
        _note("The EMEET isn't connected (or is muted), so I'm staying silent: my voice only plays on the EMEET.")
    elif name:
        log.warning("desk answers: %r isn't connected; playing on %s", want, name)
        _note(f"The desk EMEET isn't on the PC's USB, so I'm answering at the desk through {desk_label(name, want)}.")
    else:
        log.warning("desk answers: no speaker at the desk can play (%r missing, the rest muted or elsewhere)", want)
        _note("No speaker at the desk can play my answers: plug the EMEET's USB in, or unmute the laptop's speakers.")


def _note(text: str) -> None:
    try:
        if callable(DESK_NOTE):
            DESK_NOTE(text)
    except Exception:  # noqa: BLE001
        log.debug("the desk speaker notice failed", exc_info=True)


def play_on_device(wav: bytes, name: str, strict: bool = False) -> None:
    """Play WAV bytes on the output device whose name has ``name`` in it (the PC's conversation speaker, the EMEET),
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
            stream = _standing[key] = StandingStream(idx, sd)
            log.info("conversation speaker: a stream stays open on #%d %r", idx, devices[idx].get("name"))
        stream.take_dropouts()  # what came before this sentence (silence between answers) isn't counted
        time.sleep(stream.play(samples, rate))
        dropped, waited = stream.take_dropouts()
        if dropped:  # the breakup the user hears ("choppy"), in numbers
            log.warning("conversation speaker: %d dropout(s) in that sentence (Python kept the speaker waiting up to "
                        "%.0f ms)", dropped, waited * 1000)
    except Exception as exc:  # noqa: BLE001 - never lose Basil's voice over a sound-device hiccup
        log.warning("playing on %r failed (%s)", name, exc)
        for key in list(_standing):
            if name.lower() in key or key in name.lower():
                _standing.pop(key, None)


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
