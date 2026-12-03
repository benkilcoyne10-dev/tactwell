"""Overwhelm mode: when too much is waiting (Needs you > 5) or it's a crunch week, Today collapses to one card,
the single next thing, with everything else one tap away ("show everything").

It turns on by itself (``auto``) and the user can force it for the rest of the day: "on" when he says he's
overwhelmed, "off" when he wants the full deck back. The override expires at midnight so it never sticks.
Everything here is pure (counts, crunch, the pick) apart from the small settings-backed override, so it runs
on every /api/today refresh without a model call.

The one card never carries a generic line: it's always a real item from the user's own data (a promise he made,
a question Basil is waiting on, an email, the plan step), with why it's first.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any

log = logging.getLogger(__name__)
KEY = "overwhelm.override"
NEEDS_THRESHOLD = 5  # more than this many waiting turns it on
CRUNCH_DAYS = 3  # a key date this close makes it a crunch week
BUSY_EVENTS = 5  # this many timed events today is a crunch day too


def needs_count(*, proposals: int = 0, tasks_waiting: int = 0, reminders: int = 0, loops_overdue: int = 0,
                urgent_heads_up: int = 0) -> int:
    """Everything on the user's plate that needs him, counted the same way the Needs you card does."""
    return max(0, proposals) + max(0, tasks_waiting) + max(0, reminders) + max(0, loops_overdue) + max(0, urgent_heads_up)


def crunch_reason(today: date, keydates: list[dict[str, Any]], events: list[dict[str, Any]]) -> str:
    """Why this is a crunch week, from real dates, or "" when it isn't."""
    close = sorted((k for k in keydates if 0 <= int(k.get("days_left", 99)) <= CRUNCH_DAYS),
                   key=lambda k: int(k["days_left"]))
    if close:
        k = close[0]
        left = int(k["days_left"])
        when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
        # a key date isn't always a deadline ("nomination papers can start circulating"), so never "is due"
        return f"the date “{k['title']}” is {when}"
    from .flying import FLIGHT_RE

    # flight legs aren't things to do (the travel card handles them), so a travel day isn't "packed" by them
    timed = [e for e in events if not e.get("all_day") and str(e.get("start", ""))[:10] == today.isoformat()
             and not FLIGHT_RE.search(str(e.get("title") or ""))]
    if len(timed) >= BUSY_EVENTS:
        return f"{len(timed)} things on the calendar today"
    return ""


def pick_one(*, today: date, loops_overdue: list[dict[str, Any]], tasks_waiting: list[dict[str, Any]],
             inbox_top: list[dict[str, Any]], fresh_next: dict[str, Any] | None,
             reminders: list[dict[str, Any]], crunch: str = "") -> dict[str, Any] | None:
    """The single next thing, with why it's first. Order: a promise already late (someone is waiting on the user),
    the plan step when it's due within a day, a question Basil is blocked on, the top email, the plan step,
    then the next reminder."""
    def plan(m: dict[str, Any], why: str) -> dict[str, Any]:
        return {"kind": "plan", "key": m["key"], "icon": "walk", "title": m["title"],
                "first_action": m.get("first_action") or "", "minutes": int(m.get("minutes") or 0),
                "why": why, "tab": "Fresh start", "action": {"post": f"/api/fresh-start/{m['key']}",
                                                            "body": {"status": "done"}}}

    if loops_overdue:
        lp = loops_overdue[0]
        who = str(lp.get("who") or "").strip()
        late = ""
        try:
            late_days = (today - date.fromisoformat(str(lp.get("due", ""))[:10])).days
            late = "due today" if late_days <= 0 else f"{late_days} d past its date"
        except ValueError:
            late = "past its date"
        title = str(lp.get("what") or "")
        if lp.get("direction") == "owed_to_me":
            why = f"{who or 'they'} owe{'' if not who else 's'} you this and it's {late}"
            title = f"Chase {who}: {title}" if who else f"Chase: {title}"
        else:
            why = f"you told {who} and it's {late}" if who else f"a promise that's {late}"
        return {"kind": "loop", "key": f"loop:{lp['id']}", "icon": "send", "title": title,
                "first_action": "", "minutes": 0, "why": why, "tab": "Open loops",
                "action": {"post": f"/api/loops/{lp['id']}/close", "body": {"status": "closed"}}}
    if fresh_next and fresh_next.get("days_left") is not None and int(fresh_next["days_left"]) <= 1:
        left = int(fresh_next["days_left"])
        why = (f"{-left} d past date" if left < 0 else "due today" if left == 0 else "due tomorrow")
        return plan(fresh_next, f"the plan step {why}")
    if tasks_waiting:
        t = tasks_waiting[0]
        return {"kind": "task", "key": f"task:{t['id']}", "icon": "tasks", "title": str(t.get("title") or ""),
                "first_action": str(t.get("question") or ""), "minutes": 0,
                "why": "Basil is waiting on your answer to keep going", "tab": "Open loops"}
    if inbox_top:
        i = inbox_top[0]
        sender = str(i.get("from") or "").split("<")[0].strip().strip('"') or "someone"
        return {"kind": "mail", "key": f"mail:{i['msg_id']}", "icon": "send", "title": f"Reply to {sender}",
                "first_action": str(i.get("summary") or ""), "minutes": 0, "msg_id": i["msg_id"],
                "why": "the email that needs you most", "tab": "Inbox"}
    if fresh_next:
        return plan(fresh_next, crunch or "the next step in the plan")
    if reminders:
        r = reminders[0]
        return {"kind": "reminder", "key": f"reminder:{r['id']}", "icon": "moon", "title": str(r.get("text") or ""),
                "first_action": "", "minutes": 0, "due": r.get("due"), "why": "your next reminder",
                "tab": "Open loops"}
    return None


class Overwhelm:
    """Auto by default; the user's "on" or "off" holds until midnight."""

    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock

    def override(self) -> str:
        raw = self.db.get_setting(KEY, "") or ""
        if not raw:
            return "auto"
        try:
            data = json.loads(raw)
            if data.get("day") == self.clock.now().date().isoformat() and data.get("mode") in ("on", "off"):
                return str(data["mode"])
        except (ValueError, TypeError, AttributeError):
            log.warning("ignoring a malformed overwhelm override")
        return "auto"

    def set(self, mode: str) -> str:
        mode = str(mode or "auto").lower()
        if mode not in ("on", "off", "auto"):
            raise ValueError("mode is on, off or auto")
        if mode == "auto":
            self.db.set_setting(KEY, "")
        else:
            self.db.set_setting(KEY, json.dumps({"mode": mode, "day": self.clock.now().date().isoformat()}))
        return mode

    def state(self, *, needs: int, crunch: str, one: dict[str, Any] | None) -> dict[str, Any]:
        mode = self.override()
        auto_reason = ""
        if needs > NEEDS_THRESHOLD:
            auto_reason = f"{needs} things are waiting on you"
        elif crunch:
            auto_reason = crunch
        if mode == "on":
            active, reason = True, "you asked for one thing at a time"
        elif mode == "off":
            active, reason = False, ""
        else:
            active, reason = bool(auto_reason), auto_reason
        # nothing to hand him means nothing to collapse to: never an empty "one thing" card
        if one is None:
            active = False
        return {"active": active, "mode": mode, "reason": reason, "auto_reason": auto_reason,
                "needs": needs, "one": one if active else None, "rest": max(0, needs - 1) if active else 0}


def register_overwhelm_tools(registry: Any, overwhelm: Overwhelm) -> None:
    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        mode = overwhelm.set(str(a.get("mode") or "on"))
        notes = {"on": "Today now shows one card: the single next thing. Say so in one short line, warmly, no lecture.",
                 "off": "Today shows everything again for the rest of the day. Confirm in a few words.",
                 "auto": "Overwhelm mode is back to automatic. Confirm in a few words."}
        return {"mode": mode, "note": notes[mode]}

    registry.register(Tool(
        "overwhelm_mode",
        "Overwhelm mode for the Today screen: 'on' collapses Today to one card, the single next thing, for the "
        "rest of today; 'off' brings the full deck back for today; 'auto' lets Basil decide (on when more than "
        "5 things wait or a deadline is within 3 days). Use for 'I'm overwhelmed', 'just tell me one thing', "
        "'show me everything'.",
        obj_schema({"mode": {"type": "string", "enum": ["on", "off", "auto"]}}, ["mode"]),
        run, category="cos"))
