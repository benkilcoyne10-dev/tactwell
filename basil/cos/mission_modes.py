"""Multi-Surface Mission Modes: one reversible mission that coordinates bulbs, the USB speakerphone,
the PC HUD and the phone remote.

OFF until the user turns it on. Entering a mission snapshots the exact prior state of every smart bulb,
the speaker/notification policy, and the active house/HUD/phone mode. Exit, timeout, or Undo restores
that snapshot. Missions only ever call ``set_light`` (and, on restore, ``set_house_mode`` if the mode
itself changed). They never touch locks, alarms, garages, mail, money, or deletes.

Starter missions (duration optional):
* workshop — Deep Build: crisp focus lights, hush non-urgent speakerphone chatter except one 10-minute
  wrap-up cue, focused timer/task HUD, pause/extend/quick-note phone card.
* call_prep — Briefing: bright desk bulb, next-meeting dossier on the HUD, a concise spoken prep line
  on the speakerphone (``hal.Speaker`` / notifier; never the wake-word pipeline).
* decompress — Recovery: warm dim lighting curve, pause work notices on speakerphone and phone,
  light recovery HUD.
* deadline_sprint — high-clarity lights, countdown milestones on HUD and phone, strict filtering.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from ..security import PERSON_SOURCES

log = logging.getLogger(__name__)

ENABLED_KEY = "mission_modes.enabled"
ACTIVE_KEY = "mission_modes.active"
SNAPSHOT_KEY = "mission_modes.snapshot"
CONFIG_KEY = "mission_modes.config"
NOTES_KEY = "mission_modes.notes"
HUD_KEY = "mission_modes.hud"
PHONE_KEY = "mission_modes.phone"

PERSON = PERSON_SOURCES | {"phone"}
MAX_MIN = 240
MIN_MIN = 5
WRAP_UP_MIN = 10
WORK_KINDS = frozenset({
    "email", "inbox", "task", "tasks", "checkin", "heads_up", "headsup", "briefing",
    "calendar", "reminder", "loop", "loops", "package", "scout", "note",
})
DESK_HINTS = ("desk", "office", "study", "work")

STARTERS: dict[str, dict[str, Any]] = {
    "workshop": {
        "id": "workshop", "name": "Workshop", "subtitle": "Deep Build",
        "default_minutes": 50, "hud": "timer_task", "phone": "pause_extend_note",
        "notify": "hush_speaker", "lights": "focus",
        "blurb": "Crisp focus lights, quiet speakerphone, timer on the HUD, remote on the phone.",
    },
    "call_prep": {
        "id": "call_prep", "name": "Call Prep", "subtitle": "Briefing",
        "default_minutes": 15, "hud": "dossier", "phone": "briefing",
        "notify": "normal", "lights": "desk_bright",
        "blurb": "Desk bulb up, next-meeting dossier on the HUD, a short spoken prep line.",
    },
    "decompress": {
        "id": "decompress", "name": "Decompress", "subtitle": "Recovery",
        "default_minutes": 20, "hud": "recovery", "phone": "recovery",
        "notify": "pause_work", "lights": "warm_curve",
        "blurb": "Warm dim lights, work notices paused, a light recovery view.",
    },
    "deadline_sprint": {
        "id": "deadline_sprint", "name": "Deadline Sprint", "subtitle": "Countdown",
        "default_minutes": 25, "hud": "countdown", "phone": "milestones",
        "notify": "strict", "lights": "clarity",
        "blurb": "High-clarity lights, countdown milestones, strict interruption filter.",
    },
}

ALIASES = {
    "workshop": "workshop", "deep build": "workshop", "deep-build": "workshop", "build": "workshop",
    "call prep": "call_prep", "call_prep": "call_prep", "briefing mission": "call_prep",
    "call-prep": "call_prep", "prep": "call_prep",
    "decompress": "decompress", "recovery": "decompress", "recovery mission": "decompress",
    "deadline sprint": "deadline_sprint", "deadline_sprint": "deadline_sprint",
    "sprint": "deadline_sprint", "deadline": "deadline_sprint",
}

_LEAD = r"^(?:(?:hey|ok|okay)\s+)?(?:basil[, ]+)?"
_ENABLE = re.compile(_LEAD + r"(?:enable|turn on|switch on) mission modes?$", re.I)
_DISABLE = re.compile(_LEAD + r"(?:disable|turn off|switch off) mission modes?$", re.I)
_STATUS = re.compile(_LEAD + r"(?:mission modes?(?: status)?|what mission(?: mode)? am i in|"
                     r"is (?:a |the )?mission(?: mode)? (?:on|running)|mission status)$", re.I)
_START = re.compile(
    _LEAD + r"(?:(?:start|begin|enter|run) (?:a |the )?(?:mission(?: mode)? )?"
    r"|(?:mission(?: mode)? )"
    r"|(?:switch to |go to ))"
    r"(?P<name>workshop|deep[- ]build|call[- ]prep|briefing mission|decompress|recovery(?: mission)?|"
    r"deadline[- ]sprint)"
    r"(?: mission| mode)?"
    r"(?: for (?P<n>\d{1,3}|an?|half an) (?P<unit>minutes?|hours?))?$",
    re.I)
_START_NAMED = re.compile(
    _LEAD + r"(?P<name>workshop mode|deep[- ]build|call prep|decompress|deadline sprint)"
    r"(?: for (?P<n>\d{1,3}|an?|half an) (?P<unit>minutes?|hours?))?$",
    re.I)
_EXIT = re.compile(_LEAD + r"(?:end|exit|stop|leave|cancel) (?:the |this |my )?(?:mission(?: mode)?|"
                   r"workshop|call prep|decompress|deadline sprint)|"
                   r"undo (?:the |this |my )?mission(?: mode)?|restore (?:the )?(?:pre-?mission|mission) (?:state|snapshot)$",
                   re.I)
_PAUSE = re.compile(_LEAD + r"pause (?:the |this |my )?mission(?: mode)?$", re.I)
_RESUME = re.compile(_LEAD + r"(?:resume|unpause|continue) (?:the |this |my )?mission(?: mode)?$", re.I)
_EXTEND = re.compile(_LEAD + r"extend (?:the |this |my )?mission(?: mode)?"
                     r"(?: (?:by |for )?(?P<n>\d{1,3}) (?P<unit>minutes?|hours?))?$", re.I)
_NOTE = re.compile(_LEAD + r"(?:mission note|quick note)[: ]+(?P<text>.+)$", re.I)
_UNDO = re.compile(_LEAD + r"undo (?:the |this |my )?mission(?: mode)?$", re.I)


def _norm(text: str) -> str:
    t = " ".join(str(text or "").replace("\u2019", "'").split()).rstrip(".?! ")
    return t


def resolve_id(name: str) -> str | None:
    key = " ".join(str(name or "").lower().replace("_", " ").replace("-", " ").split())
    if key in STARTERS:
        return key
    return ALIASES.get(key) or ALIASES.get(key.replace(" ", "_"))


def parse(text: str) -> dict[str, Any] | None:
    """A mission-modes command, or None when the words aren't about this feature."""
    t = _norm(text)
    if _ENABLE.match(t):
        return {"action": "enable"}
    if _DISABLE.match(t):
        return {"action": "disable"}
    if _UNDO.match(t):
        return {"action": "undo"}
    if _EXIT.match(t):
        return {"action": "exit"}
    if _PAUSE.match(t):
        return {"action": "pause"}
    if _RESUME.match(t):
        return {"action": "resume"}
    if m := _EXTEND.match(t):
        n = int(m.group("n") or 10)
        minutes = n * 60 if (m.group("unit") or "minutes").lower().startswith("h") else n
        return {"action": "extend", "minutes": minutes}
    if m := _NOTE.match(t):
        return {"action": "note", "text": m.group("text").strip()}
    if _STATUS.match(t):
        return {"action": "status"}
    m = _START.match(t) or _START_NAMED.match(t)
    if m:
        mid = resolve_id(m.group("name"))
        if not mid:
            return None
        minutes = None
        if m.group("n"):
            raw = m.group("n").lower()
            count = 0.5 if raw == "half an" else 1 if raw in ("a", "an") else int(raw)
            minutes = int(count * (60 if (m.group("unit") or "").lower().startswith("h") else 1))
        return {"action": "start", "id": mid, "minutes": minutes}
    return None


def _minutes(value: Any, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(MIN_MIN, min(MAX_MIN, n or default))


def _light_copy(light: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(light, dict):
        return None
    return {"on": bool(light.get("on")), "brightness": int(light.get("brightness") or 0),
            "color": str(light.get("color") or "warm")}


class LightsOnly:
    """A house handle that can read state and set lights. Any other actuator raises."""

    _OK = frozenset({"get_state", "set_light", "light_ids", "room_ids", "set_house_mode", "mode", "bus"})

    def __init__(self, home: Any) -> None:
        self._home = home

    def __getattr__(self, name: str) -> Any:
        if name.startswith("set_") and name not in self._OK:
            raise PermissionError(f"mission modes never touch {name}")
        if name in ("call_service", "disarm", "unlock"):
            raise PermissionError(f"mission modes never touch {name}")
        return getattr(self._home, name)

    async def get_state(self) -> dict[str, Any]:
        return await self._home.get_state()

    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "mission_modes") -> dict[str, Any]:
        return await self._home.set_light(room, on=on, brightness=brightness, color=color, source=source)

    async def set_house_mode(self, mode: str, source: str = "mission_modes") -> dict[str, Any]:
        return await self._home.set_house_mode(mode, source=source)


class MissionModes:
    def __init__(self, db: Any, bus: Any, clock: Any, home: Any = None, speakers: Any = None,
                 notifier: Any = None, google: Any = None, meetingprep: Any = None, focus: Any = None) -> None:
        self.db = db
        self.bus = bus
        self.clock = clock
        self.home = LightsOnly(home) if home is not None else None
        self.speakers = speakers
        self.notifier = notifier
        self.google = google
        self.meetingprep = meetingprep
        self.focus = focus
        self.spoken: list[str] = []
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ stored state
    def enabled(self) -> bool:
        return (self.db.get_setting(ENABLED_KEY, "") or "") == "1"

    def _load(self, key: str, default: Any) -> Any:
        raw = self.db.get_setting(key, "") or ""
        if not raw:
            return default
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return default
        return data if isinstance(data, type(default)) else default

    def _save(self, key: str, data: Any) -> None:
        self.db.set_setting(key, json.dumps(data) if data not in (None, "", {}, []) else "")

    def config(self) -> dict[str, Any]:
        saved = self._load(CONFIG_KEY, {})
        out = {}
        for mid, spec in STARTERS.items():
            over = saved.get(mid) if isinstance(saved.get(mid), dict) else {}
            minutes = over.get("minutes", spec["default_minutes"])
            out[mid] = {**spec, "minutes": _minutes(minutes, spec["default_minutes"])}
        return out

    def notes(self) -> list[dict[str, Any]]:
        rows = self._load(NOTES_KEY, [])
        return [r for r in rows if isinstance(r, dict) and r.get("text")]

    def _active(self) -> dict[str, Any] | None:
        data = self._load(ACTIVE_KEY, {})
        return data if data.get("id") in STARTERS else None

    def snapshot(self) -> dict[str, Any] | None:
        data = self._load(SNAPSHOT_KEY, {})
        return data or None

    def active(self) -> bool:
        block = self._active()
        if not block:
            return False
        if block.get("paused"):
            return True
        until = block.get("until")
        if not until:
            return True
        try:
            return self.clock.now() < datetime.fromisoformat(until)
        except (TypeError, ValueError):
            return False

    # ------------------------------------------------------------------ notification policy
    def policy(self) -> dict[str, Any]:
        block = self._active() if self.active() else None
        notify = STARTERS[block["id"]]["notify"] if block else "normal"
        return {
            "notify": notify,
            "quiet_start": getattr(self.notifier, "quiet_start", None) if self.notifier else None,
            "quiet_end": getattr(self.notifier, "quiet_end", None) if self.notifier else None,
            "focus_active": bool(self.focus is not None and self.focus.active()),
            "hush_speaker": notify in ("hush_speaker", "pause_work", "strict"),
            "pause_phone": notify in ("pause_work", "strict"),
            "strict": notify == "strict",
        }

    def hushing(self) -> bool:
        return bool(self.active() and self.policy()["hush_speaker"])

    def holds(self, kind: str, urgent: bool = False, text: str = "") -> bool:
        if not self.active() or urgent:
            return False
        notify = self.policy()["notify"]
        if notify == "normal":
            return False
        if notify == "pause_work":
            return kind in WORK_KINDS
        return True  # workshop hush and deadline sprint: every non-urgent notice

    def pauses_phone(self, kind: str, urgent: bool = False) -> bool:
        if not self.active() or urgent:
            return False
        notify = self.policy()["notify"]
        if notify == "strict":
            return True
        if notify == "pause_work":
            return kind in WORK_KINDS
        return False

    # ------------------------------------------------------------------ snapshot / restore
    async def _capture(self) -> dict[str, Any]:
        lights: dict[str, Any] = {}
        mode = "home"
        locks = garage = thermostat = None
        if self.home is not None:
            try:
                state = await self.home.get_state()
            except Exception:  # noqa: BLE001 - a house that's down still lets the HUD mission start
                log.warning("mission modes: house snapshot failed", exc_info=True)
                state = {}
            for room, info in (state.get("rooms") or {}).items():
                copied = _light_copy((info or {}).get("light") if isinstance(info, dict) else None)
                if copied:
                    lights[room] = copied
            mode = str(state.get("mode") or "home")
            # recorded so tests can prove restore never writes them back through a lock/garage/thermostat call
            locks = state.get("locks")
            garage = state.get("garage")
            thermostat = state.get("thermostat")
        snap = {
            "lights": lights,
            "mode": mode,
            "notify": self.policy() | {"notify": "normal", "hush_speaker": False, "pause_phone": False, "strict": False},
            "hud": self.db.get_setting(HUD_KEY, "") or "today",
            "phone": self.db.get_setting(PHONE_KEY, "") or "home",
            "focus": self.focus.status() if self.focus is not None else {"active": False},
            "captured_at": self.clock.now().isoformat(timespec="seconds"),
            # frozen copies of off-limits devices: restore never writes these
            "untouched": {"locks": locks, "garage": garage, "thermostat": thermostat},
        }
        # policy() while idle is already "normal"; capture the live notifier quiet hours
        if self.notifier is not None:
            snap["notify"]["quiet_start"] = self.notifier.quiet_start
            snap["notify"]["quiet_end"] = self.notifier.quiet_end
        return snap

    async def _restore(self, snap: dict[str, Any] | None) -> dict[str, Any]:
        restored = {"lights": 0, "mode": None, "notify": "normal", "hud": "today", "phone": "home"}
        if not snap:
            self._save(ACTIVE_KEY, {})
            self._save(SNAPSHOT_KEY, {})
            return restored
        if self.home is not None:
            for room, light in (snap.get("lights") or {}).items():
                try:
                    await self.home.set_light(room, on=bool(light.get("on")),
                                              brightness=int(light.get("brightness") or 0),
                                              color=str(light.get("color") or "warm"),
                                              source="mission_modes")
                    restored["lights"] += 1
                except Exception:  # noqa: BLE001
                    log.warning("mission modes: light restore failed for %s", room, exc_info=True)
            want = snap.get("mode")
            if want:
                try:
                    now = (await self.home.get_state()).get("mode")
                    if now != want:
                        await self.home.set_house_mode(str(want), source="mission_modes")
                    restored["mode"] = want
                except Exception:  # noqa: BLE001
                    log.warning("mission modes: house mode restore failed", exc_info=True)
        if self.notifier is not None and isinstance(snap.get("notify"), dict):
            qs, qe = snap["notify"].get("quiet_start"), snap["notify"].get("quiet_end")
            if qs:
                self.notifier.quiet_start = qs
            if qe:
                self.notifier.quiet_end = qe
            restored["notify"] = snap["notify"]
        hud = snap.get("hud") or "today"
        phone = snap.get("phone") or "home"
        self.db.set_setting(HUD_KEY, hud)
        self.db.set_setting(PHONE_KEY, phone)
        restored["hud"], restored["phone"] = hud, phone
        self._save(ACTIVE_KEY, {})
        self._save(SNAPSHOT_KEY, {})
        return restored

    # ------------------------------------------------------------------ lights
    def _desk_rooms(self, rooms: dict[str, Any]) -> list[str]:
        lit = [k for k, v in rooms.items() if isinstance(v, dict) and "light" in v]
        named = [k for k in lit if any(h in k.lower() or h in str((rooms[k] or {}).get("name") or "").lower()
                                       for h in DESK_HINTS)]
        if named:
            return named
        if "living_room" in lit:
            return ["living_room"]
        return lit[:1]

    async def _apply_lights(self, mission_id: str, progress: float = 0.0) -> int:
        if self.home is None:
            return 0
        try:
            state = await self.home.get_state()
        except Exception:  # noqa: BLE001
            log.warning("mission modes: house read failed", exc_info=True)
            return 0
        rooms = state.get("rooms") or {}
        lit = {k: v for k, v in rooms.items() if isinstance(v, dict) and "light" in v}
        if not lit:
            return 0
        kind = STARTERS[mission_id]["lights"]
        n = 0
        targets: list[tuple[str, bool, int, str]] = []
        if kind == "focus":
            targets = [(r, True, 90, "daylight") for r in lit]
        elif kind == "clarity":
            targets = [(r, True, 100, "daylight") for r in lit]
        elif kind == "desk_bright":
            desk = set(self._desk_rooms(rooms))
            targets = [(r, True, 100, "daylight") for r in desk]
        elif kind == "warm_curve":
            # start warm and a little dim, then ease toward 20% over the mission
            bright = int(round(45 - 25 * max(0.0, min(1.0, progress))))
            targets = [(r, True, max(15, bright), "warm") for r in lit]
        for room, on, brightness, color in targets:
            try:
                await self.home.set_light(room, on=on, brightness=brightness, color=color, source="mission_modes")
                n += 1
            except Exception:  # noqa: BLE001
                log.warning("mission modes: light %s not set", room, exc_info=True)
        return n

    # ------------------------------------------------------------------ call prep dossier
    async def dossier(self) -> dict[str, Any]:
        empty = {"title": "No meeting on the calendar", "starts": None, "in_min": None,
                 "who": [], "agenda": "", "where": "", "prep_line":
                 "Call prep. No meeting is on the calendar. Take thirty seconds: water, notes, and the one outcome you want."}
        now = self.clock.now()
        event = None
        if self.google is not None:
            try:
                events = await self.google.events(now, now + timedelta(hours=12))
            except Exception:  # noqa: BLE001
                events = []
            timed = []
            for ev in events or []:
                if ev.get("all_day"):
                    continue
                try:
                    start = datetime.fromisoformat(str(ev.get("start")).replace("Z", "+00:00"))
                except (TypeError, ValueError):
                    continue
                if start.tzinfo is None:
                    start = start.replace(tzinfo=now.tzinfo)
                if start >= now - timedelta(minutes=5):
                    timed.append((start, ev))
            if timed:
                timed.sort(key=lambda x: x[0])
                event = timed[0]
        if event is None and self.meetingprep is not None:
            try:
                cards = await self.meetingprep.upcoming()
            except Exception:  # noqa: BLE001
                cards = []
            if cards:
                card = cards[0]
                line = self._prep_line(card.get("title") or "the next call", card.get("starts"),
                                       card.get("who") or [], (card.get("prep") or {}).get("notes") or "",
                                       (card.get("prep") or {}).get("where") or "")
                return {"title": card.get("title"), "starts": card.get("starts"), "in_min": card.get("in_min"),
                        "who": card.get("who") or [], "agenda": (card.get("prep") or {}).get("notes") or "",
                        "where": (card.get("prep") or {}).get("where") or "", "prep_line": line, "card": card}
        if event is None:
            return empty
        start, ev = event
        who = []
        for email in ev.get("attendees") or []:
            who.append(str(email).split("@")[0])
        agenda = " ".join(str(ev.get("description") or "").split())[:400]
        where = str(ev.get("location") or "")[:120]
        title = str(ev.get("title") or "the next call")
        starts = start.strftime("%I:%M %p").lstrip("0")
        in_min = max(0, int((start - now).total_seconds() // 60))
        return {"title": title, "starts": starts, "in_min": in_min, "who": who, "agenda": agenda,
                "where": where, "prep_line": self._prep_line(title, starts, who, agenda, where)}

    def _prep_line(self, title: str, starts: Any, who: list[Any], agenda: str, where: str) -> str:
        bits = [f"Call prep. Next up: {title}"]
        if starts:
            bits.append(f"at {starts}")
        if who:
            bits.append("with " + ", ".join(str(w) for w in who[:4]))
        line = " ".join(bits) + "."
        if where:
            line += f" Location: {where}."
        if agenda:
            line += f" Agenda: {agenda[:180].rstrip()}."
        else:
            line += " No agenda is on the event; lead with the one outcome you want."
        line += " Thirty seconds: notes open, water nearby, then join."
        return line

    async def _speak(self, text: str) -> bool:
        text = " ".join(str(text or "").split())
        if not text:
            return False
        self.spoken.append(text)
        spoke = False
        if self.speakers is not None:
            try:
                await self.speakers.speak(None, text)
                spoke = True
            except Exception:  # noqa: BLE001
                log.warning("mission modes: speaker didn't play", exc_info=True)
        if self.notifier is not None:
            try:
                # already spoken on the speakerphone when speakers worked; still record it
                await self.notifier.notify("mission", text, speak=not spoke, push=False)
            except Exception:  # noqa: BLE001
                log.debug("mission modes: notifier record failed", exc_info=True)
        if self.bus is not None:
            try:
                await self.bus.publish("mission.speak", {"text": text})
            except Exception:  # noqa: BLE001
                pass
        return spoke or True

    # ------------------------------------------------------------------ status
    def _remaining(self, block: dict[str, Any]) -> int:
        if block.get("paused"):
            return max(0, int(block.get("remaining_s") or 0) // 60)
        try:
            until = datetime.fromisoformat(block["until"])
        except (KeyError, TypeError, ValueError):
            return 0
        return max(0, int((until - self.clock.now()).total_seconds() // 60))

    def _milestones(self, block: dict[str, Any]) -> list[dict[str, Any]]:
        total = max(1, int(block.get("minutes") or 25))
        left = self._remaining(block)
        marks = []
        for frac, label in ((0.75, "Three-quarter mark"), (0.5, "Halfway"), (0.25, "Final stretch"), (0.0, "Done")):
            at = int(round(total * frac))
            marks.append({"label": label, "minutes_left": at, "reached": left <= at})
        return marks

    def status(self) -> dict[str, Any]:
        enabled = self.enabled()
        catalog = [{"id": m["id"], "name": m["name"], "subtitle": m["subtitle"], "minutes": m["minutes"],
                    "blurb": m["blurb"], "hud": m["hud"], "phone": m["phone"]}
                   for m in self.config().values()]
        out: dict[str, Any] = {
            "enabled": enabled, "active": False, "missions": catalog,
            "snapshot": None, "notes": self.notes(),
            "hud": self.db.get_setting(HUD_KEY, "") or "today",
            "phone": self.db.get_setting(PHONE_KEY, "") or "home",
            "policy": self.policy(),
        }
        if not enabled:
            out["text"] = "Mission Modes is off. Turn it on in Settings, or say enable mission modes."
            return out
        block = self._active()
        if not block or not self.active():
            out["text"] = "Mission Modes is on. No mission is running."
            return out
        spec = STARTERS[block["id"]]
        left = self._remaining(block)
        out.update({
            "active": True, "id": block["id"], "name": spec["name"], "subtitle": spec["subtitle"],
            "minutes": block.get("minutes"), "minutes_left": left, "paused": bool(block.get("paused")),
            "start": block.get("start"), "until": block.get("until"),
            "hud_view": spec["hud"], "phone_card": spec["phone"],
            "wrap_up_said": bool(block.get("wrap_up_said")),
            "dossier": block.get("dossier"),
            "task": block.get("task") or "",
            "milestones": self._milestones(block) if spec["hud"] == "countdown" else [],
            "snapshot": {"captured_at": (self.snapshot() or {}).get("captured_at"),
                         "lights": (self.snapshot() or {}).get("lights"),
                         "mode": (self.snapshot() or {}).get("mode"),
                         "notify": (self.snapshot() or {}).get("notify"),
                         "hud": (self.snapshot() or {}).get("hud"),
                         "phone": (self.snapshot() or {}).get("phone")},
            "text": f"{spec['name']} · {left} min left" + (" · paused" if block.get("paused") else ""),
        })
        return out

    async def _publish(self) -> None:
        if self.bus is None:
            return
        try:
            await self.bus.publish("mission.changed", self.status())
        except Exception:  # noqa: BLE001
            log.debug("mission modes publish failed", exc_info=True)

    def _need_person(self, source: str) -> None:
        if source not in PERSON:
            raise PermissionError("Only the user starts, switches, or ends a mission.")

    def _need_on(self) -> None:
        if not self.enabled():
            raise PermissionError("Mission Modes is off. Turn it on first.")

    # ------------------------------------------------------------------ actions
    async def set_enabled(self, on: bool, source: str) -> dict[str, Any]:
        self._need_person(source)
        if not on and self.active():
            await self.exit(source, reason="disabled")
        self.db.set_setting(ENABLED_KEY, "1" if on else "")
        await self._publish()
        out = self.status()
        out["text"] = "Mission Modes is on." if on else "Mission Modes is off. The house is as you left it."
        return out

    async def configure(self, mission_id: str, minutes: int | None = None, source: str = "hud") -> dict[str, Any]:
        self._need_person(source)
        self._need_on()
        mid = resolve_id(mission_id)
        if not mid:
            raise ValueError("unknown mission")
        saved = self._load(CONFIG_KEY, {})
        row = dict(saved.get(mid) or {})
        if minutes is not None:
            row["minutes"] = _minutes(minutes, STARTERS[mid]["default_minutes"])
        saved[mid] = row
        self._save(CONFIG_KEY, saved)
        return self.status()

    async def start(self, mission_id: str, source: str, minutes: int | None = None,
                    task: str = "") -> dict[str, Any]:
        self._need_person(source)
        self._need_on()
        mid = resolve_id(mission_id)
        if not mid:
            raise ValueError("unknown mission")
        switching = self.active()
        if not switching:
            snap = await self._capture()
            self._save(SNAPSHOT_KEY, snap)
        spec = self.config()[mid]
        mins = _minutes(minutes if minutes is not None else spec["minutes"], spec["default_minutes"])
        now = self.clock.now()
        block = {
            "id": mid, "start": now.isoformat(timespec="seconds"),
            "until": (now + timedelta(minutes=mins)).isoformat(timespec="seconds"),
            "minutes": mins, "paused": False, "remaining_s": mins * 60,
            "wrap_up_said": False, "task": str(task or "")[:120],
            "source": source,
        }
        if mid == "call_prep":
            block["dossier"] = await self.dossier()
        self._save(ACTIVE_KEY, block)
        self.db.set_setting(HUD_KEY, spec["hud"])
        self.db.set_setting(PHONE_KEY, spec["phone"])
        lights = await self._apply_lights(mid, 0.0)
        if mid == "call_prep":
            await self._speak(block["dossier"]["prep_line"])
        await self._publish()
        out = self.status()
        verb = "Switched to" if switching else "Started"
        out["text"] = (f"{verb} {spec['name']}: {spec['blurb']} "
                       f"{lights} light{'s' if lights != 1 else ''} set. Undo restores the snapshot.")
        out["lights_set"] = lights
        return out

    async def switch(self, mission_id: str, source: str, minutes: int | None = None) -> dict[str, Any]:
        return await self.start(mission_id, source, minutes)

    async def exit(self, source: str, reason: str = "exit") -> dict[str, Any]:
        self._need_person(source)
        snap = self.snapshot()
        was = self._active()
        restored = await self._restore(snap)
        await self._publish()
        out = self.status()
        name = STARTERS[was["id"]]["name"] if was and was.get("id") in STARTERS else "Mission"
        out["restored"] = restored
        out["reason"] = reason
        out["text"] = (f"{name} ended. Lights, notification policy and mode are back to the snapshot."
                       if was else "No mission was running.")
        return out

    async def undo(self, source: str) -> dict[str, Any]:
        return await self.exit(source, reason="undo")

    async def pause(self, source: str) -> dict[str, Any]:
        self._need_person(source)
        self._need_on()
        block = self._active()
        if not block or not self.active():
            raise ValueError("no mission is running")
        if block.get("paused"):
            return self.status()
        try:
            until = datetime.fromisoformat(block["until"])
            remaining = max(0, int((until - self.clock.now()).total_seconds()))
        except (KeyError, TypeError, ValueError):
            remaining = int(block.get("remaining_s") or 0)
        block["paused"] = True
        block["remaining_s"] = remaining
        self._save(ACTIVE_KEY, block)
        await self._publish()
        out = self.status()
        out["text"] = f"{STARTERS[block['id']]['name']} paused."
        return out

    async def resume(self, source: str) -> dict[str, Any]:
        self._need_person(source)
        self._need_on()
        block = self._active()
        if not block or not self.active():
            raise ValueError("no mission is running")
        if not block.get("paused"):
            return self.status()
        remaining = max(60, int(block.get("remaining_s") or 60))
        now = self.clock.now()
        block["paused"] = False
        block["until"] = (now + timedelta(seconds=remaining)).isoformat(timespec="seconds")
        self._save(ACTIVE_KEY, block)
        await self._publish()
        out = self.status()
        out["text"] = f"{STARTERS[block['id']]['name']} resumed."
        return out

    async def extend(self, source: str, minutes: int = 10) -> dict[str, Any]:
        self._need_person(source)
        self._need_on()
        block = self._active()
        if not block or not self.active():
            raise ValueError("no mission is running")
        add = max(1, min(MAX_MIN, int(minutes or 10)))
        if block.get("paused"):
            block["remaining_s"] = int(block.get("remaining_s") or 0) + add * 60
        else:
            try:
                until = datetime.fromisoformat(block["until"])
            except (KeyError, TypeError, ValueError):
                until = self.clock.now()
            block["until"] = (until + timedelta(minutes=add)).isoformat(timespec="seconds")
        block["minutes"] = int(block.get("minutes") or 0) + add
        self._save(ACTIVE_KEY, block)
        await self._publish()
        out = self.status()
        out["text"] = f"{STARTERS[block['id']]['name']} extended by {add} min."
        return out

    async def note(self, text: str, source: str) -> dict[str, Any]:
        self._need_person(source)
        self._need_on()
        text = " ".join(str(text or "").split())[:500]
        if not text:
            raise ValueError("nothing to note")
        rows = self.notes()
        rows.append({"text": text, "at": self.clock.now().isoformat(timespec="seconds"),
                     "mission": (self._active() or {}).get("id")})
        self._save(NOTES_KEY, rows[-40:])
        await self._publish()
        out = self.status()
        out["text"] = "Noted. It stays on this PC."
        return out

    async def tick(self) -> dict[str, Any] | None:
        """Expire a finished mission, speak the workshop wrap-up cue, ease decompress lights."""
        if not self.enabled():
            return None
        block = self._active()
        if not block:
            return None
        if block.get("paused"):
            return None
        now = self.clock.now()
        try:
            until = datetime.fromisoformat(block["until"])
            start = datetime.fromisoformat(block["start"])
        except (KeyError, TypeError, ValueError):
            return await self.exit("hud", reason="timeout")
        if now >= until:
            # timeout restore is the system's own cleanup of a mission the user started
            snap = self.snapshot()
            restored = await self._restore(snap)
            await self._publish()
            out = self.status()
            out["restored"] = restored
            out["reason"] = "timeout"
            out["text"] = "Mission time is up. Lights, notification policy and mode are back to the snapshot."
            return out
        left_min = (until - now).total_seconds() / 60
        if block["id"] == "workshop" and left_min <= WRAP_UP_MIN and not block.get("wrap_up_said"):
            block["wrap_up_said"] = True
            self._save(ACTIVE_KEY, block)
            await self._speak("Ten minutes left in Workshop. Wrap up the current step.")
            await self._publish()
        if block["id"] == "decompress":
            span = max(1.0, (until - start).total_seconds())
            progress = max(0.0, min(1.0, (now - start).total_seconds() / span))
            await self._apply_lights("decompress", progress)
        return None

    def start_loop(self, interval: float = 5.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("mission modes tick failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="mission-modes")

    async def shutdown(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def answer(self, text: str, source: str) -> str | None:
        cmd = parse(text)
        if cmd is None:
            return None
        action = cmd["action"]
        if action == "status":
            return self.status()["text"]
        if source not in PERSON:
            return None
        try:
            if action == "enable":
                return (await self.set_enabled(True, source))["text"]
            if action == "disable":
                return (await self.set_enabled(False, source))["text"]
            if not self.enabled() and action != "enable":
                return "Mission Modes is off. Say enable mission modes, or turn it on in Settings."
            if action == "start":
                return (await self.start(cmd["id"], source, cmd.get("minutes")))["text"]
            if action in ("exit", "undo"):
                return (await self.exit(source, reason=action))["text"]
            if action == "pause":
                return (await self.pause(source))["text"]
            if action == "resume":
                return (await self.resume(source))["text"]
            if action == "extend":
                return (await self.extend(source, cmd.get("minutes") or 10))["text"]
            if action == "note":
                return (await self.note(cmd.get("text") or "", source))["text"]
        except (PermissionError, ValueError) as exc:
            return str(exc)
        return None

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        said = await self.answer(t, "chat" if person else "scheduler")
        return (said, "mission") if said else None
