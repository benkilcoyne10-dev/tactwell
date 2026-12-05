"""Inactivity check-in: one gentle line when the plan has gone quiet during a crunch.

A crunch is a filing window that's open with forms still unfiled, or a Fresh
Start step that's overdue or due within two days. On a quiet week this says nothing at all. When the user hasn't
touched the plan for 3+ days inside a crunch, Today gets one chip: how long it's been, what the clock says,
and the smallest next step, picked from his own data (the plan's next first action, or the first step of a saved
"make it smaller" split). It's a chip, not a spoken notice, and the line is the same all day, so it never repeats itself.

"Touched" means anything the user recorded: a plan step marked or a form's status changed. All local, no model call.
"""
from __future__ import annotations

from ._extra import extra

from datetime import date, datetime, timedelta
from typing import Any

IDLE_DAYS = 3
PLAN_SOON = 2  # a plan step due within this many days (or overdue) makes it a crunch


def _as_dt(value: Any, tz: Any) -> datetime | None:
    """A float epoch, an ISO datetime or an ISO date, as an aware datetime."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(float(value), tz)
        text = str(value)
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), datetime.min.time(), tzinfo=tz)
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=tz)
    except (ValueError, OSError, OverflowError, TypeError):
        return None


def _lower_first(text: str) -> str:
    text = text.strip().rstrip(".")
    return text[:1].lower() + text[1:] if text[:2] != text[:2].upper() else text


class InactivityCheck:
    def __init__(self, clock: Any, fresh: Any = None, filing: Any = None, smaller: Any = None) -> None:
        self.clock = clock
        self.fresh = fresh
        self.filing = filing
        self.smaller = smaller  # Breakdown: a saved split's first step beats a vague title

    # ------------------------------------------------------------------ signals
    def last_touch(self) -> datetime | None:
        tz = self.clock.now().tzinfo
        seen: list[datetime] = []
        if self.fresh is not None and getattr(self.fresh, "available", False):
            seen += [d for i in self.fresh.items() if (d := _as_dt(i.get("updated_at"), tz))]
        if self.filing is not None:
            seen += extra("inactivity.touch", lambda filing, tz: [])(self.filing, tz)
        now = self.clock.now()
        seen = [d for d in seen if d <= now]
        return max(seen) if seen else None

    def crunch(self) -> dict[str, Any] | None:
        """What makes this a crunch, and when it started; None on a quiet week."""
        now = self.clock.now()
        if self.filing is not None:
            found = extra("inactivity.crunch", lambda filing, now: None)(self.filing, now)
            if found:
                return found
        if self.fresh is not None and getattr(self.fresh, "available", False):
            hot = [i for i in self.fresh.open_items() if i.get("days_left") is not None and i["days_left"] <= PLAN_SOON]
            if hot:
                item = hot[0]
                left = item["days_left"]
                due = datetime.combine(date.fromisoformat(item["due"]), datetime.min.time(), tzinfo=now.tzinfo)
                clock = (f"{item['title']} is {-left} day{'s' if left != -1 else ''} past its date" if left < 0 else
                         f"{item['title']} is due {'today' if left == 0 else 'tomorrow' if left == 1 else f'in {left} days'}")
                return {"kind": "plan", "item": item, "since": due - timedelta(days=7), "clock": clock}
        return None

    def smallest_step(self, crunch: dict[str, Any]) -> str:
        if self.filing is not None:
            step = extra("inactivity.step", lambda filing, crunch: "")(self.filing, crunch)
            if step:
                return step
        item = crunch.get("item") or (self.fresh.next() if self.fresh is not None and
                                      getattr(self.fresh, "available", False) else None)
        if not item:
            return ""
        if self.smaller is not None:
            # the HUD saves plan splits under "plan:<key>" (FreshStart.tsx → SmallerSteps)
            hit = self.smaller.cached(item["title"], f"plan:{item['key']}" if item.get("key") else "")
            if hit and hit.get("steps"):
                s = hit["steps"][0]
                return f"{_lower_first(s['text'])} ({s['minutes']} min)"
        if item.get("first_action"):
            return _lower_first(item["first_action"])
        return _lower_first(item["title"])

    # ------------------------------------------------------------------ the line
    def check(self) -> dict[str, Any] | None:
        crunch = self.crunch()
        if crunch is None:
            return None
        now = self.clock.now()
        last = self.last_touch()
        since = max(last, crunch["since"]) if last else crunch["since"]
        idle = (now.date() - since.date()).days
        if idle < IDLE_DAYS:
            return None
        step = self.smallest_step(crunch)
        if not step:
            return None
        quiet = f"{idle} days since the plan moved" if last and last >= crunch["since"] else \
            f"Nothing logged in {idle} days"
        text = f"{quiet} · {crunch['clock']} · smallest step: {step}"
        return {"key": f"idle:{crunch['kind']}:{now:%Y-%m-%d}", "kind": "checkin", "icon": "walk", "tone": "",
                "text": text, "short": f"Smallest step: {step}", "idle_days": idle, "step": step,
                "rank": 4, "urgent": False}
