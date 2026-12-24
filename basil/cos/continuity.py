"""Walk-In Continuity: phone-to-desk and desk-to-phone handoff.

One Tactwell process already serves the PC HUD and the phone. This feature moves
attention with the user: walk in and the desk HUD picks up the phone's thread,
notes and pending cards, optional desk lights come on, and the speaker says one
catch-up line. Walk away and the phone view leads with the checklist, open loops
and confirmation cards, while non-urgent desk speaker chatter stays quiet.

OFF until the user turns it on. Handoff never sends, spends, unlocks or deletes.
Pending confirmations still wait for an explicit yes.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from ..events import Event
from ..hal.simulator import URGENT
from .scenes import MOODS, plan as scene_plan

log = logging.getLogger(__name__)

ENABLED_KEY = "switch.continuity"
AUTO_KEY = "switch.continuity_auto"
SCENE_KEY = "switch.continuity_scene"
ROOM_KEY = "switch.continuity_room"
MODE_KEY = "continuity.mode"
LAST_KEY = "continuity.last"

SCENES = ("none", "focus", "work", "reading", "cozy", "evening")
ROOMS = ("living_room", "kitchen", "bedroom", "gym")
MODES = ("desk", "pocket")


def _choice(db: Any, key: str, default: str, allowed: tuple[str, ...]) -> str:
    raw = db.get_setting(key, "") or ""
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except ValueError:
        value = raw
    text = str(value).strip().lower()
    return text if text in allowed else default


class Continuity:
    """Phone ↔ desk attention handoff. Reads its switches live so Settings applies at once."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.db = app.db
        self.bus = app.bus
        self.clock = app.clock
        self._orig_speak: Any = None
        self._wrapped = False

    # ------------------------------------------------------------------ switches
    def enabled(self) -> bool:
        return _choice(self.db, ENABLED_KEY, "off", ("on", "off")) == "on"

    def auto_opted(self) -> bool:
        return _choice(self.db, AUTO_KEY, "off", ("on", "off")) == "on"

    def auto(self) -> bool:
        return self.enabled() and self.auto_opted()

    def desk_scene(self) -> str:
        return _choice(self.db, SCENE_KEY, "none", SCENES)

    def desk_room(self) -> str:
        return _choice(self.db, ROOM_KEY, "living_room", ROOMS)

    def mode(self) -> str:
        value = str(self.db.get_setting(MODE_KEY, "") or "")
        return value if value in MODES else ""

    def pocket(self) -> bool:
        return self.enabled() and self.mode() == "pocket"

    def settings(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled(),
            "auto": self.auto_opted(),
            "desk_scene": self.desk_scene(),
            "desk_room": self.desk_room(),
            "mode": self.mode() if self.enabled() else "",
        }

    def last(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.db.get_setting(LAST_KEY, "") or "null")
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    # ------------------------------------------------------------------ lifecycle
    def attach(self) -> list[Any]:
        self._wrap_speaker()
        self.app.notifier.continuity = self
        return [
            self.bus.subscribe("presence.changed", self.on_presence),
            self.bus.subscribe("device.changed", self.on_device),
        ]

    def detach(self) -> None:
        if self._wrapped and self._orig_speak is not None:
            self.app.hardware.speakers.speak = self._orig_speak
            self._wrapped = False
            self._orig_speak = None

    def _wrap_speaker(self) -> None:
        speakers = getattr(getattr(self.app, "hardware", None), "speakers", None)
        if speakers is None or self._wrapped:
            return
        original = speakers.speak

        async def speak(room: str | None, text: str, audio: bytes | None = None,
                        mime: str = "audio/wav", **kwargs: Any) -> dict[str, Any]:
            if self.pocket() and not URGENT.get():
                return {"spoken": False, "hushed": True, "pocket": True, "rooms": []}
            try:
                return await original(room, text, audio, mime, **kwargs)
            except TypeError:
                return await original(room, text, audio, mime)

        self._orig_speak = original
        speakers.speak = speak  # type: ignore[method-assign]
        self._wrapped = True

    # ------------------------------------------------------------------ context
    async def snapshot(self) -> dict[str, Any]:
        """Read-only bundle of what the user is in the middle of. Never confirms or acts."""
        thread = []
        try:
            thread = list(self.app.thread.recent(hours=12, limit=20))
        except Exception:  # noqa: BLE001
            log.debug("continuity: thread unavailable", exc_info=True)
        topic = ""
        for turn in reversed(thread):
            if turn.get("role") == "you" and str(turn.get("text") or "").strip():
                topic = str(turn["text"]).strip()
                break
        focus = {}
        try:
            focus = dict(self.app.focus.status() or {})
        except Exception:  # noqa: BLE001
            focus = {}
        if not topic:
            topic = str(focus.get("label") or focus.get("pick_up") or "").strip()
        tasks = []
        try:
            tasks = list(self.app.board.list(include_done=False) or [])
        except Exception:  # noqa: BLE001
            tasks = []
        loops = []
        try:
            loops = list(self.app.loops.list() or [])
        except Exception:  # noqa: BLE001
            loops = []
        pending = [a.to_dict() for a in self.app.confirmations.list_pending()]
        notes: list[dict[str, Any]] = []
        meeting: list[dict[str, Any]] = []
        try:
            meeting = list(await self.app.meetingprep.upcoming() or [])
        except Exception:  # noqa: BLE001
            meeting = []
        for ev in meeting:
            prep = ev.get("prep") or {}
            body = str(prep.get("notes") or "").strip()
            notes.append({
                "kind": "meeting",
                "title": str(ev.get("title") or "Meeting"),
                "starts": str(ev.get("starts") or ""),
                "body": body,
            })
        try:
            handled = self.app.handled.view() if hasattr(self.app, "handled") else {}
            for item in (handled.get("items") or [])[:5]:
                notes.append({
                    "kind": str(item.get("kind") or "note"),
                    "title": str(item.get("title") or "Note"),
                    "starts": "",
                    "body": str(item.get("body") or item.get("copy") or ""),
                })
        except Exception:  # noqa: BLE001
            pass
        phone_turns = [t for t in thread if t.get("surface") == "phone"]
        return {
            "topic": topic[:240],
            "thread": thread[-12:],
            "phone_turns": phone_turns[-8:],
            "notes": notes[:8],
            "meeting": meeting[:4],
            "tasks": [_task_row(t) for t in tasks[:12]],
            "loops": [_loop_row(lp) for lp in loops[:12]],
            "pending": pending,
            "focus": {k: focus.get(k) for k in ("active", "label", "pick_up", "minutes_left") if k in focus},
            "counts": {
                "tasks": len(tasks),
                "loops": len(loops),
                "pending": len(pending),
                "notes": len(notes),
            },
        }

    def catch_up_line(self, context: dict[str, Any]) -> str:
        """One spoken sentence for the desk speaker. Names what's on screen; never asks to act."""
        bits: list[str] = []
        notes = context.get("notes") or []
        meeting_notes = [n for n in notes if n.get("kind") == "meeting"]
        if meeting_notes:
            first = meeting_notes[0]
            when = str(first.get("starts") or "").strip()
            bits.append(f"your {when} notes are up" if when else "your meeting notes are up")
        elif notes:
            bits.append("your notes are up")
        elif context.get("topic"):
            bits.append("your last thread is up")
        pending_n = int((context.get("counts") or {}).get("pending") or 0)
        if pending_n == 1:
            bits.append("one approval is waiting")
        elif pending_n > 1:
            bits.append(f"{_count_word(pending_n)} approvals are waiting")
        tasks_n = int((context.get("counts") or {}).get("tasks") or 0)
        loops_n = int((context.get("counts") or {}).get("loops") or 0)
        if not bits and tasks_n:
            bits.append(f"{_count_word(tasks_n)} task{'s' if tasks_n != 1 else ''} on the desk")
        if not bits and loops_n:
            bits.append(f"{_count_word(loops_n)} open loop{'s' if loops_n != 1 else ''}")
        if not bits:
            return "Welcome back. The desk is ready when you are."
        if len(bits) == 1:
            return f"Welcome back—{bits[0]}."
        return f"Welcome back—{bits[0]} and {bits[1]}."

    def status(self, context: dict[str, Any] | None = None) -> dict[str, Any]:
        out = {**self.settings(), "catch_up": "", "context": context or (self.last() or {}).get("context")}
        last = self.last()
        if last:
            out["last"] = {k: last.get(k) for k in ("mode", "how", "at", "line", "scene")}
            out["catch_up"] = str(last.get("line") or "")
        return out

    # ------------------------------------------------------------------ handoff
    async def to_desk(self, how: str = "tap", speak: bool = True) -> dict[str, Any]:
        if not self.enabled():
            return {"ok": False, "reason": "off", **self.settings()}
        context = await self.snapshot()
        line = self.catch_up_line(context)
        scene = await self._desk_lights()
        self.db.set_setting(MODE_KEY, "desk")
        spoken = False
        if speak:
            spoken = await self._speak(line)
        payload = {
            "ok": True,
            "mode": "desk",
            "how": how,
            "line": line,
            "spoken": spoken,
            "scene": scene,
            "context": context,
            "at": self.clock.now().timestamp(),
        }
        self.db.set_setting(LAST_KEY, json.dumps(payload, default=str))
        await self.bus.publish("continuity.desk", {
            "how": how, "line": line, "spoken": spoken, "scene": scene, "context": context,
        })
        return payload

    async def to_phone(self, how: str = "tap") -> dict[str, Any]:
        if not self.enabled():
            return {"ok": False, "reason": "off", **self.settings()}
        context = await self.snapshot()
        self.db.set_setting(MODE_KEY, "pocket")
        payload = {
            "ok": True,
            "mode": "pocket",
            "how": how,
            "line": "",
            "spoken": False,
            "scene": None,
            "context": context,
            "hushed": True,
            "at": self.clock.now().timestamp(),
        }
        self.db.set_setting(LAST_KEY, json.dumps(payload, default=str))
        await self.bus.publish("continuity.pocket", {
            "how": how, "hushed": True, "context": context,
        })
        return payload

    async def _desk_lights(self) -> dict[str, Any] | None:
        mood = self.desk_scene()
        if mood in ("", "none") or mood not in MOODS:
            return None
        room = self.desk_room()
        try:
            state = await self.app.hardware.home.get_state()
        except Exception:  # noqa: BLE001
            log.warning("continuity: couldn't read lights", exc_info=True)
            return None
        rooms = state.get("rooms") or {}
        steps = scene_plan(mood, room.replace("_", " "), rooms)
        if not steps:
            steps = scene_plan(mood, "", {room: rooms[room]} if room in rooms else rooms)
        applied = []
        for step in steps:
            try:
                await self.app.hardware.home.set_light(
                    step["room"], on=step["on"],
                    brightness=step["brightness"] if step["on"] else None,
                    color=step["color"] if step["on"] else None,
                    source="continuity",
                )
                applied.append(step["room"])
            except Exception:  # noqa: BLE001
                log.warning("continuity: desk light %s didn't switch", step.get("room"), exc_info=True)
        return {"mood": mood, "room": room, "applied": applied} if applied else None

    async def _speak(self, line: str) -> bool:
        speakers = getattr(getattr(self.app, "hardware", None), "speakers", None)
        if speakers is None or not line:
            return False
        try:
            result = await speakers.speak(None, line)
        except Exception:  # noqa: BLE001 - Cast needs rendered audio; fall back to the notifier
            log.debug("continuity: HAL speak failed, trying the notifier", exc_info=True)
            try:
                note = await self.app.notifier.notify("continuity", line, speak=True, push=False)
                result = {"spoken": bool(note.get("spoken"))}
            except Exception:  # noqa: BLE001
                log.warning("continuity: catch-up line didn't play", exc_info=True)
                return False
        spoken = not (isinstance(result, dict) and result.get("spoken") is False)
        try:
            await self.bus.publish("voice.say", {
                "text": line, "spoken_text": line, "has_audio": False,
                "tts": "continuity", "room": None, "client": None,
            })
        except Exception:  # noqa: BLE001
            log.debug("continuity: HUD say event failed", exc_info=True)
        return spoken

    # ------------------------------------------------------------------ optional presence / idle hooks
    async def on_presence(self, event: Event) -> dict[str, Any] | None:
        if not self.auto():
            return None
        new, old = event.data.get("state"), event.data.get("previous")
        if {new, old} != {"home", "away"}:
            return None
        if new == "home":
            return await self.to_desk(how="presence")
        return await self.to_phone(how="presence")

    async def on_device(self, event: Event) -> dict[str, Any] | None:
        if not self.auto():
            return None
        data = event.data or {}
        if data.get("kind") != "pc" or data.get("id") != "pc":
            return None
        active = (data.get("state") or {}).get("active")
        if active is False:
            return await self.to_phone(how="idle")
        if active is True and self.mode() == "pocket":
            return await self.to_desk(how="idle")
        return None


def _task_row(task: dict[str, Any]) -> dict[str, Any]:
    return {k: task.get(k) for k in ("id", "title", "state", "note", "next_action", "due", "question")
            if k in task}


def _loop_row(loop: dict[str, Any]) -> dict[str, Any]:
    return {k: loop.get(k) for k in ("id", "what", "who", "direction", "due", "status") if k in loop}


def _count_word(n: int) -> str:
    words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
    return words.get(n, str(n))
