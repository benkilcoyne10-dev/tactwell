"""Basil stations: one wall tablet (with a speakerphone) per floor, each a HUD in `?station=<name>` mode.

When the user says "Basil, ..." every always-listening station may hear it. Each station sends its clip
to /api/voice with its name; the arbiter holds the clips that arrive within a short window and only the
loudest one (the station closest to the user) is handled. The others get `handled_by: other_station` and stay
quiet, so exactly one station answers. The winner becomes the *active* station: announcements nobody
asked for (alerts, briefings) play there while the user was heard in the last 20 minutes, and on every station
otherwise, or when that station has stopped checking in.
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
LIVE_S = 10 * 60  # two missed check-ins (the tablet app sends one every 4 minutes)
WAKE_WINDOW_S = 3.0  # two stations' wakes this close together heard the same "hey basil"
WAKE_RECENT_S = 30.0  # two paired wakes still count: the tablet records up to 12 s, then uploads it
LONE_WAKE_S = 10.0  # a station that never heard the wake stands down for another's this recent
# The quietest room a mic's background counts as (about -60 dBFS): a speakerphone sends pure digital silence in a quiet
# room, and a floor of 0 would make any wake there infinitely clear.
NOISE_MIN = 0.001


def wake_snr(level: float, floor: float | None) -> float:
    """How far "hey basil" stood above the room at one mic, in dB (Dec 7 research, round 3: compare voice over
    background, not raw loudness, so a hotter mic or one beside the TV doesn't win from across the house)."""
    return 20 * math.log10(max(level, NOISE_MIN) / max(floor or 0.0, NOISE_MIN))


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
        # station -> (when, how loud, the room's level before it or None) of its last wake
        self._wakes: dict[str, tuple[float, float, float | None]] = {}
        self._reported: dict[str, float] = {}  # station -> when it last reported that wake (the PC repeats it)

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
    # transcribed. Without this, a PC mic can hear someone talking to the tablet and answer from another room.
    def woke(self, station: str, level: float, floor: float | None = None) -> None:
        """A station just heard "hey basil", this loud (0..1: the loudest 100 ms of the phrase at its mic), over a room
        this loud (``floor``, 0..1, the mic's background just before; None when the station doesn't say)."""
        if not station:
            return
        now, level = self._time(), max(0.0, float(level))
        floor = None if floor is None else max(0.0, float(floor))
        last = self._wakes.get(station)
        again = last is not None and now - self._reported[station] <= WAKE_WINDOW_S
        self._reported[station] = now
        if again:  # the same phrase heard again a moment later: the wake keeps its first time
            now, level = last[0], max(level, last[1])
            floor = last[2] if floor is None else floor if last[2] is None else min(floor, last[2])
        self._wakes[station] = (now, level, floor)
        self.seen(station)

    @staticmethod
    def _clearer(a: tuple[float, float, float | None], b: tuple[float, float, float | None]) -> int:
        """1 if wake ``a`` was heard more clearly than ``b``, -1 if less, 0 for a tie. Voice over the room's own
        background when both stations said what that was; raw loudness otherwise (an older station app)."""
        if a[2] is not None and b[2] is not None:
            x, y = wake_snr(a[1], a[2]), wake_snr(b[1], b[2])
            if abs(x - y) >= 0.5:  # within half a dB is a tie: the first to wake keeps it
                return 1 if x > y else -1
            return 0
        return (a[1] > b[1]) - (a[1] < b[1])

    def louder(self, station: str) -> str:
        """Another station that heard this station's last wake more clearly (voice over its room's background, or
        louder when a station doesn't send its background), within WAKE_WINDOW_S of it, or "". Both ask and the less
        clear one stands down, so the station nearer the user answers (a tie goes to the first to wake)."""
        now = self._time()
        recent = {s for s, at in self._reported.items() if now - at <= WAKE_RECENT_S}
        mine = self._wakes.get(station)
        if mine is not None:
            paired = {o: w for o, w in self._wakes.items() if o != station and abs(w[0] - mine[0]) <= WAKE_WINDOW_S}
            if station not in recent and not recent.intersection(paired):
                mine = None
        if mine is None:
            # it never said how loud "hey basil" was (heard too faintly to count): a station that did, lately, has it
            return next((o for o in self._wakes if o != station and now - self._reported[o] <= LONE_WAKE_S), "")
        for other, theirs in paired.items():
            better = self._clearer(theirs, mine)
            if better > 0 or (better == 0 and theirs[0] < mine[0]):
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
        now = self._wall()
        # a station that went quiet can't be the only one that speaks: then every station does
        return name if now - ts <= ACTIVE_S and now - self._seen.get(name, 0) <= LIVE_S else ""

    def status(self) -> dict[str, Any]:
        now = self._wall()
        names = sorted(set(self._seen) | set(self._heard))
        return {"active": self.active(), "stations": [
            {"name": n, "online": now - self._seen.get(n, 0) <= SEEN_S,
             "last_seen": self._seen.get(n), "last_heard": self._heard.get(n)} for n in names]}
