"""Feature of the day: each morning one small chip on Today teaches one thing Basil can do that the user hasn't used.

("Try: 'Basil, I've got 20 minutes'.") Picked from what shipped most recently, skipping anything his own
messages show he already uses, and never the same feature twice. It's up from 5 AM until noon and gone after
one tap (the tap puts the words in the chat box for him to send or change). Nothing on the wall display.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

KEY = "featureday.log"
SHOW_FROM, SHOW_UNTIL = 5, 12
NOT_PEOPLE = ("autonomous", "briefing", "scheduler", "skill", "scout", "review", "hold")

CATALOG: list[dict[str, str]] = [
    {"key": "hold", "id": "21-hold-time-on-the-calendar", "say": "Basil, hold Saturday 2 to 4 for the LLC filing",
     "hint": "checks your calendar first, then waits for your OK", "used": r"\b(?:hold|block(?: out)?) (?:today|tomorrow|\w+day)\b"},
    {"key": "fits", "id": "21-what-fits-in-20-minutes", "say": "Basil, I've got 20 minutes",
     "hint": "the one thing that fits, then \"start\" for a focus block", "used": r"\b(?:i'?ve got|i have|got) \d+ min|what fits in"},
    {"key": "pin", "id": "21-pin-to-today", "say": "Pin that",
     "hint": "right after Basil answers: it stays on Today until morning", "used": r"\bpin (?:that|this|it)\b"},
    {"key": "readmail", "id": "21-read-me-that-email", "say": "Read me the American Airlines email",
     "hint": "who, when, the gist, then the email itself", "used": r"\bread me (?:the|that)\b"},
    {"key": "since", "id": "21-how-long-since", "say": "How long since I trained?",
     "hint": "from your own logs, with the date", "used": r"\bhow long since\b"},
    {"key": "free", "id": "21-free-time-finder", "say": "When am I free this weekend?",
     "hint": "your real calendar's open stretches", "used": r"\bwhen am i free\b|\bam i free\b|\bdo i have (?:an|a free) hour\b"},
    {"key": "showme", "id": "21-show-me", "say": "Show me the plan",
     "hint": "the screen you're holding jumps there", "used": r"^\W*(?:basil\W+)?show me\b"},
    {"key": "numbers", "id": "21-find-a-number", "say": "What's my AA confirmation?",
     "hint": "from your calendar and email, never a card number", "used": r"\bconfirmation (?:number|code)\b|\bwhat'?s my \w+ (?:confirmation|number|code)\b"},
    {"key": "stop_about", "id": "21-stop-telling-me-about-x", "say": "Stop telling me about Cash App",
     "hint": "mutes that topic; Us lists what's muted", "used": r"\bstop telling me about\b"},
    {"key": "undo", "id": "2-undo-the-last-thing", "say": "Basil, undo that",
     "hint": "puts back the last thing Basil did (never unlocks or opens)", "used": r"\bundo\b"},
    {"key": "status", "id": "2-status-by-voice", "say": "Basil, status",
     "hint": "the house, what needs you and what's next in one breath", "used": r"^\W*(?:basil\W+)?status\b"},
]


def pick(catalog: list[dict[str, str]], messages: list[str], shipped: dict[str, str], shown: set[str]) -> dict[str, str] | None:
    """The most recently shipped feature he hasn't used and hasn't been shown."""
    text = [m.lower() for m in messages]

    def used(entry: dict[str, str]) -> bool:
        rx = re.compile(entry["used"], re.I)
        return any(rx.search(m) for m in text)

    fresh = [e for e in catalog if e["key"] not in shown and not used(e)]
    fresh.sort(key=lambda e: shipped.get(e["id"], ""), reverse=True)  # newest first; never shipped-dated last
    return fresh[0] if fresh else None


class FeatureOfTheDay:
    def __init__(self, db: Any, clock: Any, roadmap: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.roadmap = roadmap

    def _log(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _messages(self) -> list[str]:
        try:
            rows = self.db.query("SELECT session, content FROM episodes WHERE role='user' ORDER BY id DESC LIMIT 3000")
        except Exception:  # noqa: BLE001
            return []
        return [str(r["content"]) for r in rows
                if not str(r["session"]).startswith("zz-") and str(r["session"]) not in NOT_PEOPLE]

    def _shipped(self) -> dict[str, str]:
        if self.roadmap is None:
            return {}
        try:
            return {r["id"]: r["at"] for r in self.roadmap.runs(limit=2000) if r.get("result") == "shipped"}
        except Exception:  # noqa: BLE001
            return {}

    def today(self) -> dict[str, Any]:
        now: datetime = self.clock.now()
        if not SHOW_FROM <= now.hour < SHOW_UNTIL:
            return {"show": False}
        log_ = self._log()
        day = now.date().isoformat()
        entry = log_.get(day)
        if entry is None:
            shown = {v.get("key") for v in log_.values()}
            chosen = pick(CATALOG, self._messages(), self._shipped(), shown)
            if chosen is None:
                return {"show": False}
            entry = {"key": chosen["key"], "dismissed": False}
            log_[day] = entry
            self.db.set_setting(KEY, json.dumps(log_))
        if entry.get("dismissed"):
            return {"show": False}
        feature = next((e for e in CATALOG if e["key"] == entry.get("key")), None)
        if feature is None:
            return {"show": False}
        return {"show": True, "key": feature["key"], "say": feature["say"], "hint": feature["hint"]}

    def dismiss(self) -> bool:
        log_ = self._log()
        day = self.clock.now().date().isoformat()
        if day not in log_:
            return False
        log_[day]["dismissed"] = True
        self.db.set_setting(KEY, json.dumps(log_))
        return True
