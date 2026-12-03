"""'Not useful' stretches the cooldown: the kinds of notice the user keeps dismissing are raised less often.

Two "not useful" taps on one kind within a week step that kind up a level; each level doubles how long Basil
waits after raising that kind before he raises it again (2 h, 4 h, 8 h … capped at 48 h). A "useful" tap
resets it, and Us lists every stretched kind with an undo. Urgent notices are never held back. Inside the
wait a notice is still recorded in the console, just not spoken or pushed.

State lives in the settings table:
    notify.cooldown    {"heads_up": {"level": 2, "changed": ts}}
    notify.last_raised {"heads_up": ts}
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

STATE = "notify.cooldown"
RAISED = "notify.last_raised"
WEEK_S = 7 * 86400
BASE_S = 3600  # level 1 waits twice this
CAP_S = 48 * 3600
STEP = 2  # dismissals within a week per level

NAMES = {"heads_up": "Heads-ups", "checkin": "Check-ins", "evening": "The evening look-ahead", "note": "Notes",
         "reminder": "Reminder nudges", "scout": "GitHub scout finds", "fresh_start": "The daily next step",
         "presence": "Arrive/leave notes", "budget": "Budget notes", "burst": "Combined notices",
         "focus": "Focus summaries", "flight": "Flight summaries"}


def wait_for(level: int) -> int:
    return 0 if level <= 0 else min(CAP_S, BASE_S * 2 ** level)


def span(seconds: float) -> str:
    hours = round(seconds / 3600)
    return f"{hours} h" if hours < 24 else f"{hours // 24} day{'s' if hours // 24 != 1 else ''}"


class Cooldowns:
    def __init__(self, db: Any, now: Callable[[], float] = time.time) -> None:
        self.db = db
        self._now = now

    def _load(self, key: str) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(key, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def level(self, kind: str) -> int:
        return int((self._load(STATE).get(kind) or {}).get("level") or 0)

    def wait_s(self, kind: str) -> int:
        return wait_for(self.level(kind))

    def record(self, kind: str, outcome: str) -> dict[str, Any]:
        """A useful/not-useful tap. Returns the kind's state after it."""
        state = self._load(STATE)
        entry = dict(state.get(kind) or {"level": 0, "changed": 0})
        now = self._now()
        if outcome == "acted":
            state[kind] = {"level": 0, "changed": now}  # remembered: earlier "not useful" taps no longer count
            self.db.set_setting(STATE, json.dumps(state))
            return {"kind": kind, "level": 0, "wait_s": 0, "changed": False}
        if outcome != "dismissed":
            raise ValueError("outcome must be acted or dismissed")
        since = max(now - WEEK_S, float(entry.get("changed") or 0))
        # taps after the last step only (strictly: the tap that caused the step doesn't count twice)
        rows = self.db.query("SELECT COUNT(*) AS n FROM notice_feedback WHERE kind=? AND outcome='dismissed' AND ts>?",
                             (kind, since)) if self._has_feedback() else []
        dismissed = int(rows[0]["n"]) if rows else 0
        changed = False
        if dismissed >= STEP and wait_for(int(entry["level"])) < CAP_S:
            entry = {"level": int(entry["level"]) + 1, "changed": now}
            state[kind] = entry
            self.db.set_setting(STATE, json.dumps(state))
            changed = True
        return {"kind": kind, "level": int(entry["level"]), "wait_s": wait_for(int(entry["level"])), "changed": changed}

    def _has_feedback(self) -> bool:
        return bool(self.db.query("SELECT name FROM sqlite_master WHERE type='table' AND name='notice_feedback'"))

    def reset(self, kind: str) -> bool:
        state = self._load(STATE)
        if not (state.get(kind) or {}).get("level"):
            return False
        state[kind] = {"level": 0, "changed": self._now()}
        self.db.set_setting(STATE, json.dumps(state))
        return True

    def cooling(self, kind: str) -> float:
        """Seconds left before ``kind`` may be raised again (0 = go ahead)."""
        wait = self.wait_s(kind)
        if not wait:
            return 0.0
        last = float(self._load(RAISED).get(kind) or 0)
        return max(0.0, last + wait - self._now())

    def raised(self, kind: str) -> None:
        data = self._load(RAISED)
        data[kind] = self._now()
        self.db.set_setting(RAISED, json.dumps(data))

    def listing(self) -> list[dict[str, Any]]:
        out = []
        for kind, entry in sorted(self._load(STATE).items()):
            level = int((entry or {}).get("level") or 0)
            if level <= 0:
                continue
            wait = wait_for(level)
            out.append({"kind": kind, "name": NAMES.get(kind, kind.replace("_", " ").capitalize()), "level": level,
                        "wait_s": wait, "wait": span(wait), "since": float(entry.get("changed") or 0),
                        "cooling_s": round(self.cooling(kind))})
        return out
