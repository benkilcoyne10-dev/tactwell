"""Surround on the tablet station downstairs: what the main speaker plays, on the tablet's desk mic Luna, in time with it.

The tablet's speakerphone is paired to the tablet alone, so
this PC can't play on it the way it plays on the LG. The sound goes over the network instead:

1. The relay (``basil/surround_relay.py``, its own process) hands every packet it hears from the main speaker to a
   ``TabletFeed``, with the packet's place on the main speaker's timeline and its capture time (QPC, 100 ns). The feed is a
   socket on 127.0.0.1 that only Basil can open: the relay's config carries a fresh secret on every launch.
2. ``GET /api/surround/tablet`` (behind the API token like every /api route; the tablet signs in with its own device
   key) is one long-lived stream to the Basil app on the station. While surround is on, it passes the feed through
   frame by frame. Otherwise it sends a heartbeat every couple of seconds and waits, so "surround on" reaches the
   tablet at once, with no polling.
3. The app (``SurroundPlayer.java``) works out how its clock sits against this PC's from a few ``POST /api/surround/clock``
   pings (its report rides on them). It plays each frame at capture time + the main speaker's delay + the tablet's trim,
   less its own output delay, on the speakerphone's call link (Bluetooth SCO): the link the station already holds open to hear
   "Hey Basil", so its listening is untouched and the speakerphone's echo canceller takes the music out of its mic. Never the
   tablet's own speaker.

Wire format, little-endian, frame after frame: [kind u8][payload length u32][payload]
  HELLO   1  JSON: v, rate, channels, lag_ms, gain_db (0: the boost is applied here), boost_db, delay_ms,
             master (0 while the main speaker is muted, else 1), usage, enabled. Starts every feed connection.
  AUDIO   2  pos i64 (the first frame's place on the main speaker's timeline), qpc i64 (its capture time), PCM s16 LE
  CONTROL 3  JSON: the settings that changed, or {"stop": true}: fade out and let the track go until the next HELLO
  IDLE    4  qpc i64: alive, nothing to play right now
  SILENCE 5  pos i64, qpc i64, frames u32: digital silence (Spotify paused with its stream still open)
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import hmac
import json
import logging
import math
import socket
import struct
import threading
import time
from typing import Any, Callable

import numpy as np

log = logging.getLogger(__name__)

HELLO, AUDIO, CONTROL, IDLE, SILENCE = 1, 2, 3, 4, 5
HEADER = struct.Struct("<BI")
STAMP = struct.Struct("<qq")
GAP = struct.Struct("<qqI")
QPC = struct.Struct("<q")
VERSION = 1
KEY = "tablet"                     # the speaker key in surround's plan and trims
NAME = "desk mic (tablet station, Bluetooth)"
QUEUE_S = 1.0          # a connection this far behind loses its oldest sound (too late to play by then anyway)
IDLE_S = 1.0           # the feed's heartbeat while nothing plays
HEARTBEAT_S = 2.0      # Basil's, while surround is off
FRESH_S = 30.0         # a stream whose app hasn't reported for this long is taken as gone (a half-open connection)
LOG_EVERY_S = 30.0     # the app's own report goes into Basil's log this often while it plays
SEEN_S = 180.0         # an app heard from this recently is waiting to join: "surround on" waits a moment for it
# how much louder the music goes downstairs ("its running very weakly hard to tell"): the main speaker's
# loopback comes through quietly at the user's Spotify volume, and the speakerphone's call link is a small speaker. Up to this
# much, backed off whenever a peak would clip (Leveller). The user's trim for the tablet replaces it
BOOST_DB = 18.0
BOOST_MAX_DB = 30.0
HIFI_BOOST_DB = 18.0         # over the music link too (6 dB was too quiet)
HIFI = True                  # "downstairs in hi-fi" unless the user turns it off (worth it)
# the tablet's default trim (- plays it earlier). Starting
# 60 ms earlier was tried and was worse: the app's own delay is about 190 ms of the 340, so too
# little was left in hand for a network hiccup; its report showed gaps and 138 ms of playing late. Earlier
# needs that own delay shortened in the app first. The user's trim for the tablet replaces this
DELAY_MS = 0.0
# in hi-fi the music link's own delay is most of the main speaker's 340 ms: 338 with Android's 128 ms buffer,
# which app 1.16 caps at 60 ms; 40 ms later keeps enough in hand to play without gaps
HIFI_DELAY_MS = 40.0
CEILING = 10 ** (-1.0 / 20)    # the loudest a boosted sample goes: 1 dB under full scale
RELEASE_DB_S = 6.0             # after a loud moment the boost comes back this fast
ATTACK_FRAMES = 96             # ...and backs off over 2 ms
SETTINGS = ("lag_ms", "gain_db", "boost_db", "delay_ms", "master", "usage", "enabled")
# gain_db is the app's own gain and stays at 0: the boost is applied here on the PC, with the limiter
DEFAULTS: dict[str, Any] = {"lag_ms": 200.0, "gain_db": 0.0, "boost_db": BOOST_DB, "delay_ms": 0.0, "master": 1.0,
                            "usage": "voice", "enabled": True}


def now_100ns() -> int:
    """this PC's clock in the units WASAPI stamps its packets with (QueryPerformanceCounter, 100 ns)."""
    try:
        from . import wasapi

        if wasapi.available():
            return int(wasapi.qpc_100ns())
    except Exception:  # noqa: BLE001 - not Windows (tests elsewhere): the same counter through Python
        pass
    return time.perf_counter_ns() // 100


# ---------------------------------------------------------------------------------------------------------- frames
def frame(kind: int, payload: bytes = b"") -> bytes:
    return HEADER.pack(kind, len(payload)) + payload


def json_frame(kind: int, data: dict[str, Any]) -> bytes:
    return frame(kind, json.dumps(data, separators=(",", ":")).encode())


def idle_frame(qpc: int) -> bytes:
    return frame(IDLE, QPC.pack(int(qpc)))


def pcm16(x: np.ndarray, channels: int = 1) -> bytes:
    """Float frames × channels as 16-bit PCM. Mono is the average of the channels: the speakerphone is one speaker, and its
    call link carries one channel anyway."""
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 1:
        x = x[:, None]
    if channels == 1:
        y = x.mean(axis=1)
    else:
        y = (x if x.shape[1] >= 2 else np.repeat(x, 2, axis=1))[:, :2].reshape(-1)
    return np.rint(np.clip(y, -1.0, 32767 / 32768) * 32768).astype("<i2").tobytes()


def audio_frame(pos: int, qpc: int, x: np.ndarray, channels: int = 1) -> bytes:
    """One packet of the main speaker's sound; digital silence goes as its length alone."""
    x = np.asarray(x)
    if not np.any(x):
        return frame(SILENCE, GAP.pack(int(pos), int(qpc), len(x)))
    return frame(AUDIO, STAMP.pack(int(pos), int(qpc)) + pcm16(x, channels))


def decode(kind: int, body: bytes) -> Any:
    if kind in (HELLO, CONTROL):
        return json.loads(body)
    if kind == AUDIO:
        pos, qpc = STAMP.unpack_from(body)
        return {"pos": pos, "qpc": qpc, "pcm": np.frombuffer(body[STAMP.size:], "<i2")}
    if kind == IDLE:
        return {"qpc": QPC.unpack_from(body)[0]}
    if kind == SILENCE:
        pos, qpc, n = GAP.unpack_from(body)
        return {"pos": pos, "qpc": qpc, "frames": n}
    return body


def read_frames(buf: bytes) -> tuple[list[tuple[int, Any]], bytes]:
    """Every whole frame at the front of ``buf``, decoded, and the bytes left over (a frame cut short)."""
    out: list[tuple[int, Any]] = []
    while len(buf) >= HEADER.size:
        kind, n = HEADER.unpack_from(buf)
        if len(buf) < HEADER.size + n:
            break
        out.append((kind, decode(kind, buf[HEADER.size:HEADER.size + n])))
        buf = buf[HEADER.size + n:]
    return out, buf


# ------------------------------------------------------------------------------------------------------------ level
class Leveller:
    """Makes the music loud enough downstairs without distorting it: up to the boost louder, turned down at once
    whenever a peak would pass the ceiling, and brought back up gently."""

    def __init__(self) -> None:
        self.gain: float | None = None  # the gain at the end of the last packet

    def apply(self, x: np.ndarray, boost_db: float, rate: int) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32)
        n = len(x)
        if n == 0:
            return x
        want = 10 ** (min(float(boost_db), BOOST_MAX_DB) / 20)
        peak = float(np.max(np.abs(x)))
        limit = want if peak <= 0 else min(want, CEILING / peak)
        prev = limit if self.gain is None else self.gain
        if limit > prev:  # quieter again: come back up gently
            new = min(limit, prev * 10 ** (RELEASE_DB_S * n / max(1, rate) / 20))
            ramp = np.linspace(prev, new, n, endpoint=False, dtype=np.float32)
        else:
            new = limit
            ramp = np.full(n, new, np.float32)
            a = min(n, ATTACK_FRAMES)
            ramp[:a] = np.linspace(prev, new, a, endpoint=False, dtype=np.float32)
        self.gain = new
        return x * (ramp if x.ndim == 1 else ramp[:, None])


# ------------------------------------------------------------------------------------------ the feed (relay side)
LATE_MS = 250  # usual is 7-110 ms at the tablet


class _Conn:
    """One of Basil's connections to the feed: what's waiting to go, newest second of sound only."""

    def __init__(self, sock: Any, channels: int, station: str) -> None:
        self.sock = sock
        self.channels = channels
        self.station = station
        self.audio: collections.deque[bytes] = collections.deque(maxlen=int(QUEUE_S * 100) + 8)  # ~10 ms packets
        self.controls: list[bytes] = []
        self.cond = threading.Condition()
        self.alive = True
        self.sent = 0
        self.dropped = 0
        self.since = 0  # capture stamp of the oldest sound waiting
        self.late_said = 0  # when a late send was last logged


def _audio_priority() -> None:
    """This thread joins Windows' multimedia scheduler as audio (``wasapi.audio_thread_priority``); a nicety, never a
    reason not to serve."""
    try:
        from . import wasapi

        if wasapi.available():
            wasapi.audio_thread_priority()
    except Exception:  # noqa: BLE001
        log.debug("surround: no audio priority for the tablet's feed", exc_info=True)


def _read_line(sock: Any, limit: int) -> bytes:
    data = b""
    while b"\n" not in data and len(data) < limit:
        got = sock.recv(256)
        if not got:
            break
        data += got
    return data.split(b"\n", 1)[0]


class TabletFeed:
    """The relay's side: a socket on 127.0.0.1 for Basil alone (a secret), passing on every packet the relay hears from
    the main speaker, stamped. ``push()`` runs on the relay's loop and never waits: each connection has its own sender
    thread and keeps only the newest second, so a slow network can never stall the speakers on this PC."""

    def __init__(self, secret: str, rate: int = 48000, settings: dict[str, Any] | None = None,
                 qpc: Callable[[], int] | None = None) -> None:
        self.secret = str(secret)
        self.rate = int(rate)
        self.settings: dict[str, Any] = dict(DEFAULTS) | (settings or {})
        self.qpc = qpc or now_100ns
        self.port = 0
        self.stopping = False
        self.pushed = 0
        self._sock: Any = None
        self._conns: list[_Conn] = []
        self._lock = threading.Lock()
        self._closed = False
        self.leveller = Leveller()

    # ------------------------------------------------------------------ connections
    def start(self, host: str = "127.0.0.1", port: int = 0) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind((host, port))
        s.listen(4)
        self._sock = s
        self.port = int(s.getsockname()[1])
        threading.Thread(target=self._accept, name="surround-tablet-feed", daemon=True).start()
        return self.port

    def _accept(self) -> None:
        while not self._closed:
            try:
                sock, _addr = self._sock.accept()
            except OSError:
                return  # closed
            threading.Thread(target=self._serve, args=(sock,), name="surround-tablet-conn", daemon=True).start()

    def _serve(self, sock: Any) -> None:
        _audio_priority()  # this thread carries the sound to the tablet: scheduled like the relay's own loop
        conn: _Conn | None = None
        try:
            sock.settimeout(3.0)
            try:
                hello = json.loads(_read_line(sock, 2048) or b"{}")
            except ValueError:
                hello = {}
            if not isinstance(hello, dict) or not hmac.compare_digest(str(hello.get("secret") or ""), self.secret):
                return  # not Basil
            sock.settimeout(10.0)  # a send stuck this long: Basil's side is gone
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn = self.attach(sock, 2 if hello.get("channels") == 2 else 1, str(hello.get("station") or ""))
            self._send_loop(conn)
        except OSError:
            pass
        finally:
            if conn is not None:
                self.detach(conn)
            with contextlib.suppress(OSError):
                sock.close()

    def attach(self, sock: Any, channels: int = 1, station: str = "") -> _Conn:
        conn = _Conn(sock, channels, station)
        with self._lock:
            conn.controls.append(json_frame(HELLO, self.hello(channels)))
            if self.stopping:
                conn.controls.append(json_frame(CONTROL, {"stop": True}))
            self._conns.append(conn)
        log.info("surround: the %s joined", station or "tablet")
        return conn

    def detach(self, conn: _Conn) -> None:
        conn.alive = False
        with self._lock:
            if conn in self._conns:
                self._conns.remove(conn)
                log.info("surround: the %s left", conn.station or "tablet")

    def hello(self, channels: int = 1) -> dict[str, Any]:
        return {"v": VERSION, "rate": self.rate, "channels": channels} | dict(self.settings)

    def _send_loop(self, conn: _Conn) -> None:
        while conn.alive and not self._closed:
            with conn.cond:
                if not conn.controls and not conn.audio:
                    conn.cond.wait(IDLE_S)
                batch = conn.controls + list(conn.audio)
                conn.controls = []
                since, waiting = conn.since, bool(conn.audio)
                conn.audio.clear()
            if not conn.alive:
                return
            data = b"".join(batch) if batch else idle_frame(self.qpc())
            conn.sock.sendall(data)
            conn.sent += len(data)
            if waiting:
                self._note_late(conn, since)

    def _note_late(self, conn: _Conn, since: int) -> None:
        """Says when the relay itself held sound back, to set beside the tablet's "after capture" line: late here is
        this PC's sender thread or a full socket; late only there is Basil's server loop or the Wi-Fi."""
        now = self.qpc()
        ms = (now - since) / 10_000
        if ms >= LATE_MS and now - conn.late_said >= 100_000_000:  # one line per 10 s is enough to place a burst
            conn.late_said = now
            log.warning("surround: the relay sent the %s sound %.0f ms after capture", conn.station or "tablet", ms)

    @property
    def connected(self) -> bool:
        return bool(self._conns)

    # ------------------------------------------------------------------ what the relay hands over
    def push(self, x: np.ndarray, qpc: int, pos: int) -> None:
        """One packet the relay just heard from the main speaker (its timeline place and capture time)."""
        if not self._conns or self.stopping or not self.settings.get("enabled", True):
            return
        x = self.leveller.apply(x, float(self.settings.get("boost_db", BOOST_DB)), self.rate)
        with self._lock:
            conns = list(self._conns)
        built: dict[int, bytes] = {}
        for conn in conns:
            data = built.get(conn.channels)
            if data is None:
                data = built[conn.channels] = audio_frame(pos, qpc, x, conn.channels)
            with conn.cond:
                if len(conn.audio) == conn.audio.maxlen:
                    conn.dropped += 1  # the oldest goes: the network fell a second behind
                if not conn.audio:
                    conn.since = qpc
                conn.audio.append(data)
                conn.cond.notify()
        self.pushed += 1

    def _broadcast(self, data: bytes) -> None:
        with self._lock:
            conns = list(self._conns)
        for conn in conns:
            with conn.cond:
                conn.controls.append(data)
                conn.cond.notify()

    def set(self, **kv: Any) -> dict[str, Any]:
        """New settings (the main speaker's delay re-measured, the user's trim, the main speaker's volume): only what changed goes out,
        and every later connection's HELLO carries it."""
        changed = {k: v for k, v in kv.items() if k in SETTINGS and self.settings.get(k) != v}
        if changed:
            self.settings.update(changed)
            self._broadcast(json_frame(CONTROL, changed))
        return changed

    def stop(self) -> None:
        """Surround is going off: the app fades out (0.3 s, like the speakers on this PC) and lets its track go."""
        if not self.stopping:
            self.stopping = True
            self._broadcast(json_frame(CONTROL, {"stop": True}))

    def reset(self, rate: int) -> None:
        """The main speaker came back in a new format: every connection starts again with a HELLO at the new rate."""
        if int(rate) == self.rate:
            return
        self.rate = int(rate)
        with self._lock:
            conns = list(self._conns)
        for conn in conns:
            self._end(conn)

    def _end(self, conn: _Conn) -> None:
        conn.alive = False
        with conn.cond:
            conn.cond.notify()
        with contextlib.suppress(OSError):
            conn.sock.shutdown(socket.SHUT_RDWR)

    def status(self) -> dict[str, Any]:
        with self._lock:
            conns = list(self._conns)
        return {"port": self.port, "connected": len(conns), "enabled": bool(self.settings.get("enabled", True)),
                "sent_kb": round(sum(c.sent for c in conns) / 1024), "dropped": sum(c.dropped for c in conns),
                "rate": self.rate}

    def close(self) -> None:
        self._closed = True
        if self._sock is not None:
            with contextlib.suppress(OSError):
                self._sock.close()
        with self._lock:
            conns = list(self._conns)
        for conn in conns:
            self._end(conn)


# ------------------------------------------------------------------------------------- Basil's view of the station
REPORT_NUMBERS = ("out_ms", "bt_ms", "late_ms", "extra_ms", "rtt_ms", "late_frames", "dropouts", "underruns", "gain_db",
                  "buffered_ms", "offset_ms")
REPORT_TEXT = ("route", "device", "app", "state", "usage")
REPORT_FLAGS = ("playing", "ducked", "routed", "hifi")


def clean_report(data: Any) -> dict[str, Any]:
    """The app's report, as numbers, flags and short text only: it's the device's word, shown on Basil's status."""
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    for k in REPORT_NUMBERS:
        try:
            v = float(data[k])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(v):
            out[k] = round(max(-1e6, min(1e6, v)), 1)
    for k in REPORT_TEXT:
        if isinstance(data.get(k), str):
            out[k] = " ".join(data[k].split())[:60]
    for k in REPORT_FLAGS:
        if isinstance(data.get(k), bool):
            out[k] = data[k]
    return out


class TabletLink:
    """Which station streams Basil is serving and what each app last said about itself."""

    def __init__(self, time_fn: Callable[[], float] = time.time) -> None:
        self._time = time_fn
        self.streams: dict[str, dict[str, Any]] = {}  # key -> {"open": n, "passing": n, "since": t}
        self.reports: dict[str, dict[str, Any]] = {}  # key -> the app's last report, with "at"
        self._logged: dict[str, float] = {}           # key -> when its report last went into the log

    def _s(self, key: str) -> dict[str, Any]:
        return self.streams.setdefault(key, {"open": 0, "passing": 0, "since": None})

    def opened(self, key: str) -> None:
        self._s(key)["open"] += 1

    def closed(self, key: str) -> None:
        s = self._s(key)
        s["open"] = max(0, s["open"] - 1)

    def passing(self, key: str, on: bool) -> None:
        s = self._s(key)
        s["passing"] = max(0, s["passing"] + (1 if on else -1))
        if on and s["passing"] == 1:
            s["since"] = self._time()
        elif not s["passing"]:
            s["since"] = None

    def report(self, key: str, data: dict[str, Any]) -> None:
        clean, now = clean_report(data), self._time()
        self.reports[key] = clean | {"at": now}
        if clean.get("playing") and now - self._logged.get(key, 0.0) >= LOG_EVERY_S:
            self._logged[key] = now  # the station can't be read over adb when wireless debugging is off
            log.info("surround: the %s says %s", key,
                     ", ".join(f"{k}={v}" for k, v in sorted(clean.items()) if k not in ("app", "device")))

    def connected(self, key: str = KEY) -> bool:
        """The station is playing surround: its stream is passing the feed through, and its app is still reporting (or
        only just started)."""
        s = self.streams.get(key) or {}
        if not s.get("passing"):
            return False
        now = self._time()
        rep = self.reports.get(key) or {}
        return now - float(s.get("since") or now) < FRESH_S or now - float(rep.get("at") or 0) < FRESH_S

    def seen_recently(self, key: str = KEY, within: float = SEEN_S) -> bool:
        rep = self.reports.get(key) or {}
        s = self.streams.get(key) or {}
        return bool(s.get("open")) or self._time() - float(rep.get("at") or 0) < within

    def outputs(self, tune: dict[str, Any]) -> list[dict[str, Any]]:
        """The station as one of surround's speakers, for what Basil says and shows (only while it's playing)."""
        out = []
        for key in sorted(self.streams):
            t = tune.get(key) or {}
            if not self.connected(key) or t.get("enabled", True) is False:  # gone, or the user left it out
                continue
            rep = self.reports.get(key) or {}
            fresh = self._time() - float(rep.get("at") or 0) < FRESH_S
            late = float(rep.get("late_ms") or 0.0) + float(rep.get("extra_ms") or 0.0) if fresh else 0.0
            out.append({"key": key, "name": NAME, "kind": "network", "network": True, "muted": False,
                        "enabled": bool(t.get("enabled", True)), "gain_db": float(t.get("gain_db", HIFI_BOOST_DB if t.get("hifi", HIFI) else BOOST_DB)),
                        "delay_ms": float(t.get("delay_ms", HIFI_DELAY_MS if t.get("hifi", HIFI) else DELAY_MS)),
                        "behind_ms": round(max(0.0, late), 1),
                        "route": rep.get("route", "") if fresh else "", "out_ms": rep.get("out_ms") if fresh else None})
        return out

    def status(self) -> dict[str, Any]:
        return {key: {"connected": self.connected(key), "streams": s.get("open", 0),
                      "report": self.reports.get(key) or {}} for key, s in self.streams.items()} | {
            key: {"connected": False, "streams": 0, "report": rep} for key, rep in self.reports.items()
            if key not in self.streams}


# ------------------------------------------------------------------------------------------ Basil's routes (/api)
def station_key(name: Any) -> str:
    """Any named station plays as the tablet (there's one station: the living room tablet). No name: not a station."""
    return KEY if str(name or "").strip() else ""


async def _pass_feed(resp: Any, sur: Any, key: str, port: int, channels: int) -> bool:
    """The relay's feed through to the tablet until it ends (surround off, a restart). False if it couldn't connect."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 3.0)
    except (OSError, asyncio.TimeoutError):
        return False
    sur.tablets.passing(key, True)
    try:
        writer.write((json.dumps({"secret": sur.feed_secret, "station": key, "channels": channels}) + "\n").encode())
        await writer.drain()
        while True:
            data = await reader.read(65536)
            if not data:
                return True
            began = time.monotonic()
            await resp.write(data)
            if (took := (time.monotonic() - began) * 1000) >= LATE_MS:  # the tablet isn't taking it: the Wi-Fi
                log.warning("surround: passing sound to the %s took %.0f ms", key, took)
    finally:
        sur.tablets.passing(key, False)
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


async def tablet_stream(request: Any, sur: Any) -> Any:
    """GET /api/surround/tablet?station=tablet: the station's one long-lived surround stream. While surround is on, the
    relay's feed passes through; when it goes off the app gets {"stop": true} and a heartbeat every couple of seconds
    until it's back on. The tablet keeps this one request open; nothing is polled."""
    from aiohttp import web

    key = station_key(request.query.get("station"))
    if not key:
        return web.json_response({"error": "only a Basil station plays surround (?station=…)"}, status=400)
    channels = 2 if request.query.get("ch") == "2" else 1
    resp = web.StreamResponse(status=200, headers={"Content-Type": "application/octet-stream",
                                                   "Cache-Control": "no-store"})
    await resp.prepare(request)
    sur.tablets.opened(key)
    try:
        while True:
            port = sur.feed_port if sur.running else None
            if port:
                ended = await _pass_feed(resp, sur, key, port, channels)
                await resp.write(json_frame(CONTROL, {"stop": True}))  # whatever ended it, the app lets go
                if not ended:
                    await asyncio.sleep(1.0)  # the relay is starting or stopping: don't spin on it
                continue
            await resp.write(idle_frame(now_100ns()))
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(sur.change_event.wait(), HEARTBEAT_S)
    except (ConnectionError, RuntimeError):  # the tablet went away (a closing transport says RuntimeError)
        pass
    finally:
        sur.tablets.closed(key)
    return resp


async def tablet_clock(request: Any, sur: Any) -> Any:
    """POST /api/surround/clock?station=tablet: this PC's clock now, for the app's offset (it keeps the fastest of a few
    round trips); the body is the app's report on itself (route, own delay, how far off it plays)."""
    from aiohttp import web

    t = now_100ns()
    data: Any = {}
    if request.can_read_body:
        try:
            data = await request.json()
        except Exception:  # noqa: BLE001 - a report that doesn't parse costs the report, never the clock
            data = {}
    key = station_key(request.query.get("station")) or KEY
    if isinstance(data, dict) and data:
        sur.tablets.report(key, data)
    return web.json_response({"qpc": t, "on": bool(sur.on), "playing": sur.tablets.connected(key)})


async def tablet_report(request: Any, sur: Any) -> Any:
    """GET /api/surround/report: what each station's app last said about itself (route, lateness, gaps, whether it's
    dipping for a conversation), with its age in seconds, and the relay's side of the feed. Read-only."""
    from aiohttp import web

    now = sur.tablets._time()
    stations = sur.tablets.status()
    for s in stations.values():
        at = (s.get("report") or {}).get("at")
        s["report_age_s"] = round(now - float(at), 1) if at else None
    return web.json_response({"on": bool(sur.on), "stations": stations,
                              "feed": (getattr(sur, "state", None) or {}).get("tablet")})


def add_routes(router: Any, basil: Any) -> None:
    """Called from ``server.create_app``: the routes are under /api, so the auth middleware checks the token (or the
    tablet's own device key) before any of them runs."""

    async def stream(request: Any) -> Any:
        return await tablet_stream(request, basil.surround)

    async def clock(request: Any) -> Any:
        return await tablet_clock(request, basil.surround)

    async def report(request: Any) -> Any:
        return await tablet_report(request, basil.surround)

    router.add_get("/api/surround/tablet", stream)
    router.add_post("/api/surround/clock", clock)
    router.add_get("/api/surround/report", report)

    async def card(request: Any) -> Any:
        from aiohttp import web

        return web.json_response(basil.surround.card())

    async def switch(request: Any) -> Any:
        """POST /api/surround {"on": true|false}: the HUD's switch, a person at a screen."""
        from aiohttp import web

        data = await request.json() if request.can_read_body else {}
        on = data.get("on") if isinstance(data, dict) else None
        if not isinstance(on, bool):
            return web.json_response({"error": 'send {"on": true} or {"on": false}'}, status=400)
        sur = basil.surround
        return web.json_response(await (sur.turn_on("hud") if on else sur.turn_off("hud")))

    router.add_get("/api/surround", card)
    router.add_post("/api/surround", switch)

    async def levels(request: Any) -> Any:
        """POST /api/surround/levels (this PC only; it plays a sound): the soft level check, or {"undo": true}."""
        from aiohttp import web

        from .server import _body, is_local_request

        if not is_local_request(request):
            return web.json_response({"error": "check the levels from the PC running Basil"}, status=403)
        data = await _body(request)
        sur = basil.surround
        return web.json_response(await (sur.undo_levels("hud") if data.get("undo") else sur.check_levels("hud")))

    router.add_post("/api/surround/levels", levels)

    async def timing(request: Any) -> Any:
        """POST /api/surround/timing (this PC only): {"delay_ms": n} locks in the tablet's measured delay, {"lineup": true} times the desk speakers
        by ear, {"undo": true} undoes either."""
        from aiohttp import web

        from .server import _body, is_local_request

        if not is_local_request(request):
            return web.json_response({"error": "set the timing from the PC running Basil"}, status=403)
        data = await _body(request)
        sur = basil.surround
        if data.get("undo"):
            return web.json_response(await sur.undo_timing("hud"))
        if data.get("lineup"):  # by ear, from what's playing on the main speaker
            return web.json_response(await sur.line_up("hud"))
        try:
            delay = float(data["delay_ms"])
        except (KeyError, TypeError, ValueError):
            return web.json_response({"error": 'send {"delay_ms": n}, {"lineup": true} or {"undo": true}'}, status=400)
        return web.json_response(await sur.set_timing(delay, "hud"))

    router.add_post("/api/surround/timing", timing)
