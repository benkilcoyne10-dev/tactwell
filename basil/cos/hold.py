"""Hold time: "Basil, hold Saturday 2 to 4 for the ENGL outline".

Parsed without a model call, checked against the real calendar (it won't double-book unless the user says "anyway"),
named after the plan step it's for when there is one, and created through the existing calendar write tool,
so it waits for the user's confirmation (with his PIN when one is set) like every calendar change.
"""
from __future__ import annotations

import logging
import re
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta
from typing import Any

log = logging.getLogger(__name__)

# who asked: chat and the voice pipeline set it per request; anything else is "unknown" and never books
REQUEST_SOURCE: ContextVar[str] = ContextVar("basil_request_source", default="unknown")
ASKED_ROOM: ContextVar[str | None] = ContextVar("basil_asked_room", default=None)  # which station or screen
PERSON = {"chat", "voice", "hud", "cli", "user"}


def conversation(source: str) -> tuple[str, str | None]:
    """Which conversation is talking: how it arrived (typed, voice) and from which screen or station."""
    from ..voice.pipeline import CURRENT_CLIENT

    return source, CURRENT_CLIENT.get()
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_ASK = re.compile(
    r"^(?:hold|block(?: out)?|book me|put a hold on|reserve)\s+(?P<day>today|tomorrow|this \w+|next \w+|\w+day)?\s*"
    r"(?:from\s+)?(?P<a>\d{1,2})(?::(?P<am>\d{2}))?\s*(?P<ap>am|pm)?\s*(?:to|-|until|till)\s*"
    r"(?P<b>\d{1,2})(?::(?P<bm>\d{2}))?\s*(?P<bp>am|pm)?\s*"
    r"(?:on\s+(?P<day2>(?:this |next )?\w+day|today|tomorrow))?\s*"
    r"(?:for|to work on|to do)\s+(?:the |my )?(?P<what>.+?)(?P<anyway>,?\s*anyway)?$")
# a day said after the subject; a bare weekday there may be part of the name ("Black Friday")
_TAIL = re.compile(r"^(?P<what>.+?)\s+(?:on\s+(?P<on>(?:(?:this|next) )?(?:" + "|".join(DAYS) + r")|today|tomorrow)"
                   r"|(?P<named>(?:this|next) (?:" + "|".join(DAYS) + r"))|(?<!\bfor )(?P<rel>today|tomorrow))$")
_STOP = {"the", "and", "for", "with", "before", "after", "this", "that", "from", "into", "your", "work", "time"}
_ANYWAY = re.compile(r"^(?:(?:ok(?:ay)?|yes|yeah),? )?(?:hold|book|add|put|block) it(?: in| on)? anyway$")
FOLLOW_UP_S = 300  # "hold it anyway" counts for five minutes after the clash


def _hour(h: int, mer: str | None, other: str | None) -> int:
    mer = mer or other
    if mer == "pm" and h < 12:
        return h + 12
    if mer == "am":
        return 0 if h == 12 else h
    return h + 12 if 1 <= h <= 7 else h  # "2 to 4" means the afternoon


def parse(text: str, today: date, at: time | None = None) -> dict[str, Any] | None:
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
    m = _ASK.match(t)
    if not m:
        return None
    start_h = _hour(int(m.group("a")), m.group("ap"), m.group("bp"))
    end_h = _hour(int(m.group("b")), m.group("bp"), m.group("ap"))
    if start_h > 23 or end_h > 23 or int(m.group("am") or 0) > 59 or int(m.group("bm") or 0) > 59:
        return None
    start = time(start_h, int(m.group("am") or 0))
    end = time(end_h, int(m.group("bm") or 0))
    if end <= start:
        return None
    what, said = m.group("what").strip(), m.group("day") or m.group("day2")
    tail = None if said else _TAIL.match(what)
    if tail:
        what, said = tail["what"], tail["on"] or tail["named"] or tail["rel"]
    said = said or "today"
    word = said.split()[-1]
    if word == "today":
        day = today
    elif word == "tomorrow":
        day = today + timedelta(days=1)
    elif word in DAYS:
        ahead = (DAYS.index(word) - today.weekday()) % 7
        # today's own weekday means today while the slot is still ahead; "this Friday" is always today
        if not ahead and (said.startswith("next ") or (not said.startswith("this ") and at and start <= at)):
            ahead = 7
        day = today + timedelta(days=ahead)
    else:
        return None
    return {"day": day, "start": start, "end": end, "what": what, "anyway": bool(m.group("anyway"))}


def _stems(text: str) -> set[str]:
    """Words worth matching, with crude endings off, so "filing" finds "File" and "outlines" finds "Outline"."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if len(w) < 3 or w in _STOP:
            continue
        for suffix in ("ing", "ed", "es", "s", "e"):
            if w.endswith(suffix) and len(w) - len(suffix) >= 3:
                w = w[: -len(suffix)]
                break
        out.add(w)
    return out


def _clock(t: time) -> str:
    return datetime.combine(date.today(), t).strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


class HoldTime:
    def __init__(self, clock: Any, google: Any = None, registry: Any = None, fresh: Any = None) -> None:
        self.clock = clock
        self.google = google
        self.registry = registry
        self.fresh = fresh
        self._clashed: tuple[datetime, dict[str, Any]] | None = None  # the last request that hit a clash

    async def answer(self, text: str) -> str | None:
        now = self.clock.now()
        asked = parse(text, now.date(), now.time())
        if asked is None:
            short = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower()).rstrip("?.! ")
            if not _ANYWAY.match(short) or self._clashed is None:
                return None
            at, earlier = self._clashed
            if (now - at).total_seconds() > FOLLOW_UP_S:
                return None
            asked = {**earlier, "anyway": True}
        if REQUEST_SOURCE.get() not in PERSON:
            return None  # only the user books his time; a background turn falls through
        self._clashed = None
        if self.google is None or getattr(self.google, "name", "") == "fixture" or self.registry is None:
            return "I can't write to your real calendar right now."
        tz = now.tzinfo
        start = datetime.combine(asked["day"], asked["start"], tzinfo=tz)
        end = datetime.combine(asked["day"], asked["end"], tzinfo=tz)
        if end <= now:
            return "That time has already passed."
        day = ("today" if asked["day"] == now.date() else
               "tomorrow" if asked["day"] == now.date() + timedelta(days=1) else f"{start:%A}")
        when = f"{day} {_clock(asked['start'])} to {_clock(asked['end'])}"
        if not asked["anyway"]:
            clash = await self._clash(start, end)
            if clash:
                self._clashed = (now, asked)
                return (f"{when[:1].upper() + when[1:]} overlaps {clash}. Say \"hold it anyway\" to book over it, "
                        "or pick another time.")
        step = self._step(asked["what"])
        what = step["title"] if step else asked["what"][:1].upper() + asked["what"][1:]
        description = (f"Time held for your Fresh Start step: {step['title']}." if step
                       else "Time the user asked Basil to hold.")
        from ..skills.registry import ToolContext

        result = await self.registry.execute("create_calendar_event", {
            "title": f"Hold: {what}"[:120], "start": start.replace(tzinfo=None).isoformat(timespec="minutes"),
            "end": end.replace(tzinfo=None).isoformat(timespec="minutes"), "description": description},
            ToolContext(session="hold", source=REQUEST_SOURCE.get()))
        if getattr(result, "is_error", False):
            return "I can't write to your calendar right now."
        data = getattr(result, "data", result) or {}
        status = str(data.get("status") or "") if isinstance(data, dict) else ""
        if status in ("refused", "unavailable"):
            return f"I can't add it: {data.get('reason', 'calendar writes are off')}."
        return f"Ready to hold {when} for {what}. Say \"confirm\" or tap Confirm and it goes on your calendar."

    async def _clash(self, start: datetime, end: datetime) -> str:
        try:
            events = await self.google.events(start - timedelta(hours=1), end + timedelta(hours=1))
        except Exception:  # noqa: BLE001
            return ""
        for ev in events:
            if ev.get("all_day"):
                continue
            try:
                s = datetime.fromisoformat(str(ev["start"]))
                f = datetime.fromisoformat(str(ev.get("end") or ev["start"]))
            except (KeyError, ValueError):
                continue
            s = s if s.tzinfo else s.replace(tzinfo=start.tzinfo)
            f = f if f.tzinfo else f.replace(tzinfo=start.tzinfo)
            if s < end and f > start:
                from ..redact import strip_street_address

                title = strip_street_address(str(ev.get("title") or "something"))
                return (f"{title} ({_clock(s.astimezone(start.tzinfo).time())} to "
                        f"{_clock(f.astimezone(start.tzinfo).time())})")
        return ""

    def _step(self, what: str) -> dict[str, Any] | None:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return None
        words = _stems(what)
        if not words:
            return None
        best, score = None, 0
        for item in self.fresh.open_items():
            hit = len(words & _stems(str(item.get("title", ""))))
            if hit > score:
                best, score = item, hit
        return best if score >= min(2, len(words)) else None
