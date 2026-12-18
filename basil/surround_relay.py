"""Surround: the relay that spreads what the main speaker plays to the other speakers on this PC, lined up in time (which
ones is ``basil/surround.py``'s plan: the laptop speakers and the LG; the speakerphone only if the user adds it).

It runs as its own process (``python -m basil.surround_relay``), started and stopped by ``basil/surround.py``, so a
fault in the sound devices or in COM can never take Basil down, and Basil's own PortAudio (his mic, his desk mic voice)
is never touched by it.

- It listens to the main speaker through Windows' loopback (``wasapi.Capture``): Spotify, Basil's announcements and any
  other sound going there, without changing any of them. The main speaker plays exactly as it did; nothing dips.
- It writes each sound to the other speakers (``wasapi.Render``) late by as much as the main speaker is late over
  Bluetooth, per speaker: what's queued in that speaker's buffer (read live), Windows' own processing on the way out
  (calibrated when the speaker opens, with an inaudible -80 dBFS marker read back through that speaker's loopback),
  its hardware (a small default per kind) and the user's trim.
- Once a minute it hears a few seconds of each speaker's loopback against what it wrote there, and moves that
  processing delay to what it is now (no marker: the music itself is the signal).
- It keeps them lined up for hours: each speaker's clock runs a little fast or slow against the main speaker's, so its
  read rate is bent by up to 0.2% (a cubic resampler; inaudible), and a jump past 60 ms snaps back.
- It follows the main speaker's own volume and mute (Bluetooth absolute volume: the loopback is at full scale, so turning
  the main speaker down turns every speaker down with it).
- Speakers come and go (the LG monitor's audio sleeps with the screen): the list is re-read every few seconds.

Protocol: the first stdin line is the config (JSON), later lines are commands; events go out as JSON lines on stdout;
stdin closing (Basil stopped or restarted) fades out and ends it.
"""
from __future__ import annotations

import json
import logging
import math
import queue
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

log = logging.getLogger("basil.surround_relay")

FILL_S = 0.06          # keep about this much queued in each speaker's buffer (the loop can stall that long safely)
SNAP_S = 0.06          # further off than this: jump back into line instead of bending the rate
MAX_TRIM = 0.002       # the most a speaker's read rate is bent to follow the main speaker's clock (3.5 cents)
TRIM_GAIN = 0.25       # per second: 1 ms off becomes a 250 ppm correction
SMOOTH = 0.005         # per pass (~4 ms): about a second of averaging for the error
MIN_LAG_S = 0.008      # a speaker that can't be early enough plays as soon as it can (and says it's behind)
FADE_OUT_S = 0.3
QUICK_S = 0.05         # back in after a jump
RESCAN_S = 5.0
VOLUME_EVERY_S = 1.0
STATUS_EVERY_S = 5.0
MARKER_S = 0.2
TICK_S = 0.004
CHECK_EVERY_S = 60.0   # how often each speaker's processing delay is heard again while it plays
CHECK_S = 3.0          # ...for this long (three parts that have to agree)
CHECK_MOVE_MS = 1.5    # ...and moved only when it is this far from what's in use
CHECK_PAD_S = 0.02     # room for a loopback that reads a little ahead of the queue (the LG: down to -5.5 ms)
STALL_S = 1.5          # a speaker that takes no sound for this long is dropped (and reopened by the next scan)
MEASURE_MIN_S = 8.0    # lining up listens at least this long
SPEAKER_S = 6.0        # ...and to each speaker on its own (three 2 s parts)
SPEAKER_DB = -6.0      # how much softer a speaker plays while it's being timed
SPEAKER_MAX_S = 0.22   # the longest delay a desk speaker could have of its own (the LG's is 112 ms)
LEVEL_DB = -35.0       # the level check's pink noise (RMS, dBFS), as quiet as a soft passage of music
AMBIENT_S = 1.5        # ...first the room on its own
LEVEL_ON_S = 2.0       # ...then each speaker alone for 2 s
LEVEL_TAIL_S = 0.8     # ...and its tail (the main speaker is 340 ms late)


# ---------------------------------------------------------------------------------------------------------- timeline
class Ring:
    """Stereo sound on the main speaker's timeline. Positions count frames from the first packet; a pause between packets
    (nothing playing) becomes silence, so every speaker's read position keeps moving with the clock and the next
    sound lands in line, not early."""

    def __init__(self, rate: int, seconds: float = 4.0) -> None:
        self.rate = int(rate)
        self.cap = int(rate * seconds)
        self.buf = np.zeros((self.cap, 2), np.float32)
        self.end = 0                       # the position just after the last frame written
        self.end_qpc: float | None = None  # when that position was (QPC, 100 ns)
        self.gaps = 0
        self.last_level = 0.0

    def _put(self, x: np.ndarray) -> None:
        n = len(x)
        if n >= self.cap:
            self.end += n - self.cap
            x, n = x[-self.cap:], self.cap
        start = self.end % self.cap
        first = min(n, self.cap - start)
        self.buf[start:start + first] = x[:first]
        if first < n:
            self.buf[:n - first] = x[first:]
        self.end += n

    def write(self, x: np.ndarray, qpc: float | None = None) -> None:
        """One packet whose first frame was at ``qpc``."""
        x = stereo(x)
        n = len(x)
        if n == 0:
            return
        if qpc is not None and self.end_qpc is not None:
            gap = int(round((qpc - self.end_qpc) * self.rate / 1e7))
            if gap > self.rate * 0.002:  # silence went by
                self.gaps += 1
                if gap >= self.cap:
                    self.buf[:] = 0.0
                    self.end += gap
                else:
                    self._put(np.zeros((gap, 2), np.float32))
        self._put(x)
        self.last_level = float(np.sqrt(np.mean(np.square(x))))
        base = qpc if qpc is not None else (self.end_qpc if self.end_qpc is not None else 0.0)
        self.end_qpc = base + n * 1e7 / self.rate

    def now_pos(self, qpc_now: float) -> float:
        """Where "now" is on the timeline: it keeps going through silence."""
        if self.end_qpc is None:
            return float(self.end)
        return self.end + (qpc_now - self.end_qpc) * self.rate / 1e7

    def _at(self, k: np.ndarray) -> np.ndarray:
        valid = (k >= self.end - self.cap) & (k < self.end) & (k >= 0)
        out = self.buf[np.mod(k, self.cap)]
        out[~valid] = 0.0
        return out

    def read(self, start: float, n: int, step: float) -> np.ndarray:
        """``n`` frames from ``start``, one every ``step`` timeline frames (4-point cubic Hermite). What hasn't been
        written yet, or has already left the ring, is silence."""
        if n <= 0:
            return np.zeros((0, 2), np.float32)
        pos = start + np.arange(n, dtype=np.float64) * step
        i = np.floor(pos).astype(np.int64)
        f = (pos - i).astype(np.float32)[:, None]
        xm1, x0, x1, x2 = self._at(i - 1), self._at(i), self._at(i + 1), self._at(i + 2)
        c1 = 0.5 * (x1 - xm1)
        c2 = xm1 - 2.5 * x0 + 2.0 * x1 - 0.5 * x2
        c3 = 0.5 * (x2 - xm1) + 1.5 * (x0 - x1)
        return (((c3 * f + c2) * f + c1) * f + x0).astype(np.float32)


def stereo(x: np.ndarray) -> np.ndarray:
    """Any frames × channels as float32 stereo."""
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 1:
        x = x[:, None]
    if x.shape[1] == 2:
        return x
    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x[:, :2].copy()


def _fade_curve(f: float) -> float:
    """A fade that sounds even (sine-squared)."""
    f = max(0.0, min(1.0, f))
    return math.sin(f * math.pi / 2) ** 2


class Stalled(RuntimeError):
    """A speaker that's still open but has stopped taking sound (Windows took it away without saying so)."""


def why_dropped(exc: BaseException) -> str:
    if getattr(exc, "device_gone", False):
        return "went away (asleep or unplugged)"  # the LG's audio goes when its screen sleeps
    if isinstance(exc, Stalled):
        return "stopped playing"
    return f"dropped: {exc}"[:120]


# ------------------------------------------------------------------------------------------------------ one speaker
@dataclass
class Output:
    """One speaker the relay writes to: where it reads on the main speaker's timeline, how fast, and how loud."""

    key: str
    name: str
    endpoint_id: str
    render: Any                 # wasapi.Render (or a fake in tests): queued(), write(), format.rate, close()
    src_rate: int
    gain_db: float = 0.0
    hw_ms: float = 5.0          # the speaker's own delay after Windows (USB, the monitor's buffer)
    engine_ms: float = 20.0     # Windows' processing between the queue and the speaker (calibrated at open)
    delay_ms: float = 0.0       # The user's trim: + plays it later
    fade_in_s: float = 1.5
    fill_s: float = FILL_S      # how far ahead its buffer is kept: more over Bluetooth, which takes sound in gulps
    pos: float | None = None
    adj: float = 0.0
    err_s: float = 0.0
    behind_ms: float = 0.0      # how late it is when it can't be early enough to line up
    fade: float = 0.0
    fade_to: float = 1.0
    snaps: int = 0
    calibrated: bool = False
    stopping: bool = False
    loop: Any = None            # its own loopback, kept open to hear the processing delay again while it plays
    heard_ms: float | None = None   # that delay as last heard
    _check: dict[str, Any] | None = None    # while listening: what was written, when it should play, what was heard
    _next_check: float | None = None
    resync: bool = False        # The user changed the timing: jump to it now (a 50 ms dip) instead of easing over seconds
    muted: bool = False         # muted in Windows: it plays, but nobody hears it
    own_volume: bool = False    # Windows applies its volume itself: not turned down a second time here
    _quick: bool = False        # coming back in after a jump: fast, not the start-up fade
    _gain: float = 1.0
    _prev_gain: float = 0.0
    _after_write: int | None = None     # what was queued right after the last write
    _progress_qpc: float | None = None  # when the speaker last played something

    def __post_init__(self) -> None:
        self.set_gain(self.gain_db)

    def set_gain(self, db: float) -> None:
        self.gain_db = float(db)
        self._gain = 10 ** (self.gain_db / 20)

    @property
    def dst_rate(self) -> int:
        fmt = getattr(self.render, "format", None)
        return int(getattr(fmt, "rate", 0) or self.src_rate)

    @property
    def step(self) -> float:
        return self.src_rate / self.dst_rate

    def want_lag_s(self, source_lag_s: float, queued_s: float) -> float:
        """How far behind "now" (on the main speaker's timeline) the next frame written here should be, so this speaker
        sounds when the main speaker does."""
        return source_lag_s + self.delay_ms / 1000 - self.hw_ms / 1000 - self.engine_ms / 1000 - queued_s

    def _fill(self, queued: int) -> int:
        return int(self.fill_s * self.dst_rate) - queued

    def tick(self, ring: Ring, qpc_now: float, source_lag_s: float, master: float) -> int:
        """Top this speaker's buffer up to FILL_S; returns the frames written."""
        queued = int(self.render.queued())
        if self._after_write is None or queued < self._after_write:
            self._progress_qpc = qpc_now  # it played something since the last write
        elif self._progress_qpc is not None and qpc_now - self._progress_qpc > STALL_S * 1e7:
            raise Stalled(f"{self.name} stopped playing")  # open but no longer taking sound: drop it, reopen later
        written = self._top_up(ring, qpc_now, source_lag_s, master, queued)
        self._after_write = queued + written
        return written

    def _top_up(self, ring: Ring, qpc_now: float, source_lag_s: float, master: float, queued: int) -> int:
        n = self._fill(queued)
        if ring.end_qpc is None:  # nothing has played on the main speaker yet: keep the speaker fed with silence
            return int(self.render.write(np.zeros((n, 2), np.float32))) if n > 0 else 0
        queued_s = queued / self.dst_rate
        want = self.want_lag_s(source_lag_s, queued_s)
        self.behind_ms = max(0.0, (MIN_LAG_S - want) * 1000)
        want = max(MIN_LAG_S, want)
        now = ring.now_pos(qpc_now)
        if self.pos is None:
            self.pos = now - want * self.src_rate
        err = (now - self.pos) / self.src_rate - want
        if abs(err) > SNAP_S or self.resync:
            self.pos = now - want * self.src_rate
            self.snaps += 0 if self.resync else 1
            self.resync = False
            self.err_s, err = 0.0, 0.0
            if self.fade > 0.05 and not self.stopping:  # mid-song: dip and come straight back instead of a click
                self.fade, self._prev_gain, self._quick = 0.0, 0.0, True
        self.err_s += SMOOTH * (err - self.err_s)
        self.adj = max(-MAX_TRIM, min(MAX_TRIM, self.err_s * TRIM_GAIN))
        if n <= 0:
            return 0
        step = self.step * (1.0 + self.adj)
        block = ring.read(self.pos, n, step)
        span = n / self.dst_rate
        speed = 1.0 / max(1e-3, FADE_OUT_S if self.stopping else QUICK_S if self._quick else self.fade_in_s)
        f_end = (min(self.fade_to, self.fade + speed * span) if self.fade_to >= self.fade
                 else max(self.fade_to, self.fade - speed * span))
        if f_end >= 1.0:
            self._quick = False
        g0, g1 = self._prev_gain, self._gain * master * _fade_curve(f_end)
        ramp = np.linspace(g0, g1, n, endpoint=False, dtype=np.float32)[:, None]  # no zipper noise
        written = int(self.render.write(block * ramp))
        if written:
            c = self._check
            if c is not None:  # each write says when the window's first frame plays; the middle one is taken
                c["at"].append(qpc_now + (queued_s - c["n"] / self.dst_rate) * 1e7)
                c["wrote"].append((block * ramp)[:written])
                c["n"] += written
            part = written / n
            self.pos += written * step
            self.fade += (f_end - self.fade) * part
            self._prev_gain = g0 + (g1 - g0) * part
        return written

    def listen(self, qpc_now: float, may_start: bool = True) -> bool:
        """Drain this speaker's loopback; every CHECK_EVERY_S compare CHECK_S of it with what was written and move
        ``engine_ms`` if Windows' delay has changed. True when it moved."""
        if self.loop is None:
            return False
        try:
            packets = self.loop.read()
            rate = int(self.loop.format.rate)
        except Exception:  # noqa: BLE001 - no loopback any more: the last delay stands, the speaker plays on
            log.debug("lost the loopback of %s", self.name, exc_info=True)
            _close(self.loop)
            self.loop = self._check = None
            return False
        if self._next_check is None:
            self._next_check = qpc_now + CHECK_EVERY_S * 1e7
        c = self._check
        if c is None:
            if may_start and qpc_now >= self._next_check and self.fade >= 0.99 and rate == self.dst_rate:
                self._check = {"wrote": [], "at": [], "heard": [], "n": 0, "until": qpc_now + CHECK_S * 1e7}
            return False
        c["heard"].extend(packets)
        if qpc_now < c["until"]:
            return False
        self._check, self._next_check = None, qpc_now + CHECK_EVERY_S * 1e7
        if not c["wrote"]:
            return False
        lag, _ = arrival([(np.concatenate(c["wrote"]), float(np.median(c["at"])))],
                         [(x, q + CHECK_PAD_S * 1e7) for x, q in c["heard"]], rate, 0.0, 0.3, 3)
        if lag is None:  # quiet, or too unclear to say
            return False
        ms = lag - CHECK_PAD_S * 1000
        if not -10 < ms < 250:
            return False
        self.heard_ms = ms
        if abs(max(0.0, ms) - self.engine_ms) < CHECK_MOVE_MS:
            return False
        log.info("surround: %s processing moved from %.1f to %.1f ms", self.name, self.engine_ms, ms)
        self.engine_ms, self.calibrated = max(0.0, ms), True  # tick() eases into line at up to 0.2%
        return True

    @property
    def silent(self) -> bool:
        return self.fade_to == 0.0 and self.fade <= 0.0005

    def status(self) -> dict[str, Any]:
        return {"key": self.key, "name": self.name, "gain_db": round(self.gain_db, 1), "delay_ms": self.delay_ms,
                "engine_ms": round(self.engine_ms, 1), "hw_ms": self.hw_ms,
                "heard_ms": None if self.heard_ms is None else round(self.heard_ms, 1), "calibrated": self.calibrated,
                "off_ms": round(self.err_s * 1000, 1), "behind_ms": round(self.behind_ms, 1),
                "trim_ppm": round(self.adj * 1e6), "snaps": self.snaps, "fade": round(self.fade, 2), "muted": self.muted}


# ------------------------------------------------------------------------------------------------- measuring delays
def pink_noise(n: int, rate: int, db: float = LEVEL_DB, seed: int = 3) -> np.ndarray:
    """Pink noise at ``db`` dBFS RMS with 20 ms fades: the level check's soft sound."""
    f = np.fft.rfftfreq(n, 1 / rate)
    spec = np.fft.rfft(np.random.default_rng(seed).standard_normal(n)) / np.sqrt(np.maximum(f, 40.0))
    x = np.fft.irfft(spec, n)
    x *= 10 ** (db / 20) / max(1e-12, float(np.sqrt(np.mean(np.square(x)))))
    fade = min(n // 2, int(0.02 * rate))
    x[:fade] *= np.linspace(0, 1, fade)
    x[n - fade:] *= np.linspace(1, 0, fade)
    return x.astype(np.float32)


def band_power(packets: list[tuple[np.ndarray, int]], rate: int, t0: float, seconds: float) -> float:
    """Mean power between 200 and 4000 Hz of what the mic heard from ``t0`` (QPC) for ``seconds``."""
    x = timeline(packets, rate, t0, seconds).astype(np.float64)
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / rate)
    return float(2 * np.sum(np.abs(spec[(f >= 200) & (f <= 4000)]) ** 2) / len(x) ** 2)


def mls(n: int, seed: int = 7) -> np.ndarray:
    """A fixed pseudo-random ±1 sequence: the shape of the inaudible marker."""
    rng = np.random.default_rng(seed)
    return np.where(rng.random(n) < 0.5, -1.0, 1.0).astype(np.float32)


def find_lag(ref: np.ndarray, rec: np.ndarray, max_lag: int, phat: bool = True, beta: float = 1.0,
             band: tuple[float, float] | None = None, rate: int = 48000, min_lag: int = 0) -> tuple[int, float]:
    """Where ``ref`` shows up in ``rec`` (samples, min_lag..max_lag) and how sure: the peak over the typical value
    (about 1 for noise, over 6 is clear). GCC-PHAT: whitened, so music's own beat can't fake a match. ``beta`` < 1
    whitens only partly and ``band`` keeps to where a room mic really hears music: through a speakerphone's noise gate
    the full-band version locks onto its 10 ms packet edges instead (seen on this PC's desk mic)."""
    ref = np.asarray(ref, dtype=np.float64).reshape(-1)
    rec = np.asarray(rec, dtype=np.float64).reshape(-1)
    n = 1 << int(math.ceil(math.log2(max(2, len(ref) + len(rec)))))
    a, b = np.fft.rfft(ref, n), np.fft.rfft(rec, n)
    cross = b * np.conj(a)
    if phat:
        cross /= (np.abs(cross) + 1e-12) ** beta
    if band is not None:
        f = np.fft.rfftfreq(n, 1 / rate)
        cross[(f < band[0]) | (f > band[1])] = 0
    r = np.fft.irfft(cross, n)
    window = np.abs(r[:max(1, max_lag + 1)])
    window[:max(0, min(min_lag, len(window) - 1))] = 0  # sooner than sound could travel: not an arrival
    if not len(window) or not np.any(window):
        return 0, 0.0
    k = int(np.argmax(window))
    typical = float(np.median(window[min_lag:] if min_lag < len(window) else window)) or 1e-12
    return k, float(window[k] / typical)


def timeline(packets: list[tuple[np.ndarray, int]], rate: int, t0: float, seconds: float) -> np.ndarray:
    """Mono samples placed by their QPC stamps on a common clock that starts at ``t0`` (silence where none came)."""
    out = np.zeros(max(1, int(rate * seconds)), np.float32)
    for x, qpc in packets:
        mono = stereo(x).mean(axis=1)
        i = int(round((qpc - t0) * rate / 1e7))
        lo, hi = max(0, i), min(len(out), i + len(mono))
        if hi > lo:
            out[lo:hi] = mono[lo - i:hi - i]
    return out


def engine_latency(packets: list[tuple[np.ndarray, int]], marker: np.ndarray, rate: int, written_qpc: float,
                   queued_frames: int, dst_rate: int) -> tuple[float | None, float]:
    """Windows' processing delay on one speaker, from its loopback: the marker was queued behind ``queued_frames``
    at ``written_qpc``; where it shows up in the loopback says how long the rest took. (ms or None, confidence)"""
    rec = timeline(packets, rate, written_qpc, 0.7)
    k, conf = find_lag(marker, rec, int(0.5 * rate))
    if conf < 6:
        return None, conf
    return k / rate * 1000 - queued_frames / dst_rate * 1000, conf


def source_lag(source: list[tuple[np.ndarray, int]], mic: list[tuple[np.ndarray, int]], rate: int,
               max_lag_s: float = 0.6, min_lag_s: float = 0.03, parts: int = 4) -> tuple[float | None, float]:
    """How late the main speaker's sound reaches the mic after it left Windows (ms), from music already playing: the
    loopback and the mic on one clock, then where one shows up in the other. No tone needed. The recording is cut
    into ``parts`` that have to agree (3 of 4 within 3 ms): on this PC a single full-band pass gave 593, 353 and 493 ms
    on three tries, while the parts method gave 494.9 ms four times over. (None, conf) if unsure; conf 0: silence."""
    return arrival(source, mic, rate, min_lag_s, max_lag_s, parts)


def arrival(ref_packets: list[tuple[np.ndarray, int]], mic: list[tuple[np.ndarray, int]], rate: int,
            min_lag_s: float, max_lag_s: float, parts: int) -> tuple[float | None, float]:
    """How late what ``ref_packets`` carried (a speaker's own stream) reaches the mic, in ms, with the recording cut
    into ``parts`` that have to agree within 3 ms (3 of 4, 2 of 3). (None, 1.0) if they don't; (None, 0.0) if the
    stream was silent."""
    if not ref_packets or not mic:
        return None, 0.0
    t0 = float(min(q for _, q in ref_packets))
    t1 = float(max(q + len(x) * 1e7 / rate for x, q in ref_packets))
    secs = max(0.5, (t1 - t0) / 1e7)
    ref = timeline(ref_packets, rate, t0, secs)
    rec = timeline(mic, rate, t0, secs + max_lag_s)
    if float(np.sqrt(np.mean(np.square(ref)))) < 1e-4:
        return None, 0.0  # nothing was playing
    seg, hold = len(ref) // parts, int(max_lag_s * rate)
    found: list[tuple[float, float]] = []
    for i in range(parts):
        r = ref[i * seg:(i + 1) * seg]
        if float(np.sqrt(np.mean(np.square(r)))) < 1e-4:
            continue  # a quiet stretch says nothing
        k, conf = find_lag(r, rec[i * seg:(i + 1) * seg + hold], hold, beta=0.7, band=(200.0, 4000.0), rate=rate,
                           min_lag=int(min_lag_s * rate))
        if conf >= 6:
            found.append((k / rate * 1000, conf))
    if not found:
        return None, 1.0
    best: list[tuple[float, float]] = []
    for lag, _ in found:  # the biggest group that agrees within 3 ms
        group = [f for f in found if abs(f[0] - lag) <= 3.0]
        if len(group) > len(best):
            best = group
    if len(best) < max(2, -(-2 * parts // 3)):  # 3 of 4, 2 of 3
        return None, 1.0
    lags = sorted(f[0] for f in best)
    return float(np.median(lags)), float(np.median([f[1] for f in best]))


# ------------------------------------------------------------------------------------------------- finding speakers
def _close(*parts: Any) -> None:
    for part in parts:
        if part is not None:
            try:
                part.close()
            except Exception:  # noqa: BLE001 - it may be gone already
                pass


class Opener:
    """Lists Windows' speakers and opens the ones surround should play on, away from the relay's loop: a returning
    speaker (the LG's audio waking with its screen) can take a while to start, and the speakers already playing must
    never wait for it. ``request()`` takes a snapshot of the config and what's open; ``results`` gets back the plan,
    the newly opened speakers (each with its own loopback for calibration) and the ones that wouldn't open."""

    def __init__(self, io: Any, threaded: bool) -> None:
        self.io, self.threaded = io, threaded
        self.requests: queue.Queue[Any] = queue.Queue()
        self.results: queue.Queue[dict[str, Any]] = queue.Queue()
        self._thread: threading.Thread | None = None

    def request(self, snapshot: dict[str, Any]) -> None:
        if not self.threaded:
            self.results.put(self.work(snapshot))
            return
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="surround-opener", daemon=True)
            self._thread.start()
        self.requests.put(snapshot)

    def _run(self) -> None:
        owned = False
        try:
            owned = bool(self.io.com_init())
        except Exception:  # noqa: BLE001
            pass
        try:
            while True:
                snapshot = self.requests.get()
                if snapshot is None:
                    return
                self.results.put(self.work(snapshot))
        finally:
            try:
                self.io.com_done(owned)
            except Exception:  # noqa: BLE001
                pass

    def work(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        from .surround import plan_outputs

        try:
            names = [{"id": e.id, "name": e.name, "bus": getattr(e, "bus", ""), "device": getattr(e, "device", "")}
                     for e in self.io.endpoints(0)]
        except Exception as exc:  # noqa: BLE001 - a device arriving or leaving can make one look fail
            return {"error": f"couldn't list the speakers: {exc}"[:200]}
        config = snapshot["config"]
        planned = plan_outputs(names, config)
        opened: dict[str, Any] = {}
        failed: dict[str, str] = {}
        volumes: dict[str, dict[str, Any]] = {}
        for p in planned:
            if not p["enabled"] or p.get("kind") == "network":  # the tablet: no Windows speaker to open (its feed)
                continue
            try:  # muted in Windows (this PC's laptop speakers were): it plays, but nobody hears it
                vol = self.io.Volume(p["name"], endpoint_id=p["id"])
                try:
                    volumes[p["key"]] = vol.read()
                finally:
                    vol.close()
            except Exception:  # noqa: BLE001 - no volume control to read: take it as audible
                log.debug("no volume for %s", p["name"], exc_info=True)
            if p["key"] in snapshot["open"]:
                continue
            try:
                render = self.io.Render(p["id"], buffer_s=0.2).open()
            except Exception as exc:  # noqa: BLE001 - waking up, or busy: the next look tries again
                failed[p["key"]] = f"couldn't open: {exc}"[:120]
                continue
            loop = None
            if config.get("calibrate", True) and p.get("calibrate", True):
                try:
                    loop = self.io.Capture(p["name"], loopback=True, endpoint_id=p["id"]).open()
                except Exception:  # noqa: BLE001 - no loopback on this one: its last calibration stands
                    log.debug("no loopback for %s", p["name"], exc_info=True)
            opened[p["key"]] = (p, render, loop)
        return {"planned": planned, "opened": opened, "failed": failed, "volumes": volumes}

    def stop(self) -> None:
        if self._thread is not None:
            self.requests.put(None)


# -------------------------------------------------------------------------------------------------------- the relay
@dataclass
class Relay:
    """The loop: one thread polls the main speaker's loopback and tops every speaker up, every few milliseconds."""

    config: dict[str, Any]
    emit: Callable[[dict[str, Any]], None]
    io: Any = None                # the wasapi module (or a fake): Capture, Render, Volume, endpoints, qpc_100ns
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    ring: Ring | None = None
    capture: Any = None
    volume: Any = None
    outputs: dict[str, Output] = field(default_factory=dict)
    gone: dict[str, str] = field(default_factory=dict)
    master: float = 1.0
    source_name: str = ""
    error: str = ""
    scan_error: str = ""        # the last look at Windows' speaker list failed (cleared by the next one that works)
    stopping: bool = False
    commands: Any = None
    threaded_open: bool = False  # the relay process: open speakers on a helper thread; tests: in line, deterministic
    feed: Any = None             # surround_tablet.TabletFeed: the same sound, stamped, for the tablet downstairs

    def __post_init__(self) -> None:
        if self.io is None:
            from . import wasapi

            self.io = wasapi
        self.commands = self.commands or queue.Queue()
        self.source_lag_s = float(self.config.get("source_lag_ms", 200)) / 1000
        self._next_scan = self._next_vol = self._next_status = self._next_source = 0.0
        self._started_sent = False
        self._feed_announced = False
        self._scanning = False
        self._measure: dict[str, Any] | None = None
        self._lineup: dict[str, Any] | None = None
        self._levels: dict[str, Any] | None = None
        self.opener = Opener(self.io, threaded=self.threaded_open)

    @property
    def source_part(self) -> str:
        return str(self.config.get("source") or "desk speaker")

    # ------------------------------------------------------------------ devices
    def _open_source(self) -> None:
        try:
            self.capture = self.io.Capture(self.source_part, loopback=True, buffer_s=0.5).open()
            self.source_name = self.capture.endpoint.name
            if self.ring is None or self.ring.rate != self.capture.format.rate:
                self.ring = Ring(self.capture.format.rate)
                for key in list(self.outputs):  # they read at the old rate: reopen them on the next scan
                    self._drop(key, "the desk speaker's format changed")
                self._next_scan = 0.0
                if self.feed is not None:  # the tablet starts again at the new rate (a fresh HELLO)
                    self.feed.reset(self.ring.rate)
            if self.feed is not None and not self._feed_announced:
                self._feed_announced = True  # Basil passes the feed on to the tablet from here
                self.emit({"event": "tablet_feed", "port": self.feed.port, "rate": self.ring.rate})
            self.error = ""
        except Exception as exc:  # noqa: BLE001 - the main speaker isn't there right now: say so, try again later
            self.capture = None
            self.error = f"can't hear the {self.source_part.title()}: {exc}"[:200]
        try:
            level = str(self.config.get("volume_from") or self.source_part)  # upstairs wait: the main speaker's, not the source's
            _close(self.volume)  # the one from before the source dropped
            self.volume = self.io.Volume(level) if self.capture is not None else None
        except Exception:  # noqa: BLE001 - no volume to follow: full scale
            self.volume = None

    def _feed_silence(self, out: Output, seconds: float, loop: Any = None) -> list[tuple[np.ndarray, int]]:
        """Keep a speaker that isn't playing yet fed with silence for a while (the others keep playing)."""
        packets: list[tuple[np.ndarray, int]] = []
        t_end = self.clock() + seconds
        while self.clock() < t_end:
            gap = out._fill(int(out.render.queued()))
            if gap > 0:
                out.render.write(np.zeros((gap, 2), np.float32))
            if loop is not None:
                packets.extend(loop.read())
            self._service()
            self.sleep(TICK_S)
        return packets

    def _calibrate(self, out: Output, loop: Any) -> None:
        """Windows' processing delay on this speaker, read back through its own loopback (``loop``, already open)
        with a marker at -80 dBFS (far under anything audible) before any music goes to it. The other speakers keep
        playing meanwhile. A second try comes a second later: a display's audio link (the LG over DisplayPort)
        swallows the first moments of a new stream, marker and all (its first calibration found nothing)."""
        rate = int(out.dst_rate)
        level = 10 ** (float(self.config.get("marker_db", -80)) / 20)
        marker = mls(int(MARKER_S * rate))
        x = np.repeat((marker * level)[:, None], 2, axis=1)
        try:
            for attempt in range(2):
                self._feed_silence(out, 0.03 if attempt == 0 else 1.0, loop)
                queued = int(out.render.queued())
                written_qpc = float(self.io.qpc_100ns())
                pos = 0
                packets: list[tuple[np.ndarray, int]] = []
                t_end = self.clock() + 0.75
                while self.clock() < t_end:
                    if pos < len(x):
                        pos += int(out.render.write(x[pos:]))
                    else:
                        gap = out._fill(int(out.render.queued()))
                        if gap > 0:
                            out.render.write(np.zeros((gap, 2), np.float32))
                    packets.extend(loop.read())
                    self._service()
                    self.sleep(TICK_S)
                ms, conf = engine_latency(packets, marker, int(loop.format.rate), written_qpc, queued, rate)
                log.info("surround: %s processing %s ms (confidence %.1f, try %d)", out.name,
                         "?" if ms is None else f"{ms:.1f}", conf, attempt + 1)
                if ms is not None and -10 < ms < 250:  # ~0 reads a few ms either side (the LG: -0.8, -2.3, -5.5)
                    out.engine_ms, out.calibrated = max(0.0, ms), True
                    return
        except Exception:  # noqa: BLE001
            log.debug("calibrating %s failed", out.name, exc_info=True)

    def _apply_scan(self, result: dict[str, Any]) -> None:
        """What the opener found: speakers no longer listed (the LG's screen asleep) or turned off are let go quietly,
        new or returning ones are calibrated and fade in. The main speaker is never touched either way."""
        if result.get("error"):
            self.scan_error = result["error"]  # this look failed; the last list stands until the next one works
            return
        self.scan_error = ""
        planned = {p["key"]: p for p in result["planned"]}
        for key in list(self.outputs):
            if key not in planned or not planned[key]["enabled"]:
                self._drop(key, "turned off" if key in planned else "not connected")
        for key, (p, render, loop) in result["opened"].items():
            if key in self.outputs or not planned.get(key, {}).get("enabled") or self.stopping or self.ring is None:
                _close(render, loop)  # stale by now: turned off, or already playing
                continue
            try:
                out = Output(key, p["name"], p["id"], render, self.ring.rate, gain_db=p["gain_db"], hw_ms=p["hw_ms"],
                             engine_ms=p["engine_ms"], delay_ms=p["delay_ms"], own_volume=bool(p.get("own_volume")),
                             fade_in_s=float(self.config.get("fade_in_s", 1.5)), fill_s=float(p.get("fill_s", FILL_S)))
                if self._measure is not None or self._lineup is not None or self.config.get("quiet"):
                    out.fade_to = 0.0  # being measured, or only here to be lined up: it stays quiet
                if loop is not None:
                    self._calibrate(out, loop)
                    out.loop = loop  # kept: listen() hears it again every minute
            except Exception as exc:  # noqa: BLE001 - this one didn't start; the others still join
                log.debug("starting %s failed", p["name"], exc_info=True)
                _close(render, loop)
                self.gone[key] = f"couldn't start: {exc}"[:120]
                continue
            self.outputs[key] = out
            self.gone.pop(key, None)
            self.emit({"event": "output", "key": key, "name": p["name"], "state": "open",
                       "engine_ms": round(out.engine_ms, 1), "calibrated": out.calibrated})
        for key, v in (result.get("volumes") or {}).items():
            out = self.outputs.get(key)
            if out is not None:
                out.muted = bool(v.get("muted"))
        for key, why in (result.get("failed") or {}).items():
            self.gone[key] = why
        for key, p in planned.items():
            if key not in self.outputs and p["enabled"] and p.get("kind") != "network":
                self.gone.setdefault(key, "not connected")
        self.gone = {k: v for k, v in self.gone.items() if k in planned or v != "not connected"}

    def _drop(self, key: str, why: str) -> None:
        out = self.outputs.pop(key, None)
        if out is not None:
            _close(out.render, out.loop)
            self.gone[key] = why
            self.emit({"event": "output", "key": key, "name": out.name, "state": "gone", "why": why})

    def _follow_volume(self) -> None:
        other = str(self.config.get("volume_from") or "")  # upstairs wait: a muted source, the main speaker sets the level
        if not self.config.get("follow_volume", True) or (self.volume is None and not other):
            self.master = 1.0
            return
        try:
            if self.volume is None:
                self.volume = self.io.Volume(other)
            v = self.volume.read()
        except Exception:  # noqa: BLE001 - the main speaker went away; the capture notices too
            _close(self.volume)
            self.volume = None
            if other:
                self.master = 0.0  # no desk speaker to follow: never the other speakers at full scale
            return
        if v.get("muted"):
            self.master = 0.0
        elif v.get("hardware", True):  # absolute volume: the loopback is at full scale, so follow the slider
            self.master = 10 ** (float(v.get("db", 0.0)) / 20)
        else:
            self.master = 1.0  # Windows already turned the sound itself down

    # ------------------------------------------------------------------ commands
    def handle(self, cmd: dict[str, Any]) -> None:
        what = cmd.get("cmd")
        if what == "stop":
            self.stopping = True
            if self._lineup is not None:
                self._end_lineup(False, "stopped")
            if self._levels is not None:
                self._end_levels(False, "stopped")
            for out in self.outputs.values():
                out.stopping, out.fade_to = True, 0.0
            if self.feed is not None:
                self.feed.stop()  # the tablet fades out with them
        elif what == "tune":
            key = str(cmd.get("key") or "")
            tune = self.config.setdefault("tune", {}).setdefault(key, {})
            for k in ("gain_db", "delay_ms", "enabled", "hifi"):
                if k in cmd:
                    tune[k] = cmd[k]
                    if cmd[k] is None:  # undone: back to that speaker's own default
                        del tune[k]
            out = self.outputs.get(key)
            if out is not None:
                if "gain_db" in cmd:
                    out.set_gain(float(cmd["gain_db"]))
                if "delay_ms" in cmd:
                    out.delay_ms, out.resync = float(cmd["delay_ms"] or 0.0), True
            self._next_scan = 0.0  # turning one on or off takes effect now
        elif what in ("lag", "wait"):  # the main speaker's measured delay, or how long upstairs waits on top of it
            wait = float(self.config.get("wait_ms") or 0.0)
            base = self.source_lag_s * 1000 - wait
            if what == "lag":
                base = max(0.0, float(cmd.get("ms", 200)))
            elif wait:
                wait = self.config["wait_ms"] = max(0.0, float(cmd.get("ms", wait)))
            self.source_lag_s = (base + wait) / 1000
            self.config["source_lag_ms"] = self.source_lag_s * 1000
            if wait and "desk speaker" in self.outputs:  # upstairs wait: the open desk speaker's own delay moves with the lag
                self.outputs["desk speaker"].hw_ms = base
            for out in self.outputs.values():
                out.resync = True
        elif what == "measure":  # 8 s at least: four 2 s parts that have to agree
            self._start_measure(str(cmd.get("mic") or "desk mic"), max(MEASURE_MIN_S, float(cmd.get("seconds", 5))))
        elif what == "lineup":  # the main speaker, then every speaker that can be heard, by ear
            self._start_lineup(str(cmd.get("mic") or "desk mic"), max(MEASURE_MIN_S, float(cmd.get("seconds", 8))),
                               max(3.0, float(cmd.get("speaker_seconds", SPEAKER_S))))
        elif what == "levels":  # a soft check through each speaker: how loud each is at the desk
            self._start_levels()
        elif what == "status":
            self._next_status = 0.0

    def _sync_feed(self) -> None:
        """The tablet's settings as they stand: the main speaker's delay (re-measured, or the user's), whether the main speaker is
        muted, and the user's trim for the tablet (surround's plan). Only what changed goes out to it. The main speaker's volume
        isn't followed downstairs: it's set for the user's desk, and another room needs its own level (following it
        at 30% made the tablet barely audible)."""
        if self.feed is None:
            return
        from .surround import tablet_plan

        t = tablet_plan(self.config)
        wait = float(self.config.get("wait_ms") or 0.0)  # the tablet doesn't wait: the desk speakers do, for it
        self.feed.set(lag_ms=round(self.source_lag_s * 1000 - wait, 1), master=0.0 if self.master <= 0 else 1.0,
                      boost_db=t["gain_db"], delay_ms=t["delay_ms"], enabled=t["enabled"],
                      usage="media" if t["hifi"] else "voice")

    def _open_mic(self, mic_name: str) -> tuple[Any, str]:
        """The laptop's own array first: the speakerphone's on-board processing holds its sound back ~157 ms more (in
        one measurement
the array read ~338 ms and the speakerphone 494.9), which would read as Bluetooth delay."""
        why = ""
        for name, raw in (("Microphone Array", True), ("Microphone Array", False), (mic_name, False)):
            try:  # raw first: no Windows processing to delay the sound or gate it out
                return self.io.Capture(name, loopback=False, **({"raw": True} if raw else {})).open(), ""
            except Exception as exc:  # noqa: BLE001 - unplugged, switched off or no raw mode: try the next one
                why = why or str(exc)
        return None, why

    def _start_measure(self, mic_name: str, seconds: float) -> None:
        if self._measure is not None or self._lineup is not None or self._levels is not None:
            return
        mic, why = self._open_mic(mic_name)
        if mic is None:
            self.emit({"event": "measured", "ok": False, "why": f"no mic: {why}"[:160]})
            return
        log.info("surround: measuring the desk speaker through %s", getattr(mic.endpoint, "name", "?"))
        for out in self.outputs.values():  # only the main speaker for a moment, so it's the one the mic hears
            out.fade_to = 0.0
        now = self.clock()
        self._measure = {"mic": mic, "from": now + FADE_OUT_S + 0.1, "until": now + FADE_OUT_S + 0.1 + seconds,
                         "src": [], "rec": []}

    def _measure_tick(self, packets: list[tuple[np.ndarray, int]]) -> None:
        m = self._measure
        if m is None:
            return
        now = self.clock()
        try:
            got = m["mic"].read()
        except Exception:  # noqa: BLE001
            got = []
        if now >= m["from"]:
            m["src"].extend(packets)
            m["rec"].extend(got)
        if now < m["until"]:
            return
        m["mic"].close()
        self._measure = None
        rate = self.ring.rate if self.ring else 48000
        lag, conf = source_lag(m["src"], m["rec"], rate)
        ok = lag is not None and 40 <= lag <= 600
        if ok and lag is not None:
            self.source_lag_s = lag / 1000
            self.config["source_lag_ms"] = lag
            for out in self.outputs.values():
                out.resync = True
        self.emit({"event": "measured", "ok": ok, "lag_ms": round(lag, 1) if lag is not None else None,
                   "confidence": round(conf, 1),
                   "why": "" if ok else ("nothing was playing" if conf == 0 else "the mic couldn't make out the desk speaker")})
        if not self.stopping and not self.config.get("quiet"):
            for out in self.outputs.values():
                out.fade_to = 1.0

    # ------------------------------------------------------------------ lining every speaker up by ear
    def _start_lineup(self, mic_name: str, desk_speaker_s: float, speaker_s: float) -> None:
        """The main speaker first, with the desk speakers quiet: how late it reaches the mic. Then each speaker that can be
        heard, alone, as early as it can and 6 dB softer: how late its own sound reaches the same mic. The mic's own
        delay is in both readings, so it cancels: each speaker's trim makes its sound land with the main speaker's."""
        if self._lineup is not None or self._measure is not None or self._levels is not None:
            return
        mic, why = self._open_mic(mic_name)
        if mic is None:
            self.emit({"event": "lined_up", "ok": False, "why": f"no mic: {why}"[:160], "speakers": {}})
            return
        log.info("surround: lining up by ear through %s", getattr(mic.endpoint, "name", "?"))
        for out in self.outputs.values():
            out.fade_to = 0.0
        now = self.clock()
        self._lineup = {"mic": mic, "mic_name": getattr(mic.endpoint, "name", ""), "phase": "desk speaker",
                        "from": now + FADE_OUT_S + 0.1, "until": now + FADE_OUT_S + 0.1 + desk_speaker_s,
                        "src": [], "rec": [], "speaker_s": speaker_s, "queue": [], "results": {}, "lag": None,
                        "key": None, "loop": None, "tap": [], "saved": None}

    def _lineup_tick(self, packets: list[tuple[np.ndarray, int]]) -> None:
        L = self._lineup
        if L is None:
            return
        now = self.clock()
        try:
            got = L["mic"].read()
        except Exception:  # noqa: BLE001
            got = []
        tap: list[tuple[np.ndarray, int]] = []
        if L["loop"] is not None:
            try:
                tap = L["loop"].read()
            except Exception:  # noqa: BLE001
                tap = []
        if now >= L["from"]:
            L["src"].extend(packets)
            L["rec"].extend(got)
            L["tap"].extend(tap)
        if now < L["until"]:
            return
        rate = self.ring.rate if self.ring else 48000
        if L["phase"] == "desk speaker":
            lag, conf = source_lag(L["src"], L["rec"], rate)
            if lag is None or not 40 <= lag <= 600:
                self._end_lineup(False, "nothing was playing" if conf == 0 else "the mic couldn't make out the desk speaker")
                return
            L["lag"] = lag
            for key, out in self.outputs.items():
                if out.muted:
                    L["results"][key] = {"heard": False, "why": "muted in Windows"}
                else:
                    L["queue"].append(key)
            self._next_speaker(now)
            return
        key, out = L["key"], self.outputs.get(L["key"])
        result: dict[str, Any] = {"heard": False, "why": "the mic couldn't hear it"}
        if out is None:
            result = {"heard": False, "why": "went away"}
        else:
            # where this speaker's stream sat on the main speaker's while it was timed (digital, exact), so the main speaker's
            # own arrival can be kept out of the window: it lands at (desk speaker's delay - that) after the speaker's
            k, conf = find_lag(timeline(L["src"], rate, float(min(q for _, q in L["src"])), self.config_secs(L)),
                               timeline(L["tap"], rate, float(min(q for _, q in L["src"])), self.config_secs(L) + 0.6),
                               int(0.6 * rate)) if L["src"] and L["tap"] else (0, 0.0)
            offset_ms = k / rate * 1000 if conf >= 6 else None
            hi = SPEAKER_MAX_S if offset_ms is None else min(SPEAKER_MAX_S, (L["lag"] - offset_ms - 25.0) / 1000)
            if hi >= 0.03:
                own, _ = arrival(L["tap"], L["rec"], rate, 0.002, hi, 3)
                if own is not None:
                    result = {"heard": True, "acoustic_ms": round(own, 1), "delay_ms": round(out.hw_ms - own, 1)}
            else:
                result = {"heard": False, "why": "too close to the desk speaker to tell apart"}
        L["results"][key] = result
        self._restore_speaker()
        self._next_speaker(now)

    @staticmethod
    def config_secs(L: dict[str, Any]) -> float:
        return float(L["speaker_s"]) + 0.2

    def _next_speaker(self, now: float) -> None:
        L = self._lineup
        while L is not None and L["queue"]:
            key = L["queue"].pop(0)
            out = self.outputs.get(key)
            if out is None:
                L["results"][key] = {"heard": False, "why": "went away"}
                continue
            try:
                loop = self.io.Capture(out.name, loopback=True, endpoint_id=out.endpoint_id).open()
            except Exception:  # noqa: BLE001
                L["results"][key] = {"heard": False, "why": "no loopback to time it by"}
                continue
            L.update(phase="speaker", key=key, loop=loop, tap=[], rec=[], src=[],
                     saved=(out.gain_db, out.delay_ms, out.fade_in_s), **{"from": now + 0.6, "until": now + 0.6 + L["speaker_s"]})
            out.set_gain(out.gain_db + SPEAKER_DB)
            out.delay_ms = -10_000.0  # as early as it can: its arrival and the main speaker's land well apart
            out.resync, out.fade_in_s, out.fade_to = True, 0.3, 1.0
            return
        self._end_lineup(True)

    def _restore_speaker(self) -> None:
        L = self._lineup
        if L is None or L["key"] is None:
            return
        out = self.outputs.get(L["key"])
        if out is not None and L["saved"] is not None:
            gain_db, delay_ms, fade_in_s = L["saved"]
            out.set_gain(gain_db)
            out.delay_ms, out.fade_in_s, out.fade_to, out.resync = delay_ms, fade_in_s, 0.0, True
        _close(L["loop"])
        L.update(key=None, loop=None, saved=None)

    def _end_lineup(self, ok: bool, why: str = "") -> None:
        L = self._lineup
        if L is None:
            return
        self._restore_speaker()
        _close(L["mic"])
        self._lineup = None
        if ok:
            self.source_lag_s = float(L["lag"]) / 1000
            self.config["source_lag_ms"] = L["lag"]
            for key, r in L["results"].items():
                if r.get("heard"):
                    self.config.setdefault("tune", {}).setdefault(key, {})["delay_ms"] = r["delay_ms"]
                    out = self.outputs.get(key)
                    if out is not None:
                        out.delay_ms = float(r["delay_ms"])
            for out in self.outputs.values():
                out.resync = True
        if not self.stopping and not self.config.get("quiet"):
            for out in self.outputs.values():
                out.fade_to = 1.0
        if self.feed is not None and self.feed.connected:  # downstairs: the desk mic can't hear it, so it isn't timed
            L["results"]["tablet"] = {"heard": False, "network": True, "why": "downstairs, out of the desk mic's reach"}
            self._sync_feed()  # it moves with the main speaker's new delay
        self.emit({"event": "lined_up", "ok": ok, "why": why, "mic": L["mic_name"],
                   "lag_ms": round(float(L["lag"]), 1) if L["lag"] is not None else None, "speakers": L["results"]})

    # ------------------------------------------------------------------ a soft level check through each speaker
    def _start_levels(self) -> None:
        """The room alone, then the main speaker and each audible speaker, one at a time, with 2 s of soft pink noise; the
        laptop's mics say how loud each is. Each other speaker's trim then brings it to the main speaker's level."""
        if self._levels is not None or self._lineup is not None or self._measure is not None or self.ring is None:
            return
        mic = source = None
        try:  # the laptop's own mics, raw: Windows' noise suppression hears steady test noise as silence, and
            # the speakerphone's own filter changes its level while it listens
            mic = self.io.Capture("Microphone Array", loopback=False, raw=True).open()
            source = self.io.Render(self.capture.endpoint.id, buffer_s=0.2).open()  # surround's one write to the main speaker
        except Exception as exc:  # noqa: BLE001
            _close(mic)
            mic, why = None, f"couldn't {'listen on the laptop mics' if mic is None else 'play on the desk speaker'}: {exc}"
        if mic is None:
            self.emit({"event": "levelled", "ok": False, "why": f"{why}"[:160], "speakers": {}})
            return
        log.info("surround: checking the levels through %s", getattr(mic.endpoint, "name", "?"))
        self._levels = {"mic": mic, "source": source, "queue": ["desk speaker", *[k for k, o in self.outputs.items()
                        if not o.muted]], "key": None, "heard": {}, "rec": [], "t0": self.clock(),
                        "qpc": float(self.io.qpc_100ns()), "pos": {}, "ambient": 0.0,
                        "results": {k: {"heard": False, "why": "muted in Windows"} for k, o in self.outputs.items()
                                    if o.muted}}

    def _levels_tick(self) -> None:
        L = self._levels
        assert L is not None
        try:
            L["rec"].extend(L["mic"].read())
        except Exception:  # noqa: BLE001
            pass
        at = self.clock() - L["t0"]
        source_rate = int(getattr(getattr(L["source"], "format", None), "rate", 0) or self.ring.rate)
        targets = [("desk speaker", L["source"], source_rate, 1.0)]  # its own volume knob applies to what it's given
        targets += [(k, o.render, o.dst_rate, o._gain * self.master) for k, o in self.outputs.items()]
        for key, render, rate, gain in targets:
            try:
                n = int(0.06 * rate) - int(render.queued())
                if n <= 0:
                    continue
                x = np.zeros(n, np.float32)
                if key == L["key"] and at < LEVEL_ON_S:
                    noise = pink_noise(int(LEVEL_ON_S * rate), rate)
                    start = L["pos"].get(key, 0)
                    part = noise[start:start + n]
                    x[:len(part)] = part * gain
                written = int(render.write(np.repeat(x[:, None], 2, axis=1)))
                if key == L["key"]:
                    L["pos"][key] = L["pos"].get(key, 0) + written
            except Exception as exc:  # noqa: BLE001 - this speaker went away mid-check
                if key == "desk speaker":
                    self._end_levels(False, f"lost the desk speaker: {exc}"[:160])
                    return
                self._drop(key, why_dropped(exc))
        ambient = L["key"] is None
        if at < (AMBIENT_S if ambient else LEVEL_ON_S + LEVEL_TAIL_S):
            return
        a, secs = (0.3, 1.1) if ambient else (0.7, 1.2)
        power = band_power(L["rec"], self.ring.rate, L["qpc"] + a * 1e7, secs)
        if ambient:
            L["ambient"] = power
        elif power > 4 * L["ambient"] and power > 0:  # at least 6 dB over the room
            L["heard"][L["key"]] = 10 * math.log10(power - L["ambient"])
        if not L["queue"]:
            self._end_levels(True)
            return
        L.update(key=L["queue"].pop(0), rec=[], t0=self.clock(), qpc=float(self.io.qpc_100ns()))

    def _end_levels(self, ok: bool, why: str = "") -> None:
        L = self._levels
        if L is None:
            return
        self._levels = None
        _close(L["mic"], L["source"])
        ref = L["heard"].get("desk speaker")
        if ok and ref is None:
            ok, why = False, "the mic couldn't hear the desk speaker over the room"
        results = L["results"]
        for key, out in self.outputs.items():
            out.resync, out._after_write, out._check = True, None, None  # back into line; the pause wasn't a stall
            if not ok or out.muted:
                continue
            if key not in L["heard"]:
                results[key] = {"heard": False, "why": "the mic couldn't hear it over the room"}
                continue
            diff = ref - L["heard"][key]
            old = out.gain_db
            new = round(max(-40.0, min(6.0, old + diff)), 1) if abs(diff) > 2.0 else old
            results[key] = {"heard": True, "diff_db": round(diff, 1), "old_gain_db": old, "gain_db": new}
            if new != old:
                out.set_gain(new)
                self.config.setdefault("tune", {}).setdefault(key, {})["gain_db"] = new
        self.emit({"event": "levelled", "ok": ok, "why": why, "speakers": results})

    def status(self) -> dict[str, Any]:
        playing = False
        if self.ring is not None and self.ring.end_qpc is not None:
            playing = float(self.io.qpc_100ns()) - self.ring.end_qpc < 1e7 and self.ring.last_level > 1e-4
        return {"event": "status", "source": self.source_name, "source_ok": self.capture is not None,
                "error": self.error, "scan_error": self.scan_error, "source_lag_ms": round(self.source_lag_s * 1000, 1),
                "master": round(self.master, 3), "playing": playing,
                "outputs": [o.status() for o in self.outputs.values()], "gone": dict(self.gone),
                "measuring": any(x is not None for x in (self._measure, self._lineup, self._levels)),
                "tablet": self.feed.status() if self.feed is not None else None}

    # ------------------------------------------------------------------ the loop
    def _service(self) -> None:
        """Hear the main speaker and top up every speaker: the part that must never wait."""
        packets: list[tuple[np.ndarray, int]] = []
        if self.capture is not None:
            try:
                packets = self.capture.read()
            except Exception as exc:  # noqa: BLE001 - the main speaker dropped: the speakers run on silence
                self.error = f"lost the {self.source_name or self.source_part.title()}: {exc}"[:200]
                _close(self.capture, self.volume)
                self.capture = self.volume = None
            if self.ring is not None:
                gain = 10 ** (float(self.config.get("source_gain_db") or 0.0) / 20)
                if gain != 1.0:
                    packets = [(x * np.float32(gain), qpc) for x, qpc in packets]
                for x, qpc in packets:
                    self.ring.write(x, qpc)
                    if self.feed is not None and self._levels is None:  # the tablet too (not the level check's noise)
                        self.feed.push(x, qpc, self.ring.end - len(x))
        if self._measure is not None:
            self._measure_tick(packets)
        if self._lineup is not None:
            self._lineup_tick(packets)
        if self._levels is not None:
            self._levels_tick()  # it writes every speaker itself meanwhile
        elif self.ring is not None:
            qpc_now = float(self.io.qpc_100ns())
            for key, out in list(self.outputs.items()):
                try:
                    out.tick(self.ring, qpc_now, self.source_lag_s, 1.0 if out.own_volume else self.master)
                    if out.listen(qpc_now, may_start=self._measure is None and self._lineup is None):
                        self.emit({"event": "output", "key": key, "name": out.name, "state": "open",
                                   "engine_ms": round(out.engine_ms, 1), "calibrated": True})  # surround keeps it
                except Exception as exc:  # noqa: BLE001 - this speaker went away; the main speaker and the others carry on
                    self._drop(key, why_dropped(exc))

    def step(self) -> bool:
        """One pass; False once it's done (stopped, and every speaker faded out)."""
        handled = False
        while True:
            try:
                self.handle(self.commands.get_nowait())
                handled = True
            except queue.Empty:
                break
        if handled:
            self._sync_feed()  # a trim or a new delay reaches the tablet now, not at the next volume look
        now = self.clock()
        if self.capture is None and not self.stopping and now >= self._next_source:
            self._next_source = now + 2.0
            self._open_source()
            if self.capture is None and not self._started_sent:
                self._started_sent = True
                self.emit(self.status() | {"event": "started"})
        self._service()
        if self.ring is not None and not self.stopping and now >= self._next_scan and not self._scanning:
            self._next_scan = now + RESCAN_S
            self._scanning = True  # the opener lists and opens speakers away from this loop
            if self.feed is not None:  # the plan has the tablet in it while its stream is connected
                self.config.setdefault("tablet", {})["connected"] = bool(self.feed.connected)
            self.opener.request({"config": json.loads(json.dumps(self.config)), "open": set(self.outputs)})
        try:
            result = self.opener.results.get_nowait()
        except queue.Empty:
            result = None
        if result is not None:
            self._scanning = False
            try:
                self._apply_scan(result)
            except Exception:  # noqa: BLE001
                log.debug("applying the scan failed", exc_info=True)
            if not self._started_sent:
                self._started_sent = True
                self.emit(self.status() | {"event": "started"})
        if now >= self._next_vol:
            self._next_vol = now + VOLUME_EVERY_S
            self._follow_volume()
            self._sync_feed()  # the tablet follows the main speaker's volume too, and a re-measured delay
        if now >= self._next_status:
            self._next_status = now + STATUS_EVERY_S
            self.emit(self.status())
        return not (self.stopping and all(o.silent for o in self.outputs.values()))

    def close(self) -> None:
        self.opener.stop()
        if self.feed is not None:
            self.feed.close()  # Basil's pass-through sees the end and tells the tablet to let go
        for key in list(self.outputs):
            out = self.outputs.pop(key)
            _close(out.render, out.loop)
        while True:  # speakers the opener had ready that never joined
            try:
                result = self.opener.results.get_nowait()
            except queue.Empty:
                break
            for _p, render, loop in (result.get("opened") or {}).values():
                _close(render, loop)
        for part in (self.capture, (self._measure or {}).get("mic"), (self._lineup or {}).get("mic"),
                     (self._lineup or {}).get("loop"), (self._levels or {}).get("mic"), (self._levels or {}).get("source"),
                     self.volume):
            if part is not None:
                try:
                    part.close()
                except Exception:  # noqa: BLE001
                    pass
        self.capture = self.volume = self._measure = self._lineup = self._levels = None

    def run(self) -> None:
        try:
            while self.step():
                self.sleep(TICK_S)
        finally:
            self.close()
            self.emit({"event": "stopped"})


# ---------------------------------------------------------------------------------------------------------- process
def _emit(event: dict[str, Any]) -> None:
    try:
        sys.stdout.write(json.dumps(event) + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        pass  # Basil is gone: stdin's end stops the loop


def main() -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    line = sys.stdin.readline()
    if not line:
        return 0
    config = json.loads(line)
    from . import wasapi

    owned = wasapi.com_init()
    wasapi.process_above_normal()  # a game on this PC mustn't hold the sound back
    wasapi.audio_thread_priority()
    feed = None
    tablet = config.get("tablet") or {}
    if tablet.get("secret") and not config.get("quiet"):  # the tablet downstairs: Basil passes this on to it
        from .surround_tablet import TabletFeed

        try:
            feed = TabletFeed(str(tablet["secret"]), qpc=wasapi.qpc_100ns)
            feed.start()
        except OSError as exc:  # no socket: the speakers on this PC still play
            log.warning("surround: no feed for the tablet: %s", exc)
            feed = None
    relay = Relay(config, _emit, io=wasapi, threaded_open=True, feed=feed)

    def read_commands() -> None:
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            try:
                relay.commands.put(json.loads(raw))
            except ValueError:
                log.warning("surround: not a command: %r", raw[:80])
        relay.commands.put({"cmd": "stop"})  # Basil closed the pipe: fade out and end

    threading.Thread(target=read_commands, name="surround-commands", daemon=True).start()
    try:
        relay.run()
    finally:
        wasapi.com_done(owned)
    return 0


if __name__ == "__main__":  # pragma: no cover
    import os

    code = main()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass  # Basil's end of the pipe is gone (he restarted): nothing left to tell him
    # straight out: Python's own flush at exit would hit the closed pipe and print "Exception ignored" into the log
    os._exit(code)
