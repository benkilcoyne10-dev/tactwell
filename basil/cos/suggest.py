"""Context suggestions: up to three one-tap next moves for Today, computed locally (no model call).

Every suggestion names a concrete thing from the user's own data (a calendar block, a promise with a person,
the plan's next step), never a generic nudge, so it passes the smarter-not-naggy rule. Order: something
starting now, a promise that's due, an email waiting on his reply, a lift the watch saw that the Train habit
missed, then the plan's next step. A suggestion with an ``action`` is done in one tap; the rest open a tab.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from ..redact import strip_street_address

SOON_MIN = 30


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


LIFT_WORDS = ("strength", "lift", "weight", "gym", "crossfit", "hiit", "training")


def _sender(raw: str) -> str:
    """'Dana Diaz <dana@example.org>' → 'Dana Diaz'; a bare address → its name part."""
    s = re.sub(r"\s*<[^>]+>\s*$", "", str(raw or "")).strip().strip('"')
    if "@" in s:
        s = s.split("@", 1)[0].replace(".", " ").title()
    return s


def lift_to_log(today: date, workouts: list[dict[str, Any]], habit_done_yesterday: bool | None) -> dict[str, Any] | None:
    """A strength session the watch recorded yesterday that the Train habit doesn't show yet. Demo rows never count."""
    if habit_done_yesterday is None or habit_done_yesterday:
        return None
    y = (today - timedelta(days=1)).isoformat()
    for w in workouts:
        if str(w.get("date")) != y or str(w.get("source") or "") == "demo":
            continue
        kind = str(w.get("kind") or "").lower().replace("_", " ")
        if any(k in kind for k in LIFT_WORDS):
            return w
    return None


def suggestions(now: datetime, *, events: list[dict[str, Any]], loops: list[dict[str, Any]],
                next_step: dict[str, Any] | None, inbox: list[dict[str, Any]] | None = None,
                lift: dict[str, Any] | None = None, habit_key: str = "train",
                limit: int = 3) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    # 1. a block on the calendar that is live or starts within 30 minutes
    for ev in sorted(events, key=lambda e: str(e.get("start") or "")):
        if ev.get("all_day"):
            continue
        s, e = _parse(ev.get("start") or ""), _parse(ev.get("end") or "")
        if not s or not e:
            continue
        n = now if s.tzinfo is None else now.astimezone(s.tzinfo) if now.tzinfo else now.replace(tzinfo=s.tzinfo)
        mins = (s - n).total_seconds() / 60
        if s <= n < e or 0 <= mins <= SOON_MIN:
            when = "now" if s <= n else f"in {max(1, round(mins))} min"
            out.append({"key": f"event:{ev.get('id', '')}{ev.get('start')}", "icon": "calendar",
                        "text": f"Start {strip_street_address(str(ev.get('title') or 'the next block'))}",
                        "detail": when, "tab": "Today"})
            break
    # 2. a promise the user owes someone that's due today or overdue
    today = now.date()
    for lp in loops:
        if lp.get("direction") != "i_owe" or not lp.get("due"):
            continue
        try:
            left = (date.fromisoformat(str(lp["due"])[:10]) - today).days
        except ValueError:
            continue
        if left <= 0:
            who = str(lp.get("who") or "").strip()
            text = f"{lp.get('what')}" + (f" for {who}" if who else "")
            out.append({"key": f"loop:{lp['id']}", "icon": "send", "text": text,
                        "detail": "due today" if left == 0 else f"{-left} d past date", "tab": "Open loops"})
            break
    # 3. an email that needs the user's reply (triaged as reply_needed), by the sender's name
    for item in inbox or []:
        if item.get("kind") != "reply_needed":
            continue
        who = _sender(item.get("sender") or item.get("from") or "")
        if not who:
            continue
        out.append({"key": f"reply:{item.get('msg_id', '')}", "icon": "send", "text": f"Reply to {who}",
                    "detail": str(item.get("summary") or "")[:90], "tab": "Inbox"})
        break
    # 4. a lift the watch recorded yesterday that the Train habit doesn't show: one tap ticks it
    if lift:
        y = (now.date() - timedelta(days=1)).isoformat()
        mins = lift.get("duration_min")
        kind = str(lift.get("kind") or "strength").replace("_", " ")
        detail = f"watch logged {kind}" + (f" · {round(float(mins))} min" if mins else "")
        out.append({"key": f"lift:{y}", "icon": "gym", "text": "Log yesterday's lift", "detail": detail,
                    "tab": "Health", "action": {"post": f"/api/habits/{habit_key}", "body": {"day": y, "done": True}}})
    # 5. the plan's next step, as its first physical action
    if next_step and next_step.get("first_action"):
        out.append({"key": f"plan:{next_step.get('key', '')}", "icon": "walk", "text": str(next_step["first_action"]),
                    "detail": str(next_step.get("title") or ""), "tab": "Fresh start"})
    return out[:limit]
