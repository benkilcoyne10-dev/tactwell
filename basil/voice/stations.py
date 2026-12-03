"""Basil stations: one wall tablet (with a speakerphone) per floor, each a HUD in `?station=<name>` mode.

When the user says "Basil, ..." every always-listening station may hear it. Each station sends its clip
to /api/voice with its name; the arbiter holds the clips that arrive within a short window and only the
loudest one (the station closest to the user) is handled. The others get `handled_by: other_station` and stay
quiet, so exactly one station answers. The winner becomes the *active* station: announcements nobody
asked for (alerts, briefings) play there while the user was heard in the last 20 minutes, and on every station
otherwise.
"""
from __future__ import annotations

import asyncio
import io
import math
import re
import struct
import time
import wave
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")
ACTIVE_S = 20 * 60
SEEN_S = 5 * 60
WAKE_WINDOW_S = 3.0  # two stations' wakes this close together heard the same "hey basil"
WAKE_RECENT_S = 10.0  # a station's words are ready within this long of the "hey basil" in them


def clean_name(name: str | None) -> str:
    """A station name from a URL ("Upstairs" -> "upstairs"); "" when it isn't a safe short name."""
    n = (name or "").strip().lower()
    return n if NAME_RE.match(n) else ""


def wav_level(audio: bytes) -> float:
    """RMS loudness (0..1) of a 16-bit PCM WAV clip; 0 for anything else. Cheap, no numpy needed."""
    try:
        with wave.open(io.BytesIO(audio)) as w:
            if w.getsampwidth() != 2 or w.getnframes() == 0:
                return 0.0
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError, struct.error):
        return 0.0
    n = len(frames) // 2
    if not n:
        return 0.0
    samples = struct.unpack(f"<{n}h", frames[: n * 2])
    return math.sqrt(sum(s * s for s in samples) / n) / 32768.0


@dataclass
class _Round:
    start: float
    entries: dict[str, tuple[float, int]] = field(default_factory=dict)  # station -> (level, order)


class StationArbiter:
    """Picks one station per utterance and remembers where the user was last heard."""

    def __init__(self, window_s: float = 0.6, time_fn: Callable[[], float] = time.monotonic,
                 wall_fn: Callable[[], float] = time.time,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self.window_s = window_s
        self._time = time_fn
        self._wall = wall_fn
        self._sleep = sleep
        self._round: _Round | None = None
        self._seen: dict[str, float] = {}
        self._heard: dict[str, float] = {}
        self._wakes: dict[str, tuple[float, float]] = {}  # station -> (when, how loud) of its last wake

    def seen(self, station: str) -> None:
        if station:
            self._seen[station] = self._wall()

    async def claim(self, station: str, level: float) -> bool:
        """True if this station's clip is the one to handle. Clips from other stations that arrive within
        `window_s` of the first compete on loudness (a tie goes to the first to arrive)."""
        self.seen(station)
        now = self._time()
        rnd = self._round
        if rnd is None or now - rnd.start > self.window_s:
            rnd = self._round = _Round(start=now)
        rnd.entries[station] = (level, len(rnd.entries))
        wait = rnd.start + self.window_s - now
        if wait > 0:
            await self._sleep(wait)
        winner = max(rnd.entries.items(), key=lambda kv: (kv[1][0], -kv[1][1]))[0]
        return winner == station

    # ------------------------------------------------------------------ wakes on stations that send late
    # The tablet's app and the PC's own mic don't send clips within a fraction of a second of each other (one waits
    # for the end of the question, the other uploads it), so `claim` can't pair them. Each says the moment it hears
    # "hey basil", and how loud; when its words are ready, the quieter one stands down before anything is
    # transcribed. Nov 28: the PC's EMEET heard the user at the tablet (and the tablet's own speaker) and answered him in
    # the office: "mics still cant tell the difference between who im talking to".
    def woke(self, station: str, level: float) -> None:
        """A station just heard "hey basil", this loud (0..1: the loudest 100 ms of the phrase at its mic)."""
        if not station:
            return
        now, level = self._time(), max(0.0, float(level))
        last = self._wakes.get(station)
        if last is not None and now - last[0] <= WAKE_WINDOW_S:  # the same phrase heard again a moment later
            now, level = last[0], max(level, last[1])
        self._wakes[station] = (now, level)
        self.seen(station)

    def louder(self, station: str) -> str:
        """Another station that heard this station's last wake louder, within WAKE_WINDOW_S of it, or "". Both ask
        and the quieter one stands down, so the station nearer the user answers (a tie goes to the first to wake)."""
        now = self._time()
        mine = self._wakes.get(station)
        if mine is None or now - mine[0] > WAKE_RECENT_S:
            # it never said how loud "hey basil" was (heard too faintly to count): a station that did, lately, has it
            return next((o for o, (at2, _) in self._wakes.items() if o != station and now - at2 <= WAKE_RECENT_S), "")
        at, level = mine
        for other, (at2, level2) in self._wakes.items():
            if other != station and abs(at2 - at) <= WAKE_WINDOW_S and (level2 > level or (level2 == level and at2 < at)):
                return other
        return ""

    def heard(self, station: str) -> None:
        """The user was heard (and answered) at this station."""
        if station:
            self._heard[station] = self._wall()
            self.seen(station)

    def active(self) -> str:
        """The station the user was last heard at, if within ACTIVE_S; "" means every station plays."""
        if not self._heard:
            return ""
        name, ts = max(self._heard.items(), key=lambda kv: kv[1])
        return name if self._wall() - ts <= ACTIVE_S else ""

    def status(self) -> dict[str, Any]:
        now = self._wall()
        names = sorted(set(self._seen) | set(self._heard))
        return {"active": self.active(), "stations": [
            {"name": n, "online": now - self._seen.get(n, 0) <= SEEN_S,
             "last_seen": self._seen.get(n), "last_heard": self._heard.get(n)} for n in names]}
