"""What kind of day it is, for the Today greeting: "Good morning, the user. Travel day."

The one thing that makes today different, most important first: his birthday, move-in day, a travel day (a
flight on the real calendar today), a deadline day (a key date, or a plan step or assignment due today), then
Friday. A few words only, and only from real data: the demo calendar never makes a travel day, and an ordinary
Tuesday gets no label at all.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

_FLIGHT = re.compile(r"\bflights?\b|\b(?:AA|UA|DL|WN|AS|B6|F9|NK)\s?\d{2,4}\b", re.I)


def _starts_on(ev: dict[str, Any], day: date, tz: Any) -> bool:
    text = str(ev.get("start") or "")
    if len(text) <= 10:
        return False
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    if moment.tzinfo is not None and tz is not None:
        moment = moment.astimezone(tz)
    return moment.date() == day


def day_kind(today: date, *, events: list[dict[str, Any]] | None = None, tz: Any = None, moved_in: str = "",
             deadlines: list[str] | None = None, birthday: str = "") -> dict[str, str] | None:
    if birthday and birthday[-5:] == today.strftime("%m-%d"):
        return {"key": "birthday", "text": "Happy birthday."}
    if moved_in and moved_in[:10] == today.isoformat():
        return {"key": "move_in", "text": "Move-in day."}
    if any(not ev.get("all_day") and _FLIGHT.search(str(ev.get("title") or "")) and _starts_on(ev, today, tz)
           for ev in events or []):
        return {"key": "travel", "text": "Travel day."}
    if deadlines:
        return {"key": "deadline", "text": "Deadline day."}
    if today.weekday() == 4:
        return {"key": "friday", "text": "Friday."}
    return None


def deadlines_today(today: date, fresh: Any = None, keydates: Any = None) -> list[str]:
    """Titles of what's due today: key dates and Fresh Start steps still to do."""
    out: list[str] = []
    if keydates is not None:
        try:
            out += [str(k["title"]) for k in keydates.upcoming(0) if k.get("date") == today.isoformat()]
        except Exception:  # noqa: BLE001
            pass
    if fresh is not None and getattr(fresh, "available", False):
        out += [str(i["title"]) for i in fresh.open_items() if str(i.get("due") or "") == today.isoformat()]
    return out
