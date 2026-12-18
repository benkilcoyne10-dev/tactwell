"""One shared daily budget for everything Basil says or pushes on his own.

Default to silence (research nudge-budget-research): heads-ups, check-ins and other unasked lines share one
count a day, five by default (setting ``notify.daily_cap``). Past the cap a line isn't said: it waits in a list
for tomorrow's digest, lowest score first to be dropped if the list grows. The user's own words (reminders, notes),
urgent and safety kinds, a manual answer and the briefing itself are never counted or held.

State, in the settings table:
    notify.day_budget   {"day": "2026-12-15", "sent": [["heads_up", 0.7], ...]}
    notify.day_held     [{"day": "2026-12-15", "kind": "...", "text": "...", "score": 0.4}, ...]
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Callable

STATE, HELD, CAP_KEY = "notify.day_budget", "notify.day_held", "notify.daily_cap"
DEFAULT_CAP = 5
HELD_MAX = 20  # the digest stays short: the lowest-scored beyond this are dropped
NEVER = frozenset({"briefing", "brief", "morning", "morning_brief", "digest"})  # the briefing is never counted
SCORES = {"heads_up": 0.7, "checkin": 0.5, "scout": 0.3, "fresh_start": 0.4, "evening": 0.6, "budget": 0.5}


def rank(candidates: list[dict[str, Any]], cap: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split made-up or real candidates into (said today, waiting for tomorrow) by score, ties in arrival order."""
    order = sorted(range(len(candidates)), key=lambda i: (-float(candidates[i].get("score", 0.5)), i))
    keep = set(order[:max(0, cap)])
    return ([c for i, c in enumerate(candidates) if i in keep], [c for i, c in enumerate(candidates) if i not in keep])


class DayBudget:
    def __init__(self, db: Any, today: Callable[[], str] | None = None) -> None:
        self.db = db
        self._today = today or (lambda: datetime.fromtimestamp(time.time()).date().isoformat())

    def _load(self, key: str, default: Any) -> Any:
        try:
            data = json.loads(self.db.get_setting(key, "") or "")
        except (json.JSONDecodeError, TypeError):
            return default
        return data if isinstance(data, type(default)) else default

    def cap(self) -> int:
        try:
            return max(0, int(self.db.get_setting(CAP_KEY, "") or DEFAULT_CAP))
        except (TypeError, ValueError):
            return DEFAULT_CAP

    def sent_today(self) -> list[list[Any]]:
        state = self._load(STATE, {})
        return list(state.get("sent") or []) if state.get("day") == self._today() else []

    def counts(self, kind: str) -> bool:
        return kind not in NEVER

    def admit(self, kind: str, text: str, score: float | None = None) -> bool:
        """True: say it (and it's counted). False: it's over the cap and now waits for tomorrow's digest."""
        if not self.counts(kind):
            return True
        score = SCORES.get(kind, 0.5) if score is None else float(score)
        sent = self.sent_today()
        if len(sent) < self.cap():
            sent.append([kind, score])
            self.db.set_setting(STATE, json.dumps({"day": self._today(), "sent": sent}))
            return True
        held = [h for h in self._load(HELD, []) if isinstance(h, dict)]
        if not any(h.get("text") == text for h in held):
            held.append({"day": self._today(), "kind": kind, "text": text, "score": score})
            held = sorted(held, key=lambda h: -float(h.get("score", 0)))[:HELD_MAX]
            self.db.set_setting(HELD, json.dumps(held))
        return False

    def waiting(self) -> list[dict[str, Any]]:
        """What waits for the digest, best first."""
        held = [h for h in self._load(HELD, []) if isinstance(h, dict)]
        return sorted(held, key=lambda h: -float(h.get("score", 0)))

    def take_waiting(self) -> list[dict[str, Any]]:
        """Hand the waiting lines to the digest and clear the list."""
        held = self.waiting()
        self.db.set_setting(HELD, "[]")
        return held
