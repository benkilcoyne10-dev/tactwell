"""Coaching times to offer a lead: the user says their coaching hours once ("my coaching hours are Tuesdays and Thursdays
4 to 7"), and Basil picks open hour-long slots inside them from his real calendar, as a line he can paste into a
reply, with his booking link if he gave one. Plain code. Nothing is sent, booked or put on the calendar.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, time, timedelta
from typing import Any

from .weekend import _clock, free_blocks

log = logging.getLogger(__name__)
HOURS, LINK = "booking.hours", "booking.link"  # {"1": ["16:00", "19:00"]}, weekday 0 = Monday
SESSION = timedelta(hours=1)
OFFER = 3
DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?"
_DAYS = rf"(?P<days>{_DAY}(?:(?:,? and |, ?){_DAY})*|weekdays|weekends)"
_T = r"(?:noon|\d{1,2}(?::\d{2})?(?: ?[ap]\.?m\.?)?)"
_SET = re.compile(rf"^my coaching hours are (?:on )?{_DAYS},? (?:from )?(?P<a>{_T}) ?(?:to|until|till|-) ?(?P<b>{_T})$",
                  re.I)
_CLEAR = re.compile(rf"^no coaching (?:on )?{_DAYS}$", re.I)
_LINK = re.compile(r"^my booking (?:page |link )+is (?P<url>https://\S+)$", re.I)
_ASK = re.compile(r"^(?:what (?:coaching )?times can i offer(?: (?:a |the )?(?:lead|client))?|suggest (?:some )?coaching "
                  r"times|when can i (?:take|fit in) a (?:new )?client)$", re.I)


def _days(text: str) -> list[int]:
    t = text.lower()
    if t == "weekdays":
        return [0, 1, 2, 3, 4]
    if t == "weekends":
        return [5, 6]
    return [i for i, name in enumerate(DAY_NAMES) if name in t]


def _time(text: str) -> time:
    """"4" is 4 PM and "9" is 9 AM: nobody coaches at 4 in the morning without saying so."""
    t = text.lower().replace(".", "").replace(" ", "")
    if t == "noon":
        return time(12, 0)
    m = re.match(r"(\d{1,2})(?::(\d{2}))?([ap]m)?$", t)
    if not m:
        raise ValueError(f"couldn't read the time {text!r}")
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if half:
        hour = hour % 12 + (12 if half == "pm" else 0)
    elif 1 <= hour <= 7:
        hour += 12
    return time(hour, minute)


class Booking:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db, self.clock = db, clock
        self.undo: Any = None  # set by the app
        self.google = google  # the real calendar only (the app passes None for the simulator)

    def hours(self) -> dict[str, list[str]]:
        try:
            return dict(json.loads(self.db.get_setting(HOURS, "{}") or "{}"))
        except ValueError:
            return {}

    def set_hours(self, days: list[int], start: time, end: time) -> None:
        first, last = datetime.combine(self.clock.now(), start), datetime.combine(self.clock.now(), end)
        if last - first < SESSION:
            raise ValueError("the end needs to be at least an hour after the start")
        have = self.hours()
        have.update({str(d): [start.strftime("%H:%M"), end.strftime("%H:%M")] for d in days})
        self.db.set_setting(HOURS, json.dumps(have))

    def clear(self, days: list[int]) -> None:
        self.db.set_setting(HOURS, json.dumps({k: v for k, v in self.hours().items() if int(k) not in days}))

    async def times(self) -> list[datetime]:
        """Up to three open hours in the next 14 days, one a day, starting tomorrow."""
        now, hours, found = self.clock.now(), self.hours(), []
        for ahead in range(1, 15):
            day = now.date() + timedelta(days=ahead)
            span = hours.get(str(day.weekday()))
            if not span:
                continue
            midnight = datetime.combine(day, time.min, tzinfo=now.tzinfo)
            events = await self.google.events(midnight, midnight + timedelta(days=1))
            window = (time.fromisoformat(span[0]), time.fromisoformat(span[1]))
            for start, end in sorted(free_blocks(day, events, now.tzinfo, window)):
                start += timedelta(minutes=-start.minute % 30)  # offer :00 or :30, not 4:50
                if end - start >= SESSION:
                    found.append(start)
                    break
            if len(found) == OFFER:
                break
        return found

    async def offer(self) -> str:
        if not self.hours():
            return ("I don't know your coaching hours yet. Say something like \"my coaching hours are Tuesdays and "
                    "Thursdays 4 to 7\".")
        if self.google is None:
            return "Your calendar isn't connected, so I can't tell which hours are open."
        try:
            slots = await self.times()
        except Exception:  # noqa: BLE001  never offer a time without having read the calendar
            log.warning("couldn't read the calendar for coaching times", exc_info=True)
            return "I couldn't read your calendar just now."
        if not slots:
            return "No open hour inside your coaching hours in the next two weeks."
        said = [f"{s:%A %b} {s.day} at {_clock(s)}" for s in slots]
        line = said[0] if len(said) == 1 else ", ".join(said[:-1]) + f" or {said[-1]}"
        link = self.db.get_setting(LINK, "") or ""
        return f"I can do {line}." + (f" Or pick a time here: {link}" if link else "")

    async def _journal(self, key: str, old: str | None, label: str) -> None:
        if self.undo is not None:
            await self.undo.record_setting(key, old, label)

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        t = re.sub(r"^\s*(?:hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I).rstrip("?.! ")
        if _ASK.match(t):
            return await self.offer(), "booking"
        if m := _SET.match(t):
            old = self.db.get_setting(HOURS)
            try:
                start, end = _time(m.group("a")), _time(m.group("b"))
                self.set_hours(_days(m.group("days")), start, end)
            except ValueError as exc:
                return f"I didn't save that: {exc}.", "booking"
            await self._journal(HOURS, old, f"coaching hours for {m.group('days')}")
            return f"Saved: coaching {m.group('days')}, {_clock(start)} to {_clock(end)}.", "booking"
        if m := _CLEAR.match(t):
            old = self.db.get_setting(HOURS)
            self.clear(_days(m.group("days")))
            await self._journal(HOURS, old, f"coaching hours cleared for {m.group('days')}")
            return f"No coaching times on {m.group('days')} from now on.", "booking"
        if m := _LINK.match(t):
            old = self.db.get_setting(LINK)
            self.db.set_setting(LINK, m.group("url"))
            await self._journal(LINK, old, "booking link change")
            return "Saved your booking link. I'll add it when I suggest times.", "booking"
        return None


def register_booking_tools(registry: Any, booking: Booking) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        return {"offer": await booking.offer(), "hours_by_weekday_0_monday": booking.hours(),
                "note": "Use these times in a reply to a coaching lead. Draft only: the user sends it themselves."}

    registry.register(Tool(
        "coaching_times",
        "Open coaching slots to offer a lead: up to three hour-long times inside the user's coaching hours that are free "
        "on his calendar, with his booking link. Use when drafting a reply to someone asking about coaching.",
        obj_schema({}), handle, category="cos"))
