"""Backwards morning plan: from an early first event back to wake-up, using only durations the user gave.

"My shower takes 15 minutes", "I need 10 minutes for coffee". From 5 PM Today shows tomorrow's timeline when the first
timed event starts before 11 AM: wake, each step, leave (his taught drive, ten more in snow; the airport lead for a
flight), the event. No taught step means no plan: Basil never guesses how long the user's morning takes.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from .bedtime import AIRPORT, FLIGHT, LATEST_BEFORE

log = logging.getLogger(__name__)
KEY = "morning.steps"
SHOW_FROM = 17  # tomorrow's plan appears at 5 PM
MAX_MINUTES = 180

# (name, how the user might say it, exercise). Listed in the order a morning runs. A closed list, so "the report takes
# 20 minutes" is never a morning step.
STEPS: tuple[tuple[str, str, bool], ...] = (
    ("stretching", r"stretch(?:ing)?", True),
    ("workout", r"work ?out|working out|gym session|lift(?:ing)?", True),
    ("run", r"run(?:ning)?", True),
    ("dog walk", r"dog walk|walk(?:ing)? the dog", False),
    ("cold plunge", r"cold plunge|plunge", False),
    ("sauna", r"sauna", False),
    ("shower", r"shower(?:ing)?", False),
    ("shave", r"shav(?:e|ing)", False),
    ("getting dressed", r"(?:get(?:ting)? )?dressed", False),
    ("getting ready", r"get(?:ting)? ready", False),
    ("breakfast", r"(?:eat(?:ing)? |mak(?:e|ing) )?breakfast", False),
    ("coffee", r"(?:mak(?:e|ing) |drink(?:ing)? |have |having )?(?:my )?coffee", False),
    ("journaling", r"journal(?:ing)?", False),
    ("packing", r"pack(?:ing)?(?: up| my bag)?", False),
    ("truck warm-up", r"(?:truck|car) warm[ -]?up|warm(?:ing)? up (?:the |my )?(?:truck|car)", False),
)
ORDER = [name for name, _, _ in STEPS]
_ANY = "|".join(f"(?:{p})" for _, p, _ in STEPS)
_STEP = rf"(?:(?:my|the|a)\s+)?(?:morning\s+)?(?P<step>{_ANY})"
_N = r"(?:about\s+|around\s+|roughly\s+)?(?P<n>\d{1,3})\s*min(?:ute)?s?"
_TEACH = (
    re.compile(rf"^{_STEP}\s+(?P<verb>takes(?:\s+me)?|is)\s+{_N}$", re.I),
    re.compile(rf"^(?:it\s+)?takes\s+me\s+{_N}\s+to\s+{_STEP}$", re.I),
    re.compile(rf"^i\s+(?:need|take)\s+{_N}\s+(?:for|to)\s+{_STEP}$", re.I),
)
_FORGET = re.compile(rf"^(?:(?:forget|drop|remove)\s+{_STEP}(?:\s+time)?(?:\s+from\s+(?:my\s+)?morning(?:\s+plan)?)?|"
                     rf"take\s+{_STEP.replace('?P<step>', '?P<step2>')}\s+(?:off|out of)\s+(?:my\s+)?morning(?:\s+plan)?)$",
                     re.I)
_ASK = re.compile(r"^(?:(?:what(?:'s| is)|show me)\s+)?(?:my\s+|the\s+)?morning plan(?:\s+(?:for\s+)?tomorrow)?$|"
                  r"^(?:when|what time)\s+(?:do i (?:need|have) to|should i|do i)\s+"
                  r"(?:wake up|get up|be up)(?:\s+tomorrow)?$", re.I)


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(?:hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I)
    return re.sub(r"\s+", " ", t).rstrip("?.! ")


def is_step(words: str) -> bool:
    """These words name a morning step ("run", "morning stretching")."""
    return re.fullmatch(_ANY, re.sub(r"^morning\s+", "", words.strip(), flags=re.I), re.I) is not None


def _name(said: str) -> tuple[str, bool]:
    return next((name, exercise) for name, pattern, exercise in STEPS if re.fullmatch(pattern, said, re.I))


def parse_step(text: str) -> tuple[str, int] | None:
    t = _norm(text)
    for pattern in _TEACH:
        m = pattern.match(t)
        if not m:
            continue
        name, exercise = _name(m.group("step"))
        minutes = int(m.group("n"))
        # "my run is 30 minutes" reports a run that happened or is planned; only "takes" teaches an exercise step
        if (m.groupdict().get("verb") or "").lower() == "is" and exercise:
            return None
        return (name, minutes) if 1 <= minutes <= MAX_MINUTES else None
    return None


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def build(events: list[dict[str, Any]], day: date, tz: Any, steps: dict[str, int], leaveby: Any = None,
          forecast: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The timeline for ``day``, or None: no taught steps, or the first timed event isn't before 11 AM."""
    timed = []
    for ev in events:
        if ev.get("all_day"):
            continue
        try:
            start = datetime.fromisoformat(str(ev["start"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        start = start.astimezone(tz) if start.tzinfo else start.replace(tzinfo=tz)
        if start.date() == day:
            timed.append((start, ev))
    if not steps or not timed:
        return None
    start, event = min(timed, key=lambda pair: pair[0])
    if start.hour >= LATEST_BEFORE:
        return None
    title = str(event.get("title") or "your first event")
    leave, to, why, note = start, "", "", ""
    found = leaveby.departure(event, start, forecast or {}) if leaveby is not None else None
    if FLIGHT.search(title):
        leave, to, why = start - AIRPORT, "the airport", "the drive and two hours there"
    elif found is not None:
        leave, place, snow = found
        to, why = place["name"], f"{place['minutes']} min drive" + (", 10 more for snow" if snow else "")
    elif str(event.get("location") or "").strip():
        where = str(event["location"]).split(",")[0].strip()
        note = f"No drive time saved for {where}, so none is counted."
    taught = sorted(((n, m) for n, m in steps.items() if n in ORDER), key=lambda s: ORDER.index(s[0]))
    wake = at = leave - timedelta(minutes=sum(m for _, m in taught))
    rows = []
    for name, minutes in taught:
        rows.append({"at": _clock(at), "label": f"{name[0].upper()}{name[1:]} · {minutes} min"})
        at += timedelta(minutes=minutes)
    if to:
        rows.append({"at": _clock(leave), "label": f"Leave for {to} · {why}"})
    rows.append({"at": _clock(start), "label": title})
    if note:
        rows.append({"at": "", "label": note})
    listed = ", ".join(f"{n} {m}" for n, m in taught)
    go = f", then leave for {to} at {_clock(leave)}" if to else ""
    text = f"Up at {_clock(wake)} for {title} at {_clock(start)}: {listed} minutes{go}." + (f" {note}" if note else "")
    return {"event": title, "starts": _clock(start), "wake": _clock(wake),
            "wake_iso": wake.isoformat(timespec="minutes"), "rows": rows, "text": text}


class MorningPlan:
    def __init__(self, db: Any, clock: Any, google: Any = None, leaveby: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.leaveby = leaveby

    def steps(self) -> dict[str, int]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def set_step(self, name: str, minutes: int) -> dict[str, int]:
        """Save a step's length; 0 removes it. Only names from the list are accepted."""
        if name not in ORDER or not 0 <= minutes <= MAX_MINUTES:
            raise ValueError(f"a morning step is one of {', '.join(ORDER)}, for 0 to {MAX_MINUTES} minutes")
        steps = self.steps()
        if minutes:
            steps[name] = int(minutes)
        else:
            steps.pop(name, None)
        self.db.set_setting(KEY, json.dumps(steps))
        return steps

    def for_events(self, events: list[dict[str, Any]], day: date,
                   forecast: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """The plan from events already read (the evening look-ahead has them). Sample events aren't his day."""
        if getattr(self.google, "name", "") == "fixture":
            return None
        return build(events, day, self.clock.now().tzinfo, self.steps(), self.leaveby, forecast)

    unread = False  # the last plan() couldn't read the calendar

    async def plan(self, day: date) -> dict[str, Any] | None:
        self.unread = self.google is None or getattr(self.google, "name", "") == "fixture"
        if not self.steps() or self.google is None or getattr(self.google, "name", "") == "fixture":
            return None
        start = datetime.combine(day, datetime.min.time(), tzinfo=self.clock.now().tzinfo)
        try:
            events = await self.google.events(start, start + timedelta(days=1))
        except Exception:  # noqa: BLE001
            log.debug("morning plan: calendar read failed", exc_info=True)
            self.unread = True
            return None
        from ..integrations.google import dedupe_events

        forecast = await self.leaveby.forecast() if self.leaveby is not None else {}
        return self.for_events(dedupe_events(events), day, forecast)

    async def card(self) -> dict[str, Any] | None:
        """What Today shows: tomorrow's plan from 5 PM, then this morning's until the event starts."""
        now = self.clock.now()
        if now.hour >= SHOW_FROM:
            return await self.plan(now.date() + timedelta(days=1))
        if now.hour >= LATEST_BEFORE:
            return None
        plan = await self.plan(now.date())
        if plan is None:
            return None
        starts = datetime.strptime(plan["starts"], "%I:%M %p").time()
        return plan if now.time() < starts else None

    async def answer(self, text: str) -> str | None:
        """Teach or drop a step, or "when do I need to wake up?": answered instantly."""
        taught = parse_step(text)
        if taught:
            name, minutes = taught
            self.set_step(name, minutes)
            return (f"Got it: {name} takes {minutes} minutes. Before an early start I'll count your morning back "
                    "from it.")
        t = _norm(text)
        gone = _FORGET.match(t)
        if gone:
            name, _ = _name(gone.group("step") or gone.group("step2"))
            if name not in self.steps():
                return None  # not a morning step he saved: someone else's "forget ..."
            self.set_step(name, 0)
            return f"Dropped {name} from your morning plan."
        if not _ASK.match(t):
            return None
        if not self.steps():
            return ("I don't know how long your morning takes yet. Tell me a step, like "
                    "\"my shower takes 15 minutes\".")
        now = self.clock.now()
        day = now.date() if now.hour < 4 else now.date() + timedelta(days=1)  # after midnight, "tomorrow" is today
        plan = await self.plan(day)
        if plan:
            return plan["text"]
        if self.unread:
            return "I couldn't read your calendar, so I can't say what sets your wake time."
        return (f"Nothing on your calendar before {LATEST_BEFORE} AM "
                f"{'today' if day == now.date() else 'tomorrow'} that I can see, so nothing sets your wake time.")
