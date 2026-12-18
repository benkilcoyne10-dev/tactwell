"""A kind's bar rises after three dismissals in a row (research nudge-budget-research: default to silence).

When the user dismisses three notices of one kind in a row without acting on any, that kind needs a higher
relevance score (``BAR``) for a week; lines under it are recorded in the console, not spoken or pushed. One
"useful" tap on that kind lifts the bar at once. Urgent notices are never held back (the caller skips them).

State, in the settings table:
    notify.rising_bar   {"heads_up": {"since": ts, "until": ts}}
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

from ..nagfilter import relevance

STATE = "notify.rising_bar"
STREAK = 3
BAR = 0.6  # the relevance a line needs while its kind's bar is up (nagfilter.FLOOR is 0.3)
WEEK_S = 7 * 86400


class RisingBars:
    def __init__(self, db: Any, now: Callable[[], float] = time.time) -> None:
        self.db = db
        self._now = now

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(STATE, "{}") or "{}")
        except (json.JSONDecodeError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _active(self, kind: str) -> dict[str, Any] | None:
        entry = self._load().get(kind)
        return entry if isinstance(entry, dict) and float(entry.get("until") or 0) > self._now() else None

    def record(self, kind: str, outcome: str) -> dict[str, Any]:
        """After a tap was saved to notice_feedback: raise the kind's bar on a third dismissal in a row, lift it on an act."""
        state = self._load()
        if outcome == "acted":
            changed = state.pop(kind, None) is not None
            if changed:
                self.db.set_setting(STATE, json.dumps(state))
            return {"kind": kind, "raised": False, "lifted": changed}
        if outcome != "dismissed" or self._active(kind):
            return {"kind": kind, "raised": False, "lifted": False}
        rows = self.db.query("SELECT outcome FROM notice_feedback WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, STREAK))
        if len(rows) < STREAK or any(r["outcome"] != "dismissed" for r in rows):
            return {"kind": kind, "raised": False, "lifted": False}
        now = self._now()
        state[kind] = {"since": now, "until": now + WEEK_S}
        self.db.set_setting(STATE, json.dumps(state))
        return {"kind": kind, "raised": True, "lifted": False, "bar": BAR, "until": now + WEEK_S}

    def blocks(self, kind: str, text: str, score: float | None = None) -> bool:
        """True when ``kind``'s bar is up and the line scores under it (``score`` if the caller has one, else read from the text)."""
        if not self._active(kind):
            return False
        return (relevance(text) if score is None else float(score)) < BAR

    def reset(self, kind: str) -> bool:
        state = self._load()
        if state.pop(kind, None) is None:
            return False
        self.db.set_setting(STATE, json.dumps(state))
        return True

    def listing(self) -> list[dict[str, Any]]:
        from .cooldown import NAMES

        out = []
        for kind, entry in sorted(self._load().items()):
            if not self._active(kind):
                continue
            until = float(entry["until"])
            out.append({"kind": kind, "name": NAMES.get(kind, kind.replace("_", " ").capitalize()), "bar": BAR,
                        "since": float(entry.get("since") or 0), "until": until,
                        "days_left": max(1, round((until - self._now()) / 86400)),
                        "reason": f"You dismissed {STREAK} in a row without acting, so these need more to say for a week."})
        return out
