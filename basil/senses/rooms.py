"""Where someone probably is right now, and whether the house is asleep. Nothing here is stored.

The small interface other parts may use (``basil.senses.room_now()``; every answer is a plain dict)::

    {"room": "kitchen" | None,        # the likeliest room, never who
     "sure": "sure" | "probably" | "unknown",
     "confidence": 0.0 to 1.0,
     "why": "motion",                  # voice | light | motion
     "asleep": False,                  # hold anything that isn't urgent
     "since": 1765900000.0 | None}     # when that evidence was seen

Only being heard in a room makes it "sure". Motion can be a cat and a light can be left on, so those are "probably".
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

# evidence -> (how much it says, minutes until it says half as much)
WEIGHT = {"voice": (1.0, 6.0), "light": (0.7, 8.0), "motion": (0.6, 5.0)}
STILL_ON = 0.6  # motion that hasn't stopped
ENOUGH = 0.3  # below this there's no guess
SETTLED_MIN = 15  # dark and quiet this long before the house counts as asleep
EARLY_H, LATE_H = 2, 3  # asleep can start this long before quiet hours and last this long after them
STUCK_H = 2  # motion that never ends is a stuck sensor


class RoomSense:
    def __init__(self, now: Callable[[], datetime], quiet_hours: Callable[[datetime], bool]) -> None:
        self.now, self.quiet_hours = now, quiet_hours
        self.clear()

    def clear(self) -> None:
        self.seen: dict[str, dict[str, datetime]] = {}  # room -> evidence -> when
        self.moving: dict[str, datetime] = {}  # rooms with motion on, since when
        self.lit: dict[str, bool] = {}
        self.pc_active = False
        self.stirred: datetime | None = None  # the last thing only an awake person does
        self.mode = ""
        self.away = False
        self._slept = False

    def light_is(self, room: str, on: bool) -> None:
        """How a light was when senses started: not something anyone just did."""
        self.lit[room] = on

    def event(self, kind: str, key: str, state: str, by: str) -> None:
        now = self.now()
        if kind == "light":
            self.lit[key] = state == "on"
            if by in ("person", "undo"):
                self.seen.setdefault(key, {})["light"] = now
                if state == "on":
                    self.stirred = now
        elif kind == "motion":
            if state == "on":
                self.moving[key] = now
            elif self.moving.pop(key, None) is None:
                return
            if state != "lost":
                self.seen.setdefault(key, {})["motion"] = now
        elif kind == "door":
            self.stirred = now
        elif kind == "pc":
            self.pc_active = state == "active"
            if self.pc_active:
                self.stirred = now
        elif kind == "presence":
            self.away = state == "away"
            if self.away:
                self.seen.clear()

    def heard(self, room: str, ago: float = 0.0) -> None:
        at = self.now() - timedelta(seconds=ago)
        self.seen.setdefault(room, {})["voice"] = at
        self.stirred = max(at, self.stirred or at)

    # ------------------------------------------------------------------ asleep
    def asleep(self) -> bool:
        """Dark, nobody doing anything, at night. One cat crossing a dark room doesn't wake the house; a light, a
        door, a voice or the PC does. Once asleep it lasts past quiet hours, until someone stirs."""
        now = self.now()
        if self.away:
            self._slept = False
        elif self.mode == "night":
            self._slept = True
        else:
            near = self.quiet_hours(now) or self.quiet_hours(now + timedelta(hours=EARLY_H)) \
                or self._slept and self.quiet_hours(now - timedelta(hours=LATE_H))
            still = self.stirred is None or now - self.stirred >= timedelta(minutes=SETTLED_MIN)
            # nothing is known about a house with no lights to see and nothing heard yet
            self._slept = bool(near and still and self.lit and not any(self.lit.values()) and not self.pc_active
                               and (self._slept or self._busy_rooms() < 2))
        return self._slept

    def _busy_rooms(self) -> int:
        """Rooms with motion in the last while: several at once in a dark house is someone still up."""
        now = self.now()
        return sum(now - e["motion"] < timedelta(minutes=SETTLED_MIN) for e in self.seen.values() if "motion" in e)

    # ------------------------------------------------------------------ which room
    def room(self) -> dict[str, Any]:
        now = self.now()
        scores: dict[str, tuple[float, str, datetime]] = {}
        for room, evidence in self.seen.items():
            total, best = 0.0, (0.0, "", now)
            for what, at in evidence.items():
                weight, half = WEIGHT[what]
                began = self.moving.get(room) if what == "motion" else None
                live = began is not None and now - began < timedelta(hours=STUCK_H)
                if began is not None and not live:
                    continue
                worth = STILL_ON if live else weight * 0.5 ** ((now - at).total_seconds() / 60 / half)
                total = 1 - (1 - total) * (1 - worth)  # two weak signs together say more than one
                best = max(best, (worth, what, now if live else at))
            scores[room] = (total, best[1], best[2])
        out: dict[str, Any] = {"room": None, "sure": "unknown", "confidence": 0.0, "why": "", "asleep": self.asleep(),
                               "since": None}
        if self.away or not scores:
            return out
        room, (score, why, at) = max(scores.items(), key=lambda kv: kv[1][0])
        rest = sum(s for r, (s, _, _) in scores.items() if r != room)
        confidence = round(score * score / (score + rest), 2) if score else 0.0  # people in two rooms: less sure of one
        if confidence < ENOUGH:
            return out
        sure = why == "voice" and confidence >= 0.7
        return {**out, "room": room, "sure": "sure" if sure else "probably", "confidence": confidence, "why": why,
                "since": at.timestamp()}
