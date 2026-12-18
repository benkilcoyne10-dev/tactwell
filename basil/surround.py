"""Surround sound: "Basil, surround sound on" and the music (and Basil's announcements) play on every speaker this PC
can reach at once, lined up so they sound like one system. "Surround off" goes back to normal: the main speaker alone.

How (each device on its own job):
- Spotify keeps playing on the main speaker exactly as before: nothing here touches Spotify, its volume or the main speaker,
  so turning surround on or off never dips or interrupts a song.
- A relay process (``basil/surround_relay.py``) listens to what Windows sends the main speaker (loopback) and plays it on
  the other speakers (the laptop speakers, the LG monitor while its screen is on; the speakerphone only if the user adds it, since
  it's this PC's conversation speaker), each held back by the main speaker's Bluetooth delay minus its own, so they all
  sound at the same moment. Announcements go to the main speaker, so they come along on every speaker for free; Basil's
  answers to the user at the desk stay on the speakerphone.
- The on/off switch is a setting (``surround.on``): it survives restarts, and the relay comes back with Basil.

This module is the side of it that lives inside Basil: the switch, the voice phrases, the tools, the speaker plan
(which speaker is what, its defaults and the user's trims) and the relay's lifecycle. Only the user turns it on or off.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import socket
import sys
import time
from pathlib import Path
from typing import Any, Callable

from .surround_tablet import (BOOST_DB, BOOST_MAX_DB, DELAY_MS, HIFI, HIFI_BOOST_DB, HIFI_DELAY_MS,
                              KEY as TABLET_KEY, NAME as TABLET_NAME,
                              TabletLink)

log = logging.getLogger(__name__)

ON_KEY = "surround.on"
TUNE_KEY = "surround.tune"      # {speaker key: {"gain_db", "delay_ms", "enabled"}}: The user's trims
LAG_KEY = "surround.lag"        # {"ms", "measured_at"}: how late the main speaker sounds after Windows sends it
ENGINE_KEY = "surround.engine"  # {speaker key: ms}: Windows' processing per speaker, last calibrated
UNDO_KEY = "surround.levels_undo"  # {speaker key: {"trim": the saved gain before, or None, "gain_db": what it played at}}
TIMING_UNDO_KEY = "surround.timing_undo"  # {"lag": the main speaker's saved delay before, "trims": {speaker: delay or None}}
GAMING_KEY = "surround.gaming"  # {"on", "desk mic", "tablet"}: how it was before gaming mode
PERSON_SOURCES = {"chat", "voice", "hud", "cli", "user"}
SOURCE = "desk speaker"
# "upstairs wait": the music app's Windows output is set to this PC's muted laptop speakers, surround reads
# that instead, and the main speaker plays it late enough for downstairs to be in step
WAIT_KEY = "surround.wait"      # {"on", "ms"}
WAIT_SOURCE = "Senary"          # the laptop speakers: their loopback carries the sound while they stay muted
WAIT_DEFAULT_MS = 150.0
WAIT_RANGE_MS = (100.0, 400.0)  # under 100 the main speaker's own queue can't be kept filled
WAIT_GAIN_DB = -10.0            # that loopback reads about 11 dB louder than what was sent
DEFAULT_LAG_MS = 200.0          # Bluetooth A2DP on Windows: about 150-250 ms until measured
START_WAIT_S = 12.0             # opening and calibrating every speaker takes about a second each
MEASURE_S = 8.0                 # four 2 s parts that have to agree (the relay listens 8 s at least)
SPEAKER_S = 6.0                 # each speaker timed on its own: three 2 s parts
RESTARTS = 3                    # the relay died this many times in RESTART_WINDOW_S: stop trying until asked
RETRY_PAUSES_S = (3, 10, 30)  # before each try at bringing a dead relay back
SILENT_S = 30.0                 # it reports every 5 s; this long without a line and it's wedged
NO_SOURCE = "the desk speaker isn't connected to this PC"

# speaker kinds: whether surround uses one by default, its level, its own delay after Windows (hw), and Windows'
# processing before calibration has measured it (engine)
KINDS: dict[str, dict[str, Any]] = {
    # the speakerphone: left out unless the user adds it (trim enabled=True). It's this PC's conversation device, with
    # Basil's replies, the "hey basil" tone and Phone Link calls, so music there would sit under all of them, and the
    # laptop speakers and the LG already cover the desk
    "usb":       {"enabled": False, "gain_db": -6.0, "hw_ms": 4.0, "engine_ms": 15.0},
    "internal":  {"enabled": True, "gain_db": 0.0, "hw_ms": 2.0, "engine_ms": 40.0},    # this PC's own speakers
    "display":   {"enabled": True, "gain_db": 0.0, "hw_ms": 25.0, "engine_ms": 15.0},   # the LG monitor (HDMI/DP)
    "bluetooth": {"enabled": False, "gain_db": 0.0, "hw_ms": 200.0, "engine_ms": 15.0},  # another BT speaker
    "headset":   {"enabled": False, "gain_db": -12.0, "hw_ms": 4.0, "engine_ms": 15.0},  # never blast someone's ears
    "virtual":   {"enabled": False, "gain_db": 0.0, "hw_ms": 0.0, "engine_ms": 15.0},   # Steam, cables, mixers
    "other":     {"enabled": False, "gain_db": 0.0, "hw_ms": 10.0, "engine_ms": 15.0},
    # the tablet station downstairs: its speakerphone, over the
    # network through the Basil app, which times itself (basil/surround_tablet.py). On while its stream is connected;
    # its gain is a boost with a limiter (up to +30 dB): another room, on a small speaker at call volume
    "network":   {"enabled": True, "gain_db": BOOST_DB, "delay_ms": DELAY_MS, "hw_ms": 0.0, "engine_ms": 0.0,
                  # "downstairs in hi-fi": Bluetooth's music link while the main speaker plays, and the station doesn't
                  # hear "Hey Basil" until it goes quiet (worth it)
                  "hifi": HIFI},
}
_KIND_RX: list[tuple[re.Pattern[str], str, str | None]] = [
    (re.compile(r"desk speaker", re.I), "bluetooth", "desk speaker"),
    (re.compile(r"steam streaming|virtual|vb-audio|voicdesk_micer|\bcable (?:input|output)\b|oculus|nvidia broadcast"
                r"|wave link|sonar", re.I), "virtual", None),
    (re.compile(r"desk mic|officecore|\bluna\b", re.I), "usb", "desk mic"),
    (re.compile(r"headphones?|headset|earbuds?|\bbuds\b|airpods|hands-free", re.I), "headset", None),
    (re.compile(r"lg ultragear|display audio|\bhdmi\b|displayport|\bdp audio\b|nvidia high definition"
                r"|amd high definition|\bmonitor\b", re.I), "display", "monitor"),
    (re.compile(r"senary|realtek|conexant|cirrus|\bsst\b|smart sound|speakers \((?:high definition|hd) audio", re.I),
     "internal", "laptop"),
    (re.compile(r"\bbt\b|bluetooth|jbl|bose|sony|soundcore|anker|ue boom|marshall|sonos", re.I), "bluetooth", None),
]
SPOKEN = {"desk speaker": "the desk speaker", "desk mic": "the desk mic", "laptop": "the laptop speakers", "monitor": "the LG monitor",
          TABLET_KEY: "the tablet's desk mic downstairs"}
_WORDS = {"desk mic": "desk mic", "speakerphone": "desk mic", "laptop": "laptop", "computer": "laptop", "pc": "laptop",
          "monitor": "monitor", "lg": "monitor", "screen": "monitor", "display": "monitor",
          "desk speaker": "desk speaker", "tablet": TABLET_KEY, "tablet's": TABLET_KEY, "tablets": TABLET_KEY,
          "downstairs": TABLET_KEY, "station": TABLET_KEY, "living": TABLET_KEY}


_WORDS.setdefault(socket.gethostname().split(".")[0].lower(), "laptop")  # this computer's own name


BLUETOOTH_BUSES = ("BTHENUM", "BTHHFENUM", "BTHLEDEVICE", "BTHLE")
BT_FILL_S = 0.15  # a Bluetooth link takes sound in gulps: keep more queued so it never runs dry


def classify(name: str, bus: str = "") -> tuple[str, str]:
    """(key, kind) for a Windows speaker: "Speakers (desk mic OfficeCore Luna)" -> ("desk mic", "usb"). How it's connected
    wins over its name: the desk mic also shows up over Bluetooth as "Headphones (2- desk mic OfficeCore Luna)", which
    is ("desk mic-bt", "bluetooth"), with Bluetooth's ~300 ms of delay, never the 4 ms of its USB cable (taken
    for the USB one, it played choppy and ~300 ms behind the others)."""
    key, kind = _slug(name), "other"
    for rx, k, kk in _KIND_RX:
        if rx.search(name or ""):
            key, kind = kk or _slug(name), k
            break
    if (bus or "").upper() in BLUETOOTH_BUSES:
        return (key if kind == "bluetooth" or key.endswith("-bt") else f"{key}-bt"), "bluetooth"
    return key, kind


def _device_name(ep: dict[str, Any]) -> str:
    """The device's own name with Windows' "2- " (a second endpoint with the same name) taken off."""
    raw = str(ep.get("device") or "") or (re.search(r"\(([^)]+)\)", str(ep.get("name") or "")) or [None, ""])[1] or ""
    return re.sub(r"^\d+-\s*", "", raw).strip().lower()


def _slug(name: str) -> str:
    m = re.search(r"\(([^)]+)\)", name or "")
    base = (m.group(1) if m else name or "speaker").lower()
    return re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:32] or "speaker"


def spoken(key: str, name: str = "") -> str:
    if key in SPOKEN:
        return SPOKEN[key]
    m = re.search(r"\(([^)]+)\)", name or "")
    return "the " + (m.group(1) if m else name or key)


def plan_outputs(endpoints: list[dict[str, Any]], config: dict[str, Any]) -> list[dict[str, Any]]:
    """Every speaker Windows has except the source (the main speaker), with what surround does with it: on or off, level,
    trim, and its delays. The user's trims (config["tune"]) win over the kind's defaults."""
    source = str(config.get("source") or SOURCE).lower()
    tune = config.get("tune") or {}
    engine = config.get("engine") or {}
    # Bluetooth's own delay, until it's measured: like the main speaker's (also Bluetooth from this PC), less the air
    bt_ms = max(150.0, float(config.get("source_lag_ms") or DEFAULT_LAG_MS) - float(config.get("wait_ms") or 0.0) - 15.0)
    eps = [ep for ep in endpoints if str(ep.get("name") or "") and source not in str(ep.get("name") or "").lower()]
    # keys mustn't depend on the order Windows lists speakers in: wired before Bluetooth, then by name
    eps.sort(key=lambda ep: (str(ep.get("bus") or "").upper() in BLUETOOTH_BUSES, str(ep.get("name") or "")))
    wired = {_device_name(ep) for ep in eps if str(ep.get("bus") or "").upper() not in BLUETOOTH_BUSES}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ep in eps:
        name, bus = str(ep.get("name") or ""), str(ep.get("bus") or "").upper()
        key, kind = classify(name, bus)
        while key in seen:
            key += "-2"
        seen.add(key)
        d = KINDS[kind]
        t = tune.get(key) or {}
        bluetooth = kind == "bluetooth"
        twin = bluetooth and bool(_device_name(ep)) and _device_name(ep) in wired  # the same speaker, over Bluetooth
        wait = float(config.get("wait_ms") or 0.0)
        if wait and key == "desk speaker":  # upstairs wait: the main speaker is an ordinary speaker, ``wait`` late
            out.append({"key": key, "id": ep.get("id", ""), "name": name, "kind": kind, "bus": bus, "twin": False,
                        "enabled": True, "gain_db": float(t.get("gain_db", 0.0)), "delay_ms": float(t.get("delay_ms", 0.0)),
                        "hw_ms": float(config.get("source_lag_ms") or DEFAULT_LAG_MS) - wait, "engine_ms": 0.0,
                        "fill_s": 0.08, "own_volume": True, "calibrate": False})  # Windows applies its volume itself
            continue
        out.append({"key": key, "id": ep.get("id", ""), "name": name, "kind": kind, "bus": bus,
                    # a Bluetooth twin of a speaker that's also on a cable is never played: it would double it
                    "enabled": False if twin else bool(t.get("enabled", d["enabled"])), "twin": twin,
                    "gain_db": float(t.get("gain_db", d["gain_db"])), "delay_ms": float(t.get("delay_ms", 0.0)),
                    "hw_ms": bt_ms if bluetooth else float(d["hw_ms"]),
                    "engine_ms": float(engine.get(key, d["engine_ms"])), "fill_s": BT_FILL_S if bluetooth else 0.06})
    if (config.get("tablet") or {}).get("connected") and TABLET_KEY not in seen:
        out.append(tablet_plan(config))  # the station downstairs, while its stream is connected
    return sorted(out, key=lambda p: p["name"])


def tablet_plan(config: dict[str, Any]) -> dict[str, Any]:
    """The tablet station's desk mic as one of surround's speakers. Nothing on this PC opens it: the relay's feed carries the
    sound and the Basil app on the tablet times itself, so it has no delays of its own here, only the user's trim (his
    delay_ms moves it later or earlier against the main speaker) and its level."""
    t = (config.get("tune") or {}).get(TABLET_KEY) or {}
    d = KINDS["network"]
    hifi = bool(t.get("hifi", d["hifi"]))
    return {"key": TABLET_KEY, "id": "", "name": TABLET_NAME, "kind": "network", "bus": "NET",
            "enabled": bool(t.get("enabled", d["enabled"])), "twin": False,
            "gain_db": float(t.get("gain_db", HIFI_BOOST_DB if hifi else d["gain_db"])),
            "delay_ms": float(t.get("delay_ms", HIFI_DELAY_MS if hifi else d["delay_ms"])), "hw_ms": 0.0, "engine_ms": 0.0, "fill_s": 0.0, "hifi": hifi}


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def lineup_said(r: dict[str, Any], lag_before: float = DEFAULT_LAG_MS) -> str:
    """What lining up by ear found, in a breath or two."""
    if not r.get("ok"):
        return (f"I couldn't line the speakers up this time ({r.get('why') or 'the reading was not clear'}); the timing "
                "stays as it was.")
    speakers = r.get("speakers") or {}
    text = f"Lined up by ear. The desk speaker reaches the desk {float(r['lag_ms']):.0f} ms after this PC sends it"
    heard = [(k, v) for k, v in speakers.items() if v.get("heard")]
    if heard:
        names = [spoken(k) + (f" (its own delay: {float(v['acoustic_ms']):.0f} ms)"
                              if float(v.get("acoustic_ms") or 0) >= 40 else "") for k, v in heard]
        many = len(names) > 1 or names[0].startswith("the laptop speakers")
        text += f", and {_join(names)} {'are' if many else 'is'} now in step with it"
    text += "."
    unheard = [f"{spoken(k)} ({v.get('why') or 'not heard'})" for k, v in speakers.items()
               if not v.get("heard") and not v.get("network")]
    if unheard:
        text += f" I couldn't time {_join(unheard)}."
    if any(v.get("network") for v in speakers.values()):  # downstairs: it times itself against the main speaker's delay
        text += (f" {spoken(TABLET_KEY)[0].upper()}{spoken(TABLET_KEY)[1:]} moves with the desk speaker's new delay; the "
                 "desk mic can't hear that far, so it isn't timed by ear.")
    return text


_SUR = r"surround(?:[- ]?sound)?(?: mode)?"
_ON = re.compile(
    rf"^(?:{_SUR} on|(?:turn|switch|put) on (?:the )?{_SUR}|(?:turn|switch|put) (?:the )?{_SUR} on"
    rf"|(?:start|enable|activate) (?:the )?{_SUR}|(?:go|switch) (?:to )?{_SUR}"
    r"|(?:play )?(?:the )?music everywhere|play (?:it|this|the music|music) everywhere"
    r"|(?:play )?(?:the )?(?:music|sound) (?:on|through) (?:all|every)(?: of)? (?:the |my )?speakers?)$", re.I)
_OFF = re.compile(
    rf"^(?:{_SUR} off|(?:turn|switch) off (?:the )?{_SUR}|(?:turn|switch) (?:the )?{_SUR} off"
    rf"|(?:stop|disable|end|kill|cancel) (?:the )?{_SUR}"
    r"|(?:(?:put |play |keep )?(?:the )?(?:music|sound|it) (?:back )?on )?(?:just|only) the desk speaker"
    r"|(?:the )?desk speaker only|(?:go )?back to (?:just |only )?the desk speaker(?: only)?"
    r"|back to normal (?:sound|speakers|audio))$", re.I)
_STATUS = re.compile(
    rf"^(?:is (?:the )?{_SUR}(?: on| working| running)?|{_SUR} status|how(?:'s| is) (?:the )?{_SUR}(?: doing)?"
    r"|which speakers are (?:on|playing)|what speakers are (?:on|playing))$", re.I)
_MEASURE = re.compile(
    rf"^(?:(?:line up|sync|synchronize|calibrate|tune|align|time) (?:the |my )?(?:{_SUR}|speakers?)(?: speakers?)?"
    rf"|line (?:the |my )?(?:speakers?|{_SUR}) up)$", re.I)

_GAME = r"(?:gaming|game) mode"
_GAMING_ON = re.compile(rf"^(?:{_GAME}(?: on)?|(?:turn|switch|put) on (?:the )?{_GAME}"
                        rf"|(?:turn|switch|put) (?:the )?{_GAME} on|(?:start|enable|activate) (?:the )?{_GAME})$", re.I)
_GAMING_OFF = re.compile(rf"^(?:{_GAME} off|(?:turn|switch) off (?:the )?{_GAME}|(?:turn|switch) (?:the )?{_GAME} off"
                         rf"|(?:stop|disable|end|exit) (?:the )?{_GAME})$", re.I)
_HOMEWORK = re.compile(r"^(?:homework mode(?P<a> on| off)?|(?:turn|switch|put) (?P<b>on|off) (?:the )?homework mode"
                       r"|(?:turn|switch|put) (?:the )?homework mode (?P<c>on|off)"
                       r"|(?P<d>start|enable|activate|stop|disable|end|exit) (?:the )?homework mode)$", re.I)
_LEVELS = re.compile(r"^(?:check|even out|balance|match) (?:the |my )?(?:speaker|speakers'?|surround) (?:levels|volumes?)$", re.I)
_UNDO_TIMING = re.compile(r"^undo (?:the )?(?:tablet|downstairs|speaker|speakers'?|surround)(?:'s)? (?:timing|delay|line[- ]?up)$", re.I)
_UNDO_LEVELS = re.compile(r"^undo (?:the )?(?:speaker|speakers'?|surround) (?:levels|volumes?)(?: check)?$", re.I)
_WAIT = r"upstairs (?:wait|delay)"
_WAIT_ON = re.compile(rf"^(?:(?:the )?{_WAIT} on|(?:turn|switch) on (?:the )?{_WAIT}|(?:turn|switch) (?:the )?{_WAIT} on"
                      r"|make (?:the )?upstairs wait)$", re.I)
_WAIT_OFF = re.compile(rf"^(?:(?:the )?{_WAIT} off|(?:turn|switch) off (?:the )?{_WAIT}|(?:turn|switch) (?:the )?{_WAIT} off"
                       r"|stop making (?:the )?upstairs wait)$", re.I)
_WAIT_SET = re.compile(rf"^(?:(?:set|make) )?(?:the )?{_WAIT} (?:to |at )?(\d{{2,3}})(?: ?ms| milliseconds)?$", re.I)


def levels_said(r: dict[str, Any]) -> str:
    """What the level check found, in a breath or two."""
    if not r.get("ok"):
        return f"I couldn't check the levels ({r.get('why') or 'no clear reading'}); nothing changed."
    speakers = r.get("speakers") or {}
    parts = []
    for key, v in speakers.items():
        if not v.get("heard"):
            continue
        change = float(v["gain_db"]) - float(v["old_gain_db"])
        parts.append(f"{spoken(key)} is already level with the desk speaker" if not change else
                     f"{spoken(key)} was {abs(float(v['diff_db'])):.0f} dB {'quieter' if v['diff_db'] > 0 else 'louder'} "
                     f"than the desk speaker, so I turned it {'up' if change > 0 else 'down'} {abs(change):.0f} dB")
    text = "Checked the levels. " + (_join(parts)[0].upper() + _join(parts)[1:] + "." if parts else
                                     "I couldn't compare any other speaker with the desk speaker.")
    unheard = [f"{spoken(k)} ({v.get('why')})" for k, v in speakers.items() if not v.get("heard")]
    return text + (f" I couldn't check {_join(unheard)}." if unheard else "")


class Surround:
    """The switch and the relay's lifecycle, inside Basil."""

    _resume: asyncio.Task[Any] | None = None  # bringing the relay back after a restart (start())

    def __init__(self, db: Any, data_dir: Path | str | None = None, python: str | None = None, spawn: Any = None,
                 cwd: Path | str | None = None, time_fn: Callable[[], float] = time.time,
                 platform: str = sys.platform, sleep: Any = None) -> None:
        self.db = db
        self.data_dir = Path(data_dir) if data_dir else None
        self.python = python or _python()
        self.cwd = Path(cwd) if cwd else Path(__file__).resolve().parents[1]
        self._spawn_fn = spawn or _spawn
        self._time = time_fn
        self._sleep = sleep or asyncio.sleep  # the pause before bringing a crashed relay back
        self.platform = platform
        self.state: dict[str, Any] = {}     # the relay's last status
        self.error = ""
        self._proc: Any = None
        self._reader: asyncio.Task[Any] | None = None
        self._started = asyncio.Event()
        self._measured: asyncio.Future[Any] | None = None
        self._lock = asyncio.Lock()
        self._stopping = False
        self._deaths: list[float] = []
        self._quitting = False           # Basil is stopping: nothing relaunches
        self.notify: Any = None          # async (text) -> None: says once that the speakers couldn't be brought back
        # the tablet station downstairs (basil/surround_tablet.py): the relay's feed, and Basil's view of the station
        self.tablets = TabletLink(time_fn)
        self.feed_secret = ""            # fresh on every launch: only this Basil can open that relay's feed
        self.feed_port: int | None = None
        self._quiet = False              # the relay is up only to line up or check levels, not to play
        self.focus_music: Any = None     # async () -> str: focus music for homework mode (set by the app)
        self._change = asyncio.Event()   # pulsed whenever the tablet's stream should look again (on, off, a trim)

    # ------------------------------------------------------------------ settings
    @property
    def available(self) -> bool:
        return self.platform.startswith("win")

    @property
    def on(self) -> bool:
        return (self.db.get_setting(ON_KEY, "") or "") == "1"

    def _set_on(self, on: bool) -> None:
        self.db.set_setting(ON_KEY, "1" if on else "")

    def _json(self, key: str) -> dict[str, Any]:
        try:
            v = json.loads(self.db.get_setting(key, "") or "{}")
            return v if isinstance(v, dict) else {}
        except ValueError:
            return {}

    def tune(self) -> dict[str, Any]:
        return self._json(TUNE_KEY)

    def lag(self) -> dict[str, Any]:
        lag = self._json(LAG_KEY)
        return {"ms": float(lag.get("ms", DEFAULT_LAG_MS)), "measured_at": lag.get("measured_at")}

    def config(self, quiet: bool = False) -> dict[str, Any]:
        config = {"source": SOURCE, "source_lag_ms": self.lag()["ms"], "tune": self.tune(),
                  "engine": self._json(ENGINE_KEY), "fade_in_s": 1.5, "follow_volume": True, "calibrate": True,
                  "marker_db": -80}
        if quiet:  # only here to line the desk speakers up: nothing for the tablet
            return config | {"quiet": True}
        wait = self.wait()
        if wait["on"]:
            config |= {"source": WAIT_SOURCE, "source_lag_ms": config["source_lag_ms"] + wait["ms"],
                       "wait_ms": wait["ms"], "volume_from": SOURCE, "source_gain_db": WAIT_GAIN_DB}
        return config | {"tablet": {"secret": self.feed_secret}}

    def wait(self) -> dict[str, Any]:
        w = self._json(WAIT_KEY)
        return {"on": bool(w.get("on")), "ms": float(w.get("ms", WAIT_DEFAULT_MS))}

    async def set_wait(self, source: str = "voice", on: bool | None = None, ms: float | None = None) -> dict[str, Any]:
        """Upstairs wait on or off, and how long. Windows' own setting (the music app's output) is the user's to change."""
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user changes the upstairs wait."}
        was = self.wait()
        now = {"on": was["on"] if on is None else bool(on),
               "ms": was["ms"] if ms is None else max(WAIT_RANGE_MS[0], min(WAIT_RANGE_MS[1], float(ms)))}
        self.db.set_setting(WAIT_KEY, json.dumps(now))
        if now["on"] != was["on"]:
            if self.running:  # another sound to listen to: the relay starts again
                async with self._lock:
                    await self._halt()
                    started = await self._launch()
                if not started and now["on"]:
                    self.db.set_setting(WAIT_KEY, json.dumps(was))
                    return {"ok": False, "said": f"I couldn't start the upstairs wait: {self._why()}. Leave Spotify's "
                                                 "output on Default."}
        elif now["on"]:
            await self._send({"cmd": "wait", "ms": now["ms"]})
            return {"ok": True, "said": f"Upstairs now waits {now['ms']:.0f} milliseconds."}
        if not now["on"]:
            if was["on"]:
                return {"ok": True, "said": "Upstairs wait is off. Set Spotify's output back to Default in Windows' "
                                            "volume mixer, or it stays silent."}
            return {"ok": True, "said": f"Upstairs wait is off; it's set to {now['ms']:.0f} milliseconds."}
        return {"ok": True, "said": f"Upstairs wait is on at {now['ms']:.0f} milliseconds. Now set Spotify's output to "
                                    "the laptop speakers in Windows' volume mixer, and keep them muted."
                                    + ("" if self.running else " Surround is off, so say surround on too.")}

    @property
    def running(self) -> bool:
        return self._proc is not None and getattr(self._proc, "returncode", None) is None

    # ------------------------------------------------------------------ the tablet station
    @property
    def change_event(self) -> asyncio.Event:
        """What the tablet's stream waits on between heartbeats: set once whenever something it cares about changed."""
        return self._change

    def _pulse(self) -> None:
        ev, self._change = self._change, asyncio.Event()
        ev.set()

    def _outputs(self) -> list[dict[str, Any]]:
        """Every speaker surround is playing on: the relay's on this PC, and the tablet's desk mic while its stream runs."""
        local = [o for o in self.state.get("outputs") or [] if o.get("key") != TABLET_KEY]
        return local + (self.tablets.outputs(self.tune()) if self.running else [])

    async def _await_tablet(self, seconds: float) -> None:
        """Just after "surround on": a station that's been reporting in joins within a moment; wait for it, so what
        Basil says names it."""
        if not self.tablets.seen_recently(TABLET_KEY) or (self.tune().get(TABLET_KEY) or {}).get("enabled") is False:
            return
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while not self.tablets.connected(TABLET_KEY) and loop.time() < end:
            await asyncio.sleep(0.1)

    # ------------------------------------------------------------------ the relay process
    async def _launch(self, quiet: bool = False) -> bool:
        """Start the relay and wait for its first report. False (with self.error) if it couldn't hear the main speaker.
        ``quiet``: only to line the speakers up (surround stays off): no speaker plays except the one being timed."""
        self._started = asyncio.Event()
        self.state, self.error = {}, ""
        self.feed_port, self.feed_secret = None, secrets.token_urlsafe(24)
        log_path = (self.data_dir / "surround.log") if self.data_dir else None
        try:
            self._proc = await self._spawn_fn([self.python, "-m", "basil.surround_relay"], str(self.cwd), log_path)
            self._proc.stdin.write((json.dumps(self.config(quiet)) + "\n").encode())
            await self._proc.stdin.drain()
        except Exception as exc:  # noqa: BLE001
            self._proc = None
            self.error = f"couldn't start the relay: {exc}"[:200]
            log.warning("surround: %s", self.error)
            return False
        self._reader = asyncio.get_running_loop().create_task(self._read(self._proc), name="surround-relay")
        try:
            await asyncio.wait_for(self._started.wait(), START_WAIT_S)
        except asyncio.TimeoutError:
            self.error = "the relay didn't report back"
            await self._halt()
            return False
        if not self.state.get("source_ok"):
            self.error = self.state.get("error") or "couldn't hear the desk speaker"
            await self._halt()
            return False
        return True

    async def _read(self, proc: Any) -> None:
        try:
            while True:
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), SILENT_S)
                except asyncio.TimeoutError:  # alive but saying nothing: end it, and _ended brings it back
                    log.warning("surround: the relay has said nothing for %.0f s; ending it", SILENT_S)
                    proc.kill()
                    break
                if not line:
                    break
                try:
                    event = json.loads(line.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                self._on_event(event)
        except asyncio.CancelledError:
            raise  # Basil is shutting down: nothing to wait for or bring back
        except Exception:  # noqa: BLE001
            log.debug("surround: reading the relay failed", exc_info=True)
        await self._ended(proc)

    def _on_event(self, event: dict[str, Any]) -> None:
        kind = event.get("event")
        if kind in ("started", "status"):
            self.state = event
            if kind == "started":
                self._started.set()
        elif kind == "tablet_feed":  # the relay's feed is up: the tablet's stream (if it's waiting) joins now
            try:
                self.feed_port = int(event.get("port") or 0) or None
            except (TypeError, ValueError):
                self.feed_port = None
            self._pulse()
        elif kind == "output" and event.get("state") == "open" and event.get("calibrated"):
            engine = self._json(ENGINE_KEY)
            engine[str(event.get("key"))] = float(event.get("engine_ms") or 0.0)
            self.db.set_setting(ENGINE_KEY, json.dumps(engine))
        elif kind == "measured":
            if event.get("ok") and event.get("lag_ms"):
                self.db.set_setting(LAG_KEY, json.dumps({"ms": float(event["lag_ms"]),
                                                         "measured_at": self._time()}))
            if self._measured is not None and not self._measured.done():
                self._measured.set_result(event)
        elif kind == "lined_up":
            if event.get("ok") and event.get("lag_ms"):
                before = {"lag": self.db.get_setting(LAG_KEY, "") or "", "trims": {}}
                self.db.set_setting(LAG_KEY, json.dumps({"ms": float(event["lag_ms"]), "measured_at": self._time()}))
                tune = self.tune()
                for key, r in (event.get("speakers") or {}).items():
                    if r.get("heard") and r.get("delay_ms") is not None:
                        before["trims"][str(key)] = (tune.get(str(key)) or {}).get("delay_ms")
                        tune.setdefault(str(key), {})["delay_ms"] = float(r["delay_ms"])
                self.db.set_setting(TIMING_UNDO_KEY, json.dumps(before))
                self.db.set_setting(TUNE_KEY, json.dumps(tune))
            if self._measured is not None and not self._measured.done():
                self._measured.set_result(event)
        elif kind == "levelled":
            tune, undo = self.tune(), {}
            for key, v in (event.get("speakers") or {}).items():
                if v.get("heard") and v.get("gain_db") != v.get("old_gain_db"):
                    t = tune.setdefault(str(key), {})
                    undo[str(key)] = {"trim": t.get("gain_db"), "gain_db": v["old_gain_db"]}
                    t["gain_db"] = float(v["gain_db"])
            if undo:
                self.db.set_setting(UNDO_KEY, json.dumps(undo))
                self.db.set_setting(TUNE_KEY, json.dumps(tune))
            if self._measured is not None and not self._measured.done():
                self._measured.set_result(event)
        elif kind == "stopped":
            self.state = {**self.state, "stopped": True}

    async def _ended(self, proc: Any) -> None:
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except Exception:  # noqa: BLE001 - its output ended; whether it has exited yet doesn't change what's next
            pass
        if proc is not self._proc:
            return
        self._proc = None
        self.feed_port = None  # its feed went with it
        self._pulse()
        if self._stopping or not self.on:
            return
        now = self._time()  # it died while surround is on: bring it back, a few times at most
        self._deaths = [t for t in self._deaths if now - t < 600] + [now]
        if len(self._deaths) > RESTARTS:
            self.error = "the relay kept stopping, so I've left it off; say \"surround sound on\" to try again"
            log.warning("surround: %s", self.error)
            await self._give_up()
            return
        log.warning("surround: the relay stopped (exit %s); starting it again", getattr(proc, "returncode", "?"))
        for pause in RETRY_PAUSES_S:
            await self._sleep(pause)
            async with self._lock:  # "surround off", "surround on" or Basil stopping during the pause ends this
                if not self.on or self._proc is not None or self._quitting or await self._launch():
                    return
            if self._why() == NO_SOURCE:  # switched off or out of range: on_bluetooth brings surround back
                return
        await self._give_up()

    async def _give_up(self) -> None:
        if self.notify is None:
            return
        try:
            await self.notify("Surround stopped and I couldn't bring it back, so the other speakers are silent. "
                              'Say "surround sound on" to try again.')
        except Exception:  # noqa: BLE001 - telling the user must never take the relay's reader down
            log.warning("surround: couldn't say it stopped", exc_info=True)

    async def _send(self, cmd: dict[str, Any]) -> bool:
        if not self.running:
            return False
        try:
            self._proc.stdin.write((json.dumps(cmd) + "\n").encode())
            await self._proc.stdin.drain()
            return True
        except Exception:  # noqa: BLE001
            return False

    async def _halt(self, wait_s: float = 3.0) -> None:
        """Stop the relay: it fades every speaker out (0.3 s) and ends; a stuck one is ended."""
        proc, self._proc = self._proc, None
        if proc is None:
            return
        self._stopping = True
        try:
            try:
                proc.stdin.write(b'{"cmd": "stop"}\n')
                await proc.stdin.drain()
                proc.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                await asyncio.wait_for(proc.wait(), wait_s)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            if self._reader is not None:
                await asyncio.gather(self._reader, return_exceptions=True)
                self._reader = None
        finally:
            self._stopping = False
            self.feed_port = None  # the tablet's stream lets go and waits for the next "surround on"
            self._pulse()

    # ------------------------------------------------------------------ what the user asks for
    async def turn_on(self, source: str = "voice") -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user turns surround sound on or off."}
        if not self.available:
            return {"ok": False, "said": "Surround sound runs on the Windows PC."}
        async with self._lock:
            self._deaths = []
            if self.running:
                self._set_on(True)
                if self._quiet:  # said during a line-up: it starts for real when that's done (it used to be dropped)
                    return {"ok": True, "said": "Surround comes on as soon as I've finished with the speakers."}
                return {"ok": True, "said": "Surround's already on" + self._joined()}
            ok = await self._launch()
            if not ok:
                self._set_on(False)
                return {"ok": False, "said": f"I couldn't start surround sound: {self._why()}."}
            self._set_on(True)
            await self._await_tablet(2.5)  # the station downstairs joins within a moment
            return {"ok": True, "said": "Surround's on" + self._joined()}

    async def turn_off(self, source: str = "voice") -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user turns surround sound on or off."}
        async with self._lock:
            was = self.on or self.running
            self._set_on(False)
            self.db.set_setting(GAMING_KEY, "")  # "surround off" ends gaming mode: nothing stale to put back later
            await self._halt()
            self.state = {}
        if self.wait()["on"]:
            return {"ok": True, "said": "Surround's off. The upstairs wait is still on, so set Spotify's output back to "
                                        "Default in Windows' volume mixer or it stays silent."}
        return {"ok": True, "said": "Surround's off: the music's back on the desk speaker alone." if was
                else "Surround's already off: the music plays on the desk speaker."}

    async def homework(self, on: bool, source: str = "voice") -> dict[str, Any]:
        """"Homework mode": the same desk
        surround as gaming mode, plus focus music. Off puts the speakers back; the music is left as it is."""
        result = await self.gaming(on, source, "Homework mode")
        if on and result["ok"] and self.focus_music is not None:
            try:
                result["said"] += " " + str(await self.focus_music())
            except Exception as exc:  # noqa: BLE001 - the speakers are on either way
                result["said"] += f" I couldn't start the music: {exc}"
        return result

    async def gaming(self, on: bool, source: str = "voice", mode: str = "Gaming mode") -> dict[str, Any]:
        """"Gaming mode": surround at
the desk while the user plays. The speakerphone stays out until its delay is
        measured, and downstairs stays out too. Off puts back how things were."""
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": f"Only the user switches {mode.lower()}."}
        saved = self._json(GAMING_KEY)
        if on:
            if not saved:
                tune = self.tune()
                before = {"on": self.on, "desk mic": bool((tune.get("desk mic") or {}).get("enabled", False)),
                          TABLET_KEY: bool((tune.get(TABLET_KEY) or {}).get("enabled", True))}
                self.db.set_setting(GAMING_KEY, json.dumps(before))
            for key in ("desk mic", TABLET_KEY):
                await self.set_trim(key, source, enabled=False)
            result = await self.turn_on(source)
            if not result["ok"]:
                await self.gaming(False, source, mode)
                return result
            return {"ok": True, "said": f"{mode} on. " + result["said"]}
        if not saved:
            return {"ok": True, "said": f"{mode} isn't on."}
        for key, was in saved.items():
            if key != "on":
                await self.set_trim(key, source, enabled=bool(was))
        self.db.set_setting(GAMING_KEY, "")
        if saved.get("on"):
            return {"ok": True, "said": f"{mode} off. Surround stays on, as it was before."}
        await self.turn_off(source)
        return {"ok": True, "said": f"{mode} off: the music's back on the desk speaker alone."}

    async def set_trim(self, key: str, source: str = "chat", gain_db: float | None = None,
                       delay_ms: float | None = None, enabled: bool | None = None,
                       hifi: bool | None = None) -> dict[str, Any]:
        """The user's trim for one speaker: its level (dB), a delay (ms, + later), or leaving it out. Kept and applied now."""
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user changes the surround speakers."}
        phrase = key.lower().strip().removeprefix("the ")
        key = (_WORDS.get(phrase) or _WORDS.get(phrase.split()[0], key.lower())) if phrase else ""
        if not key or key == "desk speaker":
            return {"ok": False, "said": "Name one of the other speakers: the laptop speakers, the LG monitor, the desk mic "
                                         "or the tablet's desk mic downstairs."}
        tune = self.tune()
        t = tune.setdefault(key, {})
        cmd: dict[str, Any] = {"cmd": "tune", "key": key}
        if gain_db is not None:
            top = BOOST_MAX_DB if key == TABLET_KEY else 6.0  # the tablet's is a limited boost, so it can go further
            t["gain_db"] = cmd["gain_db"] = max(-40.0, min(top, float(gain_db)))
        if delay_ms is not None:
            t["delay_ms"] = cmd["delay_ms"] = max(-150.0, min(300.0, float(delay_ms)))
        if enabled is not None:
            t["enabled"] = cmd["enabled"] = bool(enabled)
        if hifi is not None:
            if key != TABLET_KEY:
                return {"ok": False, "said": "Hi-fi is only for the tablet's desk mic downstairs."}
            t["hifi"] = cmd["hifi"] = bool(hifi)
        self.db.set_setting(TUNE_KEY, json.dumps(tune))
        await self._send(cmd)
        if key == TABLET_KEY:
            self._pulse()
        return {"ok": True, "said": f"Done: {spoken(key)} " + ", ".join(
            ([f"at {t['gain_db']:+.0f} dB"] if "gain_db" in t else [])
            + ([f"{t['delay_ms']:+.0f} ms"] if t.get("delay_ms") else [])
            + ([("in" if t["enabled"] else "left out")] if "enabled" in t else [])
            + (["in hi-fi while music plays (it won't hear Hey Basil then)" if t["hifi"] else "on the call link"]
               if "hifi" in t else [])) + "."}

    async def set_lag(self, ms: float, source: str = "chat") -> dict[str, Any]:
        """The user's own figure for the main speaker's Bluetooth delay (ms)."""
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user changes the surround timing."}
        ms = max(0.0, min(600.0, float(ms)))
        self.db.set_setting(LAG_KEY, json.dumps({"ms": ms, "measured_at": None}))
        await self._send({"cmd": "lag", "ms": ms})
        return {"ok": True, "said": f"Lined up to the desk speaker at {ms:.0f} ms."}

    async def line_up(self, source: str = "voice", seconds: float = MEASURE_S,
                      speaker_seconds: float = SPEAKER_S) -> dict[str, Any]:
        """Line every speaker up by ear from what's playing (no test tone): the desk speakers go quiet while the
        laptop's mics time the main speaker, then each one that can be heard plays alone for a few seconds, early and
        softer, to time its own delay. The mic's own delay cancels out, the trims are kept, and it works with surround
        off too: the relay runs just for this, quietly, then stops."""
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user asks me to line up the speakers."}
        if not self.available:
            return {"ok": False, "said": "Surround sound runs on the Windows PC."}
        if self.wait()["on"]:
            return {"ok": False, "said": "Turn the upstairs wait off first: lining up needs the desk speaker as the source."}
        just_for_this = False
        if not self.running:
            async with self._lock:
                if not self.running:
                    if not await self._launch(quiet=True):
                        return {"ok": False, "said": f"I couldn't line up the speakers: {self._why()}."}
                    just_for_this = self._quiet = True
        try:
            if not self.state.get("playing"):
                return {"ok": False, "said": "Play something on the desk speaker first: I line the speakers up by ear from "
                                             "what's playing."}
            heard = [o for o in self.state.get("outputs") or [] if not o.get("muted")]
            self._measured = asyncio.get_running_loop().create_future()
            await self._send({"cmd": "lineup", "mic": "desk mic", "seconds": seconds, "speaker_seconds": speaker_seconds})
            wait = max(seconds, 8.0) + 1.0 + len(heard) * (max(speaker_seconds, 3.0) + 1.5) + 8.0
            try:
                r = await asyncio.wait_for(self._measured, wait)
            except asyncio.TimeoutError:
                return {"ok": False, "said": "I didn't get a reading in time; the timing stays as it was."}
            finally:
                self._measured = None
            return {"ok": bool(r.get("ok")), "said": lineup_said(r, self.lag()["ms"]), "result": r}
        finally:
            if just_for_this:
                await self._end_quiet()

    measure = line_up  # the older name

    async def _end_quiet(self) -> None:
        """Stop the relay that ran only to measure; with the switch on by now, start the one that plays."""
        async with self._lock:
            self._quiet = False
            await self._halt()
            self.state = {}
            if self.on and not await self._launch():
                log.warning("surround: couldn't start after measuring: %s", self.error)

    async def check_levels(self, source: str = "voice") -> dict[str, Any]:
        """A soft 2-second check through each speaker the desk mic can hear, then trims that bring the others to the main speaker's level (kept, with an undo). Not over music."""
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user asks me to check the speaker levels."}
        if not self.available:
            return {"ok": False, "said": "Surround sound runs on the Windows PC."}
        if self.wait()["on"]:
            return {"ok": False, "said": "Turn the upstairs wait off first: the level check needs the desk speaker as the source."}
        just_for_this = False
        if not self.running:
            async with self._lock:
                if not self.running:
                    if not await self._launch(quiet=True):
                        return {"ok": False, "said": f"I couldn't check the levels: {self._why()}."}
                    just_for_this = self._quiet = True
        try:
            if self.state.get("playing"):
                return {"ok": False, "said": "Pause the music first: I check the levels with a soft test sound."}
            self._measured = asyncio.get_running_loop().create_future()
            await self._send({"cmd": "levels"})
            try:
                r = await asyncio.wait_for(self._measured, 12.0 + 3.0 * len(self.state.get("outputs") or []))
            except asyncio.TimeoutError:
                return {"ok": False, "said": "I didn't get a reading in time; the levels stay as they were."}
            finally:
                self._measured = None
            return {"ok": bool(r.get("ok")), "said": levels_said(r), "result": r}
        finally:
            if just_for_this:
                await self._end_quiet()

    async def set_timing(self, delay_ms: float, source: str = "chat") -> dict[str, Any]:
        """The tablet's delay as measured (ms against the main speaker, + later), kept with the one before it for an undo."""
        before = (self.tune().get(TABLET_KEY) or {}).get("delay_ms")
        r = await self.set_trim(TABLET_KEY, source, delay_ms=delay_ms)
        if r.get("ok"):
            self.db.set_setting(TIMING_UNDO_KEY, json.dumps({"trims": {TABLET_KEY: before}}))
        return r

    async def undo_timing(self, source: str = "voice") -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user changes the surround timing."}
        undo = self._json(TIMING_UNDO_KEY)
        if "trims" not in undo:
            return {"ok": False, "said": "There's no timing change to undo."}
        tune = self.tune()
        for key, was in undo["trims"].items():
            t = tune.setdefault(key, {})
            if was is None:
                t.pop("delay_ms", None)
            else:
                t["delay_ms"] = was
            now = None if key == TABLET_KEY and was is None else float(was or 0.0)
            await self._send({"cmd": "tune", "key": key, "delay_ms": now})
        self.db.set_setting(TUNE_KEY, json.dumps(tune))
        if "lag" in undo:
            self.db.set_setting(LAG_KEY, undo["lag"])
            await self._send({"cmd": "lag", "ms": self.lag()["ms"]})
        self.db.set_setting(TIMING_UNDO_KEY, "")
        return {"ok": True, "said": "The speaker timing is back as it was."}

    async def undo_levels(self, source: str = "voice") -> dict[str, Any]:
        """Puts the speakers back where they were before the last level check."""
        if source not in PERSON_SOURCES:
            return {"ok": False, "said": "Only the user changes the surround speakers."}
        undo = self._json(UNDO_KEY)
        if not undo:
            return {"ok": False, "said": "There's no level check to undo."}
        tune = self.tune()
        for key, was in undo.items():
            t = tune.setdefault(key, {})
            if was.get("trim") is None:
                t.pop("gain_db", None)
            else:
                t["gain_db"] = was["trim"]
            await self._send({"cmd": "tune", "key": key, "gain_db": was["gain_db"]})
        self.db.set_setting(TUNE_KEY, json.dumps(tune))
        self.db.set_setting(UNDO_KEY, "")
        return {"ok": True, "said": "The speaker levels are back as they were."}

    # ------------------------------------------------------------------ what Basil says about it
    def _why(self) -> str:
        err = (self.error or "").lower()
        if ("edifier" in err or "desk speaker" in err) and ("no a speaker" in err or "not connected" in err or "has no" in err or "can't hear" in err):
            return NO_SOURCE
        return self.error or "the relay didn't start"

    def _joined(self) -> str:
        """The line after "Surround's on": a colon before what plays where, a comma before a "but"."""
        line = self._line()
        return (", " if line.startswith("but ") else ": ") + line

    def _line(self) -> str:
        """What's playing where, in one breath: "the main speaker with the speakerphone and the laptop speakers, lined up"."""
        outs = self._outputs()
        heard = [o for o in outs if not o.get("muted")]
        muted = [spoken(o.get("key", ""), o.get("name", "")) for o in outs if o.get("muted")]
        names = [spoken(o.get("key", ""), o.get("name", "")) for o in heard]
        wait = self.wait()
        if wait["on"]:
            return (f"upstairs waiting {wait['ms']:.0f} milliseconds, on {_join(names)}." if names
                    else "upstairs waiting, but no speaker is playing yet.")
        if not outs:
            return "but the desk speaker is the only speaker I can reach right now."
        many = len(muted) > 1 or bool(muted and muted[0].endswith("speakers"))  # "the laptop speakers are"
        if not names:  # every other speaker is muted in Windows: say so rather than claim surround
            return f"but {_join(muted)} {'are' if many else 'is'} muted in Windows, so for now it's the desk speaker alone."
        text = f"the desk speaker with {_join(names)}, lined up together."
        if muted:
            text += (f" {_join(muted)[0].upper()}{_join(muted)[1:]} {'are' if many else 'is'} muted in Windows, so "
                     f"{'they stay' if many else 'it stays'} quiet until unmuted.")
        # downstairs is another room: up to ~50 ms late passes unnoticed there (the desk speakers get 10)
        behind = [spoken(o.get("key", ""), o.get("name", "")) for o in heard
                  if float(o.get("behind_ms") or 0) > (50 if o.get("network") else 10)]
        if behind:
            text += f" {_join(behind).capitalize()} can't quite catch up with the desk speaker."
        if not self.state.get("playing"):
            text += " Nothing's playing on the desk speaker yet; whatever does will play everywhere."
        return text

    def status(self) -> dict[str, Any]:
        lag = self.lag()
        return {"available": self.available, "on": self.on, "running": self.running, "error": self.error,
                "lag_ms": lag["ms"], "lag_measured_at": lag["measured_at"], "tune": self.tune(),
                "playing": bool(self.state.get("playing")), "source": self.state.get("source", ""),
                "outputs": self._outputs(), "gone": self.state.get("gone") or {}, "tablet": self.tablets.status()}

    def card(self) -> dict[str, Any]:
        """The HUD's Surround tile: the switch, the speakers playing and how far out each one is."""
        lag = self.lag()
        speakers = [{"key": o.get("key"), "name": o.get("name"), "muted": bool(o.get("muted")),
                     "off_ms": o.get("off_ms"), "behind_ms": o.get("behind_ms")}
                    for o in (self._outputs() if self.running else [])]
        return {"available": self.available, "on": self.on, "running": self.running,
                "error": self._why() if self.error else "", "lag_ms": lag["ms"],
                "lag_measured_at": lag["measured_at"], "speakers": speakers}

    def summary(self) -> str:
        if not self.on:
            return "Surround's off: music plays on the desk speaker." + (f" Last time: {self._why()}." if self.error else "")
        if not self.running:
            return f"Surround's switched on, but the relay isn't running: {self._why()}."
        lag = self.lag()
        timing = (f" The desk speaker's delay is {lag['ms']:.0f} ms, measured." if lag["measured_at"]
                  else f" The desk speaker's delay is set to {lag['ms']:.0f} ms; ask me to line up the speakers while music plays to measure it.")
        return "Surround's on" + self._joined() + timing

    def systems_line(self) -> dict[str, Any] | None:
        if not self.on and not self.error:
            return None
        if self.on and self.running:
            n = len([o for o in self._outputs() if not o.get("muted")])
            n += 0 if self.wait()["on"] else 1  # with the wait on, the main speaker is already one of the outputs
            return {"key": "surround", "label": "Surround", "value": f"on · {n} speakers", "ok": True}
        return {"key": "surround", "label": "Surround", "value": "off: " + self._why()[:60], "ok": False}

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        """Instant answers (cos/instant.py extras): "surround sound on/off", "is surround on?", "line up the
        speakers". Changing it is the user's alone; asking is open."""
        if not self.available:
            return None
        if _STATUS.match(t):
            return self.summary(), "surround_status"
        if not person:
            return None
        if _WAIT_ON.match(t) or _WAIT_OFF.match(t):
            return (await self.set_wait("voice", on=bool(_WAIT_ON.match(t))))["said"], "surround_wait"
        if m := _WAIT_SET.match(t):
            return (await self.set_wait("voice", ms=float(m.group(1))))["said"], "surround_wait"
        if m := _HOMEWORK.match(t):
            word = next((g.strip().lower() for g in m.groups() if g), "on")
            on = word not in ("off", "stop", "disable", "end", "exit")
            return (await self.homework(on, "voice"))["said"], "surround_homework"
        if _GAMING_ON.match(t) or _GAMING_OFF.match(t):
            return (await self.gaming(bool(_GAMING_ON.match(t)), "voice"))["said"], "surround_gaming"
        if _ON.match(t):
            return (await self.turn_on("voice"))["said"], "surround_on"
        if _OFF.match(t):
            if not (self.on or self.running) and not re.search(r"surround", t, re.I):
                return None  # "just the main speaker" with surround already off: a Spotify request, not ours
            return (await self.turn_off("voice"))["said"], "surround_off"
        if _MEASURE.match(t):
            return (await self.line_up("voice"))["said"], "surround_measure"
        if _LEVELS.match(t):
            return (await self.check_levels("voice"))["said"], "surround_levels"
        if _UNDO_TIMING.match(t):
            return (await self.undo_timing("voice"))["said"], "surround_timing_undo"
        if _UNDO_LEVELS.match(t):
            return (await self.undo_levels("voice"))["said"], "surround_levels_undo"
        return None

    # ------------------------------------------------------------------ Basil starting and stopping
    def start(self) -> None:
        """Basil just started: if surround was on, the relay comes back (in the background)."""
        if not self.available or not self.on:
            return

        async def resume() -> None:
            async with self._lock:
                if self._proc is None and self.on:
                    if await self._launch():
                        log.info("surround: back on with %d speakers", len(self.state.get("outputs") or []))
                    else:
                        log.warning("surround: couldn't resume: %s", self.error)

        self._resume = asyncio.get_running_loop().create_task(resume(), name="surround-resume")

    async def on_bluetooth(self, event: Any) -> None:
        """A ``bluetooth.changed`` event: the main speaker came back on this PC's Bluetooth while surround is switched on but
        not playing (it was off when Basil restarted, and surround stayed silent until the next
        restart or "surround on"). The relay starts again, as after a restart."""
        devices = (getattr(event, "data", None) or {}).get("devices") or []
        back = any(d.get("connected") and SOURCE.lower() in str(d.get("name") or "").lower() for d in devices)
        if not back or not self.available or not self.on or self._proc is not None:
            return
        self._deaths = []  # it stopped for want of the main speaker, not by itself
        log.info("surround: the desk speaker is back on Bluetooth: starting surround again")
        self.start()

    async def stop(self) -> None:
        """Basil is stopping: the relay fades out with him; the switch stays where the user left it."""
        self._quitting = True
        resume, self._resume = self._resume, None
        if resume is not None and not resume.done():  # a relay still starting never starts after Basil stopped
            resume.cancel()
            await asyncio.gather(resume, return_exceptions=True)
        await self._halt(wait_s=2.0)


def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")  # a console python with no window (below): its pipes always work
    return str(exe)


async def _spawn(argv: list[str], cwd: str, log_path: Path | None) -> Any:
    import subprocess

    from . import procpipe
    from .claude_runner import clean_env

    err: Any = subprocess.DEVNULL
    if log_path is not None:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            if log_path.exists() and log_path.stat().st_size > 2_000_000:
                log_path.unlink()
            err = open(log_path, "ab")  # noqa: SIM115 - handed to the child
        except OSError:
            err = subprocess.DEVNULL
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return await procpipe.spawn(argv, cwd=cwd, stderr=err, creationflags=flags, env=clean_env())
    finally:
        if hasattr(err, "close"):
            err.close()


def register_surround_tools(registry: Any, sur: Surround) -> None:
    from .skills.registry import Tool, ToolContext, obj_schema

    async def surround(a: dict[str, Any], c: ToolContext) -> Any:
        action = str(a.get("action") or "status")
        src = str(getattr(c, "source", "") or "")
        if action == "status":
            return sur.status()
        if action == "on":
            return await sur.turn_on(src)
        if action == "off":
            return await sur.turn_off(src)
        if action == "levels":
            return await sur.check_levels(src)
        if action == "undo_levels":
            return await sur.undo_levels(src)
        if action == "line_up":
            return await sur.line_up(src)
        if action == "trim":
            return await sur.set_trim(str(a.get("speaker") or ""), src, a.get("gain_db"), a.get("delay_ms"),
                                      a.get("enabled"), a.get("hifi"))
        if action == "upstairs_wait":
            return await sur.set_wait(src, a.get("enabled"), a.get("delay_ms"))
        if action == "desk_speaker_delay":
            return await sur.set_lag(float(a.get("delay_ms") or DEFAULT_LAG_MS), src)
        return {"ok": False, "said": f"I don't know the surround action {action!r}."}

    registry.register(Tool(
        "surround", "Surround sound on this PC: the desk speaker's sound (Spotify, announcements) also plays on the laptop "
        "speakers and the LG monitor (the desk mic only if the user adds it), and on the tablet station's desk mic downstairs "
        "over the network while the station is connected, lined up in time. Actions: status; on / off (only "
        "when the user asks); line_up "
        "(line every speaker up by ear from what's playing: the desk speaker, then each speaker alone for a few seconds, "
        "early and softer; works with surround off too; the tablet is downstairs, out of the desk mic's reach, so it "
        "follows the desk speaker's delay instead); trim (speaker = desk mic | laptop | monitor | tablet, with gain_db, "
        "delay_ms: + plays it later, or enabled); desk_speaker_delay (delay_ms, the user's own figure). The tablet's gain_db is "
        f"how much louder it plays downstairs: {BOOST_DB:.0f} by default, up to {BOOST_MAX_DB:.0f} for \"louder\". Its "
        f"delay_ms is {HIFI_DELAY_MS:.0f} in hi-fi and {DELAY_MS:.0f} on the call link: + plays it later. Less than that "
        "leaves the app too little in hand (gaps), so if the user says downstairs is late, say the app needs a change for that. "
        "\"Downstairs in hi-fi\" on or off: trim tablet with hifi (full quality; the station can't hear Hey Basil "
        "while music plays). levels: a soft 2 s check through each speaker the desk mic hears, trimming the "
        "others to the desk speaker's level (not over music); undo_levels puts them back. upstairs_wait (enabled, and/or "
        "delay_ms 100-400): the desk speaker plays late so downstairs is in step; the user also sets Spotify's output to the muted "
        "laptop speakers in Windows' volume mixer, and back to Default when it's off.",
        obj_schema({"action": {"type": "string", "enum": ["status", "on", "off", "line_up", "levels", "undo_levels", "trim", "desk_speaker_delay", "upstairs_wait"]},
                    "speaker": {"type": "string"}, "gain_db": {"type": "number"}, "delay_ms": {"type": "number"},
                    "enabled": {"type": "boolean"}, "hifi": {"type": "boolean"}}, ["action"]),
        surround, category="media"))
