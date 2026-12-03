"""Inactivity check-in: one gentle line when the plan has gone quiet during a crunch.

A crunch is the school board filing window (Dec 1 → Jan 5 5 PM, while forms are still unfiled) or a Fresh
Start step that's overdue or due within two days. On a quiet week this says nothing at all. When the user hasn't
touched the plan for 3+ days inside a crunch, Today gets one chip: how long it's been, what the clock says,
and the smallest next step, picked from his own data (the clerk's unanswered question, the signature pace,
the next unfiled form, or the plan's next first action, or the first step of a saved "make it smaller"
split). It's a chip, not a spoken notice, and the line is the same all day, so it never repeats itself.

"Touched" means anything the user recorded: a plan step marked, a signature sheet logged, a clerk answer saved, a
form's status changed. All local, no model call.
"""
from __future__ import annotations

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
    def __init__(self, clock: Any, fresh: Any = None, candidacy: Any = None, smaller: Any = None) -> None:
        self.clock = clock
        self.fresh = fresh
        self.candidacy = candidacy
        self.smaller = smaller  # Breakdown: a saved split's first step beats a vague title

    # ------------------------------------------------------------------ signals
    def last_touch(self) -> datetime | None:
        tz = self.clock.now().tzinfo
        seen: list[datetime] = []
        if self.fresh is not None and getattr(self.fresh, "available", False):
            seen += [d for i in self.fresh.items() if (d := _as_dt(i.get("updated_at"), tz))]
        if self.candidacy is not None:
            seen += [d for s in self.candidacy.sheets() if (d := _as_dt(s.get("date"), tz))]
            clerk = getattr(self.candidacy, "clerk", None)
            if clerk is not None:
                seen += [d for a in clerk.answers().values() if isinstance(a, dict) and (d := _as_dt(a.get("at"), tz))]
                seen += [d for f in clerk.forms()["items"] if (d := _as_dt(f.get("updated"), tz))]
        now = self.clock.now()
        seen = [d for d in seen if d <= now]
        return max(seen) if seen else None

    def crunch(self) -> dict[str, Any] | None:
        """What makes this a crunch, and when it started; None on a quiet week."""
        now = self.clock.now()
        if self.candidacy is not None:
            from .clerk import MOVE_IN

            kit = self.candidacy.kit()
            if kit.get("window_open") and kit["forms"]["filed"] < kit["forms"]["total"]:
                return {"kind": "candidacy", "kit": kit,
                        "since": datetime.combine(MOVE_IN, datetime.min.time(), tzinfo=now.tzinfo),
                        "clock": kit["left"]}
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
        if crunch["kind"] == "candidacy":
            kit = crunch["kit"]
            clerk = self.candidacy.clerk
            if kit.get("required_min") is None:
                return "call the district clerk and ask question 1, the signature range"
            if kit.get("under_buffer"):
                pace = f", about {kit['per_day']} a day to stay on pace" if kit.get("per_day") else ""
                return f"log one filled sheet ({kit['target'] - kit['collected']} signatures to the buffer{pace})"
            todo = [f for f in clerk.forms()["items"] if f["status"] == "todo"]
            if todo:
                f = todo[0]
                return f"fill the {f['name']}" + (f" ({f['form']})" if f.get("form") else "")
            unfiled = [f for f in clerk.forms()["items"] if f["status"] != "filed"]
            if unfiled:
                return f"drop the {unfiled[0]['name'].lower()} off with the clerk"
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
