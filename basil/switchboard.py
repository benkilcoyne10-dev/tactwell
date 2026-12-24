"""Basil → Settings: every switch in one place.

Each switch says what it does and where it lives. Server switches are saved in Basil's settings table
(the wit level where it always was; the ones that start from ``.env`` as an override row, because Basil
never writes ``.env``) and take effect at once, without a restart. Screen switches (UI sounds, the
daylight tint, the morning debrief) belong to each phone or tablet and are kept in that screen's
localStorage, so the HUD handles them; they're listed here so the page is one complete list.

Nothing here can unlock, disarm or open anything: the garage switch only sets how long the garage may
stand open before Basil closes it (closing is the safe direction; 0 turns auto-close off).
"""
from __future__ import annotations

from . import paid

import json
import logging
import re
from typing import Any

from .brain.persona import WIT_LEVELS, WIT_SETTING, wit_level
from .voice import speed as voice_speed
from .voice.tts import ElevenLabsTTS, KokoroLocalTTS, KokoroTTS, LineBank

log = logging.getLogger(__name__)
PREFIX = "switch."
AUTONOMY = ("auto", "suggest", "act", "off")
MUSIC_NEAR = ("pc", "tablet", "both", "none")  # which mic is in the main speaker's room (it moved to the kitchen)
# the user names a room; the setting names the mic that shares it (the tablet station is downstairs, the PC mic at the desk)
ROOM_MIC = (("none", ("gym", "garage", "outside", "patio", "porch", "yard", "truck", "car", "phone", "away")),
            ("tablet", ("kitchen", "living", "dining", "downstairs", "family", "tablet", "lounge")),
            ("pc", ("office", "desk", "upstairs", "computer", "pc", "laptop", "study")))


def mic_for_room(room: str) -> str | None:
    """The music_near value for the room the main speaker is in now, or None for a room Basil can't place."""
    said = room.strip().lower().replace("_", " ")
    return next((mic for mic, words in ROOM_MIC if any(w in said for w in words)), None)
BACKUP_VOICES = ("george", "fable", "lewis", "daniel")  # Kokoro's four British male voices, without "bm_"
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# key → (label, kind, what it does, where it's saved, extra spec)
SERVER: dict[str, dict[str, Any]] = {
    "wit": {"label": "Wit", "kind": "choice", "choices": list(WIT_LEVELS),
            "what": "How much dry humor Basil allows himself: off is plain, light is one aside at most, "
                    "full lets running jokes back in."},
    "voice_speed": {"label": "Speaking speed", "kind": "number", "min": 0.8, "max": 1.6, "step": 0.1, "unit": "×",
                    "what": "How fast Basil talks, in every voice he has. 1.0 is the voice's own pace; you can also "
                            "say \"talk faster\", \"slow down\" or \"normal speed\"."},
    "backup_voice": {"label": "Backup voice", "kind": "choice", "choices": list(BACKUP_VOICES),
                     "what": "The British male voice on this PC (Kokoro) that speaks when the cloud voice is used up "
                             "or unreachable. No effect if the backup is set to Piper."},
    "night_volume": {"label": "Night voice volume", "kind": "number", "min": 0.1, "max": 1.0, "step": 0.1,
                     "what": "How loud replies play in quiet hours (1.0 is full). Urgent alerts always play "
                             "at full volume."},
    "quiet_hours": {"label": "Quiet hours", "kind": "range",
                    "what": "When non-urgent notices wait and Basil's voice goes soft and short. Urgent "
                            "alerts still come through."},
    "autonomy": {"label": "Autonomy", "kind": "choice", "choices": list(AUTONOMY),
                 "what": "What Basil does about a house problem on his own: suggest tells you, act does the "
                         "safe fix (close, lock, light) and reports, off stays quiet. Auto acts in the "
                         "simulator and only suggests with real hardware. Unlocking or opening always "
                         "waits for your yes."},
    "garage_auto_close": {"label": "Garage auto-close", "kind": "number", "min": 0, "max": 240, "step": 5,
                          "unit": "min",
                          "what": "Minutes the garage may stand open before Basil closes it. 0 turns "
                                  "auto-close off. Basil never opens it on his own."},
    "door_open_alert": {"label": "Door left open", "kind": "number", "min": 0, "max": 120, "step": 5, "unit": "min",
                        "what": "Minutes a door with a sensor may stand open before Basil says so. 0 turns it off. "
                                "The gym's door waits while someone is moving in there."},
    "sensor_lights": {"label": "Sensor lights", "kind": "choice", "choices": ["on", "off"],
                      "what": "After dark, walking past a motion sensor or opening the front door turns that room's "
                              "light on. Basil never turns a light off this way."},
    "leave_arrive": {"label": "Leaving and arriving", "kind": "choice", "choices": ["on", "off"],
                     "what": "When your phone reads away, the lights and plugs listed for it go off, and you get one "
                             "private push if a door reads open. Coming home after dark turns the ones listed for "
                             "that on. Locks, the garage, the alarm and cameras are never touched."},
    "glow": {"label": "Light level", "kind": "number", "min": 5, "max": 100, "step": 5, "unit": "%",
             "what": "How bright a light comes on when nobody names a level: the soft warm glow."},
    "music_near": {"label": "Music speaker's room", "kind": "choice", "choices": list(MUSIC_NEAR),
                   "what": "Which mic shares a room with your music speaker: pc is this computer's mic, tablet the "
                           "station's. Talking to Basil there turns the music down while he listens "
                           "and answers; at the other mics it plays on. What Basil says with nobody asking comes out "
                           "of that speaker itself, so the song always dips for that."},
    "morning_mix": {"label": "Morning mix", "kind": "choice", "choices": ["on", "off"],
                    "what": "Each morning, when Basil finishes the spoken briefing, your Spotify Morning Mix starts on "
                            "your music speaker. Skipped when music is already playing anywhere (your phone, say), "
                            "in quiet hours, and when that speaker isn't on this PC's Bluetooth."},
    "request_stats": {"label": "Request measurement", "kind": "choice", "choices": ["off", "on"],
                      "what": "Counts how requests go, per day and kind: worked, failed or unknown, how fast, and how "
                              "often you corrected one. No words or audio, kept 7 days on this PC. Export or clear it "
                              "in Memory → What I keep."},
    "confirm_device_state": {"label": "Check devices after a command", "kind": "choice", "choices": ["off", "on"],
                             "what": "After Basil switches a light, plug or the thermostat, he reads the device back and "
                                     "says what is true: it worked, it didn't answer, or it is still on. A room with "
                                     "several lamps names the one that failed. Locks, the garage and cameras keep their "
                                     "own confirmations."},
    "spend_cap": {"label": "Daily spend cap", "kind": "number", "min": 0, "max": 100, "step": 0.5,
                  "unit": "USD",
                  "what": "Basil's estimated API spend per day. Past it he stops thinking on his own "
                          "(briefings, staff, scans) until midnight; your own questions still work. "
                          "0 means no cap."},
    "paid_background": {"label": "Paid background jobs", "kind": "choice", "choices": ["off", "on"],
                        "what": ""},  # written by page(), with today's cap in it
    "proactive_low_recovery": {"label": "Low recovery and a packed day", "kind": "choice", "choices": ["off", "on"],
                               "what": "When recovery or sleep is low and today's calendar is packed, offer to scale "
                                       "back today's training or start wind-down lighting early. Off until you turn "
                                       "it on. It only offers; nothing happens until you say yes."},
    "proactive_late_meetings": {"label": "Late meetings near bedtime", "kind": "choice", "choices": ["off", "on"],
                                "what": "When back-to-back meetings run late into the evening near bedtime, offer to "
                                        "shift non-urgent evening tasks to tomorrow and ease the lights into a gentler "
                                        "wind-down. Off until you turn it on. It only offers; nothing happens until "
                                        "you say yes."},
    "proactive_high_strain": {"label": "Heavy training before an early morning", "kind": "choice",
                              "choices": ["off", "on"],
                              "what": "When a heavy workout is logged and tomorrow has an early first calendar event, "
                                      "offer an earlier wind-down lighting cue and a morning buffer reminder. Off until "
                                      "you turn it on. It only offers; nothing happens until you say yes."},
}

DEVICE: list[dict[str, Any]] = [
    {"key": "sounds", "label": "UI sounds", "kind": "bool", "where": "this screen",
     "what": "Short, quiet tones on this screen: a blip when a message goes, a chime when something worked, "
             "a pair for a heads-up. Always silent in quiet hours."},
    {"key": "daylight", "label": "Daylight tint", "kind": "bool", "where": "this screen",
     "what": "Warms the HUD's accent through the day from today's real sunrise and sunset. Off puts back "
             "the plain green."},
    {"key": "debrief", "label": "Morning debrief", "kind": "bool", "where": "this screen",
     "what": "After 5 AM, open the full-screen walkthrough of what Basil built overnight, once per night. "
             "Never on a wall display."},
]


def paid_words(cap: float) -> str:
    limit = (f"They stop for the day at your daily spend cap, now ${cap:.2f}." if cap > 0 else
             "They won't run until you set a daily spend cap above 0.")
    return ("These cost money on your API account. On lets Basil call paid services when nobody asked: a timed "
            f"briefing, check-ins, scans, staff and scheduled reports. {limit} Off, only what you ask for costs "
            "anything.")


def _override(db: Any, key: str) -> Any:
    raw = db.get_setting(PREFIX + key, "") or ""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


class Switchboard:
    """Reads and writes every server switch, and applies each change to the running app."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.db = app.db
        self.cloud_voices: dict[str, str] = {}  # name -> id, filled when Settings is opened

    # ------------------------------------------------------------------ the cloud voice (choices come from the account)
    def _cloud(self) -> ElevenLabsTTS | None:
        backend = getattr(getattr(self.app, "tts", None), "backend", None)
        return backend if isinstance(backend, ElevenLabsTTS) else None

    async def load_cloud_voices(self) -> None:
        cloud = self._cloud()
        if cloud is None or self.cloud_voices:
            return
        try:
            self.cloud_voices = await cloud.voices()
        except Exception as exc:  # noqa: BLE001 - offline or refused: Settings just has no voice row
            log.warning("couldn't list the cloud voices (%s)", type(exc).__name__)

    async def voice_sample(self) -> tuple[bytes, str]:
        """One line in the voice now chosen, for the tap that picked it (never on a speaker)."""
        cloud = self._cloud()
        if cloud is None:
            raise ValueError("there's no cloud voice set up")
        try:
            return await cloud.synthesize("This is how I sound.")
        except Exception as exc:  # noqa: BLE001 - offline or out of credits: say so, keep the choice
            log.warning("no voice sample (%s)", type(exc).__name__)
            raise ValueError("saved, but the sample couldn't be made just now") from None

    def _cloud_row(self) -> dict[str, Any] | None:
        cloud = self._cloud()
        if cloud is None or len(self.cloud_voices) < 2:
            return None
        current = next((n for n, i in self.cloud_voices.items() if i == cloud.voice_id), "")
        what = "Which of your ElevenLabs voices Basil speaks with, from the next sentence on."
        bank = LineBank(getattr(self.app.settings, "voice_lines", "voices/lines"))
        if bank.voice_id and bank.voice_id != cloud.voice_id:
            what += " Your stored lines were recorded in a different voice, so they're off."
        return {"key": "cloud_voice", "label": "Voice", "kind": "choice", "choices": list(self.cloud_voices),
                "what": what, "value": current,
                "where": "Basil's settings table" if _override(self.db, "cloud_voice") else "default (.env) until you change it"}

    def _use_voice(self, voice_id: str) -> None:
        cloud, tts = self._cloud(), getattr(self.app, "tts", None)
        if cloud is None or not voice_id:
            return
        cloud.voice_id = voice_id
        bank = LineBank(getattr(self.app.settings, "voice_lines", "voices/lines"))
        tts.lines = bank if bank.voice_id == voice_id else None  # never a different man answering

    # ------------------------------------------------------------------ reading
    def values(self) -> dict[str, Any]:
        s = self.app.settings
        rules = getattr(self.app, "rules", None)
        return {
            "wit": wit_level(self.db),
            "voice_speed": voice_speed.get(self.db),
            "backup_voice": str(_override(self.db, "backup_voice")
                                or getattr(s, "kokoro_voice", "bm_george")).removeprefix("bm_"),
            "night_volume": round(float(getattr(self.app.voice, "night_volume", 0.4)), 2),
            "quiet_hours": {"start": s.quiet_start, "end": s.quiet_end},
            "autonomy": s.autonomy,
            "garage_auto_close": float(getattr(rules, "garage_auto_close_minutes", 60) or 0),
            "door_open_alert": float(getattr(rules, "door_open_minutes", 10) or 0),
            "sensor_lights": "on" if getattr(getattr(self.app, "motion_lights", None), "enabled", True) else "off",
            "leave_arrive": "on" if getattr(getattr(self.app, "leave_arrive", None), "enabled", True) else "off",
            "glow": float((self._glow() or {}).get("brightness_pct", 100)),
            "music_near": str(getattr(self.app.voice, "music_near", getattr(s, "music_near", "pc")) or "pc"),
            "morning_mix": "off" if _override(self.db, "morning_mix") == "off" else "on",
            "request_stats": "on" if _override(self.db, "request_stats") == "on" else "off",
            "confirm_device_state": "on" if _override(self.db, "confirm_device_state") == "on" else "off",
            "spend_cap": float(getattr(s, "daily_budget_usd", 0) or 0),
            "paid_background": "off" if paid.state(self.db) == "off" else "on",
            **self._proactive_values(),
        }

    def _proactive_values(self) -> dict[str, str]:
        rules = getattr(self.app, "proactive_rules", None)
        if rules is not None:
            return rules.switches()
        from .cos.proactive_rules import PREFIX, RULES
        return {r.switch: ("on" if (self.db.get_setting(PREFIX + r.switch, "off") or "off") == "on" else "off")
                for r in RULES}

    def _glow(self) -> dict[str, Any] | None:
        """The entity map's light_default, where the house adapter reads it. None in the simulator."""
        home_map = getattr(getattr(getattr(self.app, "hardware", None), "home", None), "map", None)
        return home_map.setdefault("light_default", {}) if isinstance(home_map, dict) else None

    def page(self) -> dict[str, Any]:
        vals = self.values()
        server = []
        for key, spec in SERVER.items():
            saved_here = key in ("wit", "voice_speed", "proactive_low_recovery", "proactive_late_meetings",
                                 "proactive_high_strain") or _override(self.db, key) is not None
            row = {"key": key, **spec, "value": vals[key],
                   "where": "Basil's settings table" if saved_here else "default (.env) until you change it"}
            if key == "paid_background":
                row["what"] = paid_words(vals["spend_cap"])
            if key == "autonomy":
                row["effective"] = self.app.settings.effective_autonomy
            server.append(row)
        cloud_row = self._cloud_row()
        if cloud_row:
            server.insert(0, cloud_row)
        return {"server": server, "device": DEVICE}

    # ------------------------------------------------------------------ writing
    def validate(self, key: str, value: Any) -> Any:
        if key not in SERVER:
            raise ValueError(f"no setting called {key!r}")
        spec = SERVER[key]
        if spec["kind"] == "choice":
            v = str(value).strip().lower()
            if v not in spec["choices"]:
                raise ValueError(f"{spec['label']} must be one of {', '.join(spec['choices'])}")
            return v
        if spec["kind"] == "range":
            if not isinstance(value, dict):
                raise ValueError("quiet hours need a start and an end, like 22:00 and 08:00")
            start, end = str(value.get("start", "")).strip(), str(value.get("end", "")).strip()
            if not (_TIME.match(start) and _TIME.match(end)):
                raise ValueError("quiet hours need 24-hour times, like 22:00 and 08:00")
            if start == end:
                raise ValueError("quiet hours can't start and end at the same time")
            return {"start": start, "end": end}
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{spec['label']} must be a number") from None
        if v != v or not spec["min"] <= v <= spec["max"]:  # NaN, or out of range
            raise ValueError(f"{spec['label']} must be between {spec['min']:g} and {spec['max']:g}")
        return round(v, 2)

    def set(self, key: str, value: Any) -> dict[str, Any]:
        if key == "cloud_voice":
            name = str(value).strip().lower()
            if self._cloud() is None or name not in self.cloud_voices:
                raise ValueError("that isn't one of the account's voices")
            self.db.set_setting(PREFIX + key, json.dumps({"name": name, "id": self.cloud_voices[name]}))
            self._use_voice(self.cloud_voices[name])
            return {"key": key, "value": name}
        v = self.validate(key, value)
        if key == "wit":
            self.db.set_setting(WIT_SETTING, v)
        elif key == "paid_background":
            self.db.set_setting(paid.KEY, v)
        elif key == "voice_speed":  # where it always lived (voice.speed), applied to the voice at once
            voice_speed.set_speed(self.db, getattr(self.app, "tts", None), v)
        elif key in ("proactive_low_recovery", "proactive_late_meetings", "proactive_high_strain"):
            from .cos.proactive_rules import PREFIX as PROACTIVE
            from .cos.proactive_rules import RULE_BY_SWITCH
            rules = getattr(self.app, "proactive_rules", None)
            if rules is not None:
                rules.set_enabled(RULE_BY_SWITCH[key].id, v == "on")
            else:
                self.db.set_setting(PROACTIVE + key, v)
        else:
            self.db.set_setting(PREFIX + key, json.dumps(v))
        self._apply(key, v)
        return {"key": key, "value": self.values()[key]}

    def apply_saved(self) -> list[str]:
        """At startup: lay the saved overrides over the .env defaults. Bad rows are skipped, never fatal."""
        applied = []
        voice = _override(self.db, "cloud_voice")
        if isinstance(voice, dict) and self._cloud() is not None:
            self._use_voice(str(voice.get("id", "")))
            applied.append("cloud_voice")
        for key in SERVER:
            if key in ("wit", "voice_speed", "paid_background",
                       "proactive_low_recovery", "proactive_late_meetings", "proactive_high_strain"):
                continue  # these live in their own rows, read where they're used
            saved = _override(self.db, key)
            if saved is None:
                continue
            try:
                self._apply(key, self.validate(key, saved))
                applied.append(key)
            except ValueError:
                continue
        return applied

    def _apply(self, key: str, v: Any) -> None:
        app, s = self.app, self.app.settings
        if key == "backup_voice":
            tts = getattr(app, "tts", None)
            for engine in (getattr(tts, "backend", None), getattr(tts, "fallback", None)):
                if isinstance(engine, (KokoroLocalTTS, KokoroTTS)):
                    engine.voice = f"bm_{v}"
        elif key == "night_volume":
            app.voice.night_volume = float(v)
        elif key == "quiet_hours":
            s.quiet_start, s.quiet_end = v["start"], v["end"]
            for part in (getattr(app, "notifier", None), getattr(app, "station_health", None),
                         getattr(app, "proactive_rules", None)):
                if part is not None:
                    part.quiet_start, part.quiet_end = v["start"], v["end"]
        elif key == "autonomy":
            s.autonomy = v
            if getattr(app, "reactor", None) is not None:
                app.reactor.policy = s.effective_autonomy
            if getattr(app, "presence", None) is not None:  # away mode follows the same switch
                app.presence.autonomy = s.effective_autonomy
            if getattr(app, "ladder", None) is not None:
                app.ladder.reactor_policy = s.effective_autonomy
        elif key == "garage_auto_close":
            if getattr(app, "rules", None) is not None:
                app.rules.garage_auto_close_minutes = float(v)
        elif key == "door_open_alert":
            if getattr(app, "rules", None) is not None:
                app.rules.door_open_minutes = float(v)
        elif key == "sensor_lights":
            if getattr(app, "motion_lights", None) is not None:
                app.motion_lights.enabled = v == "on"
        elif key == "leave_arrive":
            if getattr(app, "leave_arrive", None) is not None:
                app.leave_arrive.enabled = v == "on"
        elif key == "glow":
            if self._glow() is not None:
                self._glow()["brightness_pct"] = int(v)
        elif key == "request_stats":
            if getattr(app, "measure", None) is not None:
                app.measure.forget()
        elif key == "spend_cap":
            s.daily_budget_usd = float(v)
        elif key == "music_near":
            s.music_near = app.voice.music_near = str(v)
        elif key in ("proactive_low_recovery", "proactive_late_meetings", "proactive_high_strain"):
            pass  # saved and applied in set(); the rules read the row on the next tick
