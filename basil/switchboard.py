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
import re
from typing import Any

from .brain.persona import WIT_LEVELS, WIT_SETTING, wit_level
from .voice import speed as voice_speed

PREFIX = "switch."
AUTONOMY = ("auto", "suggest", "act", "off")
MUSIC_NEAR = ("pc", "tablet", "both", "none")  # which mic is in the Edifier's room (Nov 29: it moved to the kitchen)
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# key → (label, kind, what it does, where it's saved, extra spec)
SERVER: dict[str, dict[str, Any]] = {
    "wit": {"label": "Wit", "kind": "choice", "choices": list(WIT_LEVELS),
            "what": "How much dry humor Basil allows himself: off is plain, light is one aside at most, "
                    "full lets running jokes back in."},
    "voice_speed": {"label": "Speaking speed", "kind": "number", "min": 0.8, "max": 1.6, "step": 0.1, "unit": "×",
                    "what": "How fast Basil talks, in every voice he has. 1.0 is the voice's own pace; you can also "
                            "say \"talk faster\", \"slow down\" or \"normal speed\"."},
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
    "music_near": {"label": "Music speaker's room", "kind": "choice", "choices": list(MUSIC_NEAR),
                   "what": "Which mic shares a room with your music speaker: pc is this computer's mic, tablet the "
                           "station's. Talking to Basil there turns the music down while he listens "
                           "and answers; at the other mics it plays on. What Basil says with nobody asking comes out "
                           "of that speaker itself, so the song always dips for that."},
    "spend_cap": {"label": "Daily spend cap", "kind": "number", "min": 0, "max": 100, "step": 0.5,
                  "unit": "USD",
                  "what": "Basil's estimated API spend per day. Past it he stops thinking on his own "
                          "(briefings, staff, scans) until midnight; your own questions still work. "
                          "0 means no cap."},
    "paid_background": {"label": "Paid background jobs", "kind": "choice", "choices": ["off", "on"],
                        "what": ""},  # written by page(), with today's cap in it
}

DEVICE: list[dict[str, Any]] = [
    {"key": "sounds", "label": "UI sounds", "kind": "bool", "where": "this screen",
     "what": "Short, quiet tones on this screen: a blip when a message goes, a chime when something worked, "
             "a pair for a heads-up. Always silent in quiet hours."},
    {"key": "daylight", "label": "Daylight tint", "kind": "bool", "where": "this screen",
     "what": "Warms the HUD's accent through the day from today's real sunrise and sunset. Off puts back "
             "the plain basil green."},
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

    # ------------------------------------------------------------------ reading
    def values(self) -> dict[str, Any]:
        s = self.app.settings
        rules = getattr(self.app, "rules", None)
        return {
            "wit": wit_level(self.db),
            "voice_speed": voice_speed.get(self.db),
            "night_volume": round(float(getattr(self.app.voice, "night_volume", 0.4)), 2),
            "quiet_hours": {"start": s.quiet_start, "end": s.quiet_end},
            "autonomy": s.autonomy,
            "garage_auto_close": float(getattr(rules, "garage_auto_close_minutes", 60) or 0),
            "music_near": str(getattr(self.app.voice, "music_near", getattr(s, "music_near", "pc")) or "pc"),
            "spend_cap": float(getattr(s, "daily_budget_usd", 0) or 0),
            "paid_background": "off" if paid.state(self.db) == "off" else "on",
        }

    def page(self) -> dict[str, Any]:
        vals = self.values()
        server = []
        for key, spec in SERVER.items():
            row = {"key": key, **spec, "value": vals[key],
                   "where": "Basil's settings table" if key in ("wit", "voice_speed") or _override(self.db, key) is not None
                   else "default (.env) until you change it"}
            if key == "paid_background":
                row["what"] = paid_words(vals["spend_cap"])
            if key == "autonomy":
                row["effective"] = self.app.settings.effective_autonomy
            server.append(row)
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
        v = self.validate(key, value)
        if key == "wit":
            self.db.set_setting(WIT_SETTING, v)
        elif key == "paid_background":
            self.db.set_setting(paid.KEY, v)
        elif key == "voice_speed":  # where it always lived (voice.speed), applied to the voice at once
            voice_speed.set_speed(self.db, getattr(self.app, "tts", None), v)
        else:
            self.db.set_setting(PREFIX + key, json.dumps(v))
        self._apply(key, v)
        return {"key": key, "value": self.values()[key]}

    def apply_saved(self) -> list[str]:
        """At startup: lay the saved overrides over the .env defaults. Bad rows are skipped, never fatal."""
        applied = []
        for key in SERVER:
            if key in ("wit", "voice_speed", "paid_background"):  # these live in their own rows, read where they're used
                continue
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
        if key == "night_volume":
            app.voice.night_volume = float(v)
        elif key == "quiet_hours":
            s.quiet_start, s.quiet_end = v["start"], v["end"]
            for part in (getattr(app, "notifier", None), getattr(app, "station_health", None)):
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
        elif key == "spend_cap":
            s.daily_budget_usd = float(v)
        elif key == "music_near":
            s.music_near = app.voice.music_near = str(v)
