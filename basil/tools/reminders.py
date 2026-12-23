"""Timers and reminders, stored in SQLite and fired by a small scheduler loop."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from calendar import monthrange
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from ..clock import Clock
from ..db import Database
from ..events import EventBus
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

log = logging.getLogger(__name__)

UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "d": 86400, "day": 86400, "days": 86400, "week": 604800, "weeks": 604800}
NUMBER_WORDS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
NUMBER_WORDS |= {"fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "forty-five": 45,
                 "fifty": 50, "sixty": 60, "ninety": 90,
                 "thirteen": 13, "fourteen": 14, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
                 "seventy": 70, "eighty": 80}
NUMBER_WORDS |= {f"{tens}{gap}{one}": NUMBER_WORDS[tens] + NUMBER_WORDS[one] for gap in " -"
                 for tens in ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
                 for one in list(NUMBER_WORDS)[:9]}
_MINUTE_WORDS = {"fifteen": "15", "thirty": "30", "forty five": "45", "forty-five": "45"}
_NUMBER_WORD = "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
REPEATS = ("", "daily", "weekdays", "weekends", "weekly", "alternate", "biweekly", "monthly")  # alternate: every other day
_EVERY_DAYS = {"daily": 1, "alternate": 2, "weekly": 7, "biweekly": 14}
OLDER_DONT_REPEAT = ("weekends", "alternate", "biweekly", "monthly")  # 0.1.6 and older ring these once, then stop
_DAYS = "today|tonight|tomorrow|" + "|".join(WEEKDAYS)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
# "december 15", "on dec 15th at 3pm"
_DATE = re.compile(r"^(?:(?:on|by) )?(january|february|march|april|may|june|july|august|september|october|november|december"
                   r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.? (\d{1,2})(?:st|nd|rd|th)?\b,?\s*(?:at\s+)?(.*)$")
PARTS = {"morning": ("am", "9 am"), "afternoon": ("pm", "1 pm"), "evening": ("pm", "6 pm"), "night": ("pm", "8 pm")}


def parse_duration(text: str) -> float | None:
    """'10 minutes', '1h30m', '90s', 'an hour', 'two hours', '1 hour and 30 minutes' -> seconds."""
    value = text.strip().lower()
    value = re.sub(r"^(?:about|around|roughly) | or so$", "", value)  # "in about 20 minutes", "an hour or so"
    value = re.sub(r"\b(?:a|one) fortnight\b", "2 weeks", value)
    value = re.sub(r"\b(?:half an |a half[ -]|half a |half[ -])hour\b", "30 minutes", value)
    value = re.sub(r"\bthree quarters of an hour\b", "45 minutes", value)
    value = re.sub(r"\b(?:a )?quarter of an hour\b", "15 minutes", value)
    value = re.sub(r"\bhalf a minute\b", "30 seconds", value)
    value = re.sub(r"\b(?:a )?couple(?: of)?(?= (?:hour|minute|second|day|week)s\b)", "2", value)
    value = re.sub(r"\b(?:an|one|1) hour and a quarter\b", "75 minutes", value)
    value = re.sub(r"\band a half (hour|minute|day|week)s?\b", r"\1s and a half", value)  # "two and a half hours"
    value = re.sub(rf"\b({_NUMBER_WORD})(?=[ -](?:hour|minute|second|day|week)s?\b)",
                   lambda m: str(NUMBER_WORDS[m.group(1)]), value)
    value = re.sub(r"\b(an|a)\s+(hour|minute|second|day|week)\b", r"1 \2", value)
    value = re.sub(r"^hour\b", "1 hour", value)  # "hour and 15 minutes"
    value = re.sub(rf"\b((?:hour|minute)s? (?:and )?)({_NUMBER_WORD})$",  # "an hour thirty"
                   lambda m: m.group(1) + str(NUMBER_WORDS[m.group(2)]) if NUMBER_WORDS[m.group(2)] >= 5 else m.group(0), value)
    value = re.sub(r"(?<![\d.])(\d+) (hour|minute|day|week)s? and a half\b",
                   lambda m: f"{m.group(1)}.5 {m.group(2)}s", value)
    value = re.sub(r"\b(1 hour|\d+ hours) (?:and )?(\d{1,2})$", r"\1 \2 minutes", value)  # "an hour 30"
    value = re.sub(r"\b(1 minute|\d+ minutes) (?:and )?(\d{1,2})$", r"\1 \2 seconds", value)  # "2 minutes 30"
    value = re.sub(r"\band\b|,", " ", value)
    if not re.fullmatch(r"(\s*\d+(\.\d+)?\s*[a-z]+\s*)+", value):
        return None
    total = 0.0
    for number, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", value):
        if unit not in UNITS:
            return None
        total += float(number) * UNITS[unit]
    return total


def _clock_time(text: str) -> tuple[int, int] | None:
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", text.strip().lower())
    if not match:
        if text.strip().lower() in ("noon", "midday"):
            return 12, 0
        if text.strip().lower() == "midnight":
            return 0, 0
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    suffix = (match.group(3) or "").replace(".", "")
    if suffix and not 1 <= hour <= 12:
        return None
    if suffix == "pm" and hour < 12:
        hour += 12
    if suffix == "am" and hour == 12:
        hour = 0
    if not suffix and match.group(2) is None and hour > 24:
        return None
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def _past_and_to(value: str) -> str:
    """"half past six" -> "6:30", "quarter to five pm" -> "4:45 pm"."""
    hours = "|".join(list(NUMBER_WORDS)[:12])

    def clock(m: re.Match[str]) -> str:
        hour = NUMBER_WORDS.get(m[2]) or int(m[2])
        if m[1] == "quarter to":
            if hour == 12 and m[3]:
                return m[0]  # "quarter to 12 pm" is before noon: unreadable rather than twelve hours off
            return f"{(hour - 2) % 12 + 1}:45{m[3] or ''}"
        return f"{hour}:{'30' if m[1] == 'half past' else '15'}{m[3] or ''}"

    return re.sub(rf"\b(?:a )?(half past|quarter past|quarter after|quarter to) (1[0-2]|[1-9]|{hours})\b(\s*[ap]\.?m\b\.?)?",
                  clock, value)


def _spoken_clock(value: str) -> str:
    """Clock times as they're said: "at five thirty pm" -> "at 5:30 pm", "7 o'clock" -> "7",
    "7 in the morning" -> "7 am", "9 at night" -> "9 pm"."""
    hours = "|".join(list(NUMBER_WORDS)[:12])
    value = re.sub(rf"\bat ({hours})\b(?: ({'|'.join(_MINUTE_WORDS)})\b)?",
                   lambda m: f"at {NUMBER_WORDS[m[1]]}" + (f":{_MINUTE_WORDS[m[2]]}" if m[2] else ""), value)
    value = re.sub(r"\s*\bo['\u2019 ]?clock\b", "", value)
    value = re.sub(r"\bat (1[0-2]|[1-9]) ([0-5]\d)\b", r"at \1:\2", value)  # "at 5 30", as speech to text writes it
    value = re.sub(r"\b((?:1[0-2]|[1-9])(?::\d{2})?) in the (morning|afternoon|evening)\b",
                   lambda m: f"{m[1]} {PARTS[m[2]][0]}", value)
    # only 6 to 11 "at night" is surely PM: "2 at night" is not
    return re.sub(r"\b((?:[6-9]|1[01])(?::\d{2})?) at night\b", r"\1 pm", value)


def _day_of_month(value: str, today: date) -> str:
    """"15th of december" -> "dec 15"; "the 15th at 3" -> the next month that still has its 15th ahead."""
    value = re.sub(r"^((?:(?:on|by) )?(?:the )?)first(?= of [a-z]|$| at )", r"\g<1>1st", value)
    value = re.sub(r"^((?:(?:on|by) )?)(?:the )?(\d{1,2})(?:st|nd|rd|th) of "
                   r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*", r"\1\3 \2", value)
    m = re.match(r"^(?:(?:on|by) )?the (\d{1,2})(?:st|nd|rd|th)\b(.*)$", value)
    if not m or not 1 <= int(m[1]) <= 31:
        return value
    number = int(m[1])
    for ahead in range(0 if number >= today.day else 1, 4):  # February and 30-day months get passed over
        month = (today.month - 1 + ahead) % 12 + 1
        try:
            date(today.year + (today.month - 1 + ahead) // 12, month, number)
        except ValueError:
            continue
        return f"{_MONTHS[month - 1]} {number}{m[2]}"
    return value


def _plain_day(value: str) -> str:
    """Spoken day phrases in the form parse_when reads: "next tuesday" -> "tuesday", "by friday" -> "friday",
    "friday evening at 7" -> "friday 7 pm", "tomorrow morning" -> "tomorrow 9 am", "5pm friday" -> "friday at 5pm"."""
    # the time said before the day
    value = re.sub(rf"^(?:at )?(\d{{1,2}}(?::\d{{2}})?(?:\s*[ap]\.?m\.?)?|noon|midnight) (?:on |this |next )?"
                   rf"((?:{_DAYS})(?: (?:morning|afternoon|evening|night))?)$", r"\2 at \1", value)
    value = re.sub(rf"^(?:(?:on|by) )?(?:(?:this|next) )?(?=(?:{_DAYS})\b)", "", value)
    value = re.sub(r"^this (?=morning\b|afternoon\b|evening\b)", "today ", value)
    m = re.match(rf"^({_DAYS}) (morning|afternoon|evening|night)\b\s*(?:at\s+)?(.*)$", value)
    if not m:
        return value
    day, part, clock = m.groups()
    if part == "night" and clock.startswith("12"):
        return value  # midnight or noon, one day or the next: unreadable rather than guessed
    suffix, default = PARTS[part]
    if re.fullmatch(r"(?:[1-9]|1[01])(?::\d{2})?", clock):
        clock = f"{clock} {suffix}"
    return f"{day} {clock or default}"


def after(now: datetime, seconds: float) -> datetime:
    """So many real seconds from now: adding to the wall clock is an hour off across a clock change."""
    return datetime.fromtimestamp(now.timestamp() + seconds, tz=now.tzinfo)


def _days_ahead(value: str, today: date) -> str:
    """"in 3 days at 5pm" -> "dec 13 at 5pm", "a week from friday" -> the date seven days after Friday."""
    months = re.match(rf"^in (a|\d{{1,2}}|{_NUMBER_WORD}) months?(?: at (.+))?$", value)
    if months:
        said = months[1]
        count = 1 if said == "a" else int(said) if said.isdigit() else NUMBER_WORDS[said]
        if 1 <= count <= 11:  # further out, a date with no year would land in the wrong one
            years, month = divmod(today.month - 1 + int(count), 12)
            last = monthrange(today.year + years, month + 1)[1]  # Jan 31 + a month is the end of February
            return f"{_MONTHS[month]} {min(today.day, last)}" + (f" at {months[2]}" if months[2] else "")
    m = re.match(r"^in (?P<span>.+? (?:day|week)s?) at (?P<time>.+)$", value) or re.match(
        rf"^(?:(?:on|by|in) )?(?P<span>.+? (?:day|week)s?) from (?:(?P<base>today|tomorrow|{'|'.join(WEEKDAYS)})"
        r"(?: at (?P<time>.+))?|now at (?P<later>.+))$", value)
    seconds = parse_duration(m["span"]) if m else None
    if not seconds or seconds % 86400:
        return value
    parts = m.groupdict()
    base = parts.get("base")
    if base == "tomorrow":
        today += timedelta(days=1)
    elif base in WEEKDAYS:
        today += timedelta(days=(WEEKDAYS.index(base) - today.weekday()) % 7 or 7)
    day = today + timedelta(days=int(seconds // 86400))
    clock = parts.get("time") or parts.get("later")
    return f"{_MONTHS[day.month - 1]} {day.day}" + (f" at {clock}" if clock else "")


_HOLIDAYS = {"christmas eve": "dec 24", "christmas day": "dec 25", "christmas": "dec 25",
             "new year's eve": "dec 31", "new years eve": "dec 31", "new year's day": "jan 1", "new years day": "jan 1"}


def parse_when(text: str, now: datetime) -> datetime:
    """Parse when a reminder is due. Accepts ISO times, 'in 10 minutes', 'at 7:30 pm',
    'tomorrow at 9', 'friday at 6pm', 'december 15 at 3pm', '18:00'."""
    from ..timewords import normalize_times

    raw = normalize_times(text.strip())  # "330 pm" -> "3:30 PM" (Dec 7)
    value = raw.lower()
    try:
        moment = datetime.fromisoformat(raw)
        return moment if moment.tzinfo else moment.replace(tzinfo=now.tzinfo)
    except ValueError:
        pass
    value = _days_ahead(value, now.date())
    if value.startswith("in ") or value.endswith(" from now"):
        seconds = parse_duration(value.removeprefix("in ").removesuffix(" from now"))
        if seconds is None or seconds <= 0:
            raise ValueError(f"couldn't understand '{text}'")
        if seconds % 86400 == 0 and re.search(r"day|week", value):  # days keep the hour across a clock change
            return _days_later(now, int(seconds // 86400))
        return after(now, seconds)
    seconds = parse_duration(value)
    if seconds is not None and not re.search(r"\b(am|pm)\b", value):
        return after(now, seconds)
    value = value.replace("\u2019", "'")
    value = re.sub(r"\b(?:around|about) (?=\d|noon\b|midnight\b)", "at ", value)  # "tomorrow around 4"
    value = re.sub(rf"^first thing (?:on )?({_DAYS})(?: morning)?$", r"\1 9 am", value)
    value = re.sub(rf"^(?:on )?({_DAYS})(?: morning)? first thing$", r"\1 9 am", value)  # "tomorrow first thing"
    value = re.sub(rf"^((?:(?:on|by) )?)({'|'.join(_HOLIDAYS)})\b", lambda m: m[1] + _HOLIDAYS[m[2]], value)
    value = re.sub(r"\b(?:the )?day after tomorrow\b", WEEKDAYS[(now.weekday() + 2) % 7], value)
    # "monday the 14th": the date decides, and a weekday that doesn't match it is asked about, not guessed
    named = re.match(rf"^(?:(?:on|by) )?({'|'.join(WEEKDAYS)}),? (?=the \d{{1,2}}(?:st|nd|rd|th)\b)", value)
    if named:
        value = value[named.end():]
    value = re.sub(r"(?<=\d) sharp\b|(?<=noon) sharp\b", "", value)  # "monday at 9 sharp"
    value = re.sub(r"\blunch ?time\b|(?<=\bat )lunch\b", "noon", value)  # "tomorrow at lunch"
    value = _plain_day(_spoken_clock(_past_and_to(value)))
    # "5 pm on january 5", "at noon on the 20th": the date goes first, as the rest of this reads it
    value = re.sub(r"^(?:at )?(\d{1,2}(?::\d{2})?(?:\s*[ap]\.?m\.?)?|noon|midnight) on "
                   r"((?:the )?\d{1,2}(?:st|nd|rd|th)|[a-z]+\.? \d{1,2}(?:st|nd|rd|th)?)$", r"\2 at \1", value)
    # "12/15" is month/day, as it's written here; one with a year stays unread
    value = re.sub(r"^((?:(?:on|by) )?)(1[0-2]|0?[1-9])/(\d{1,2})(?![\d/])",
                   lambda m: f"{m[1]}{_MONTHS[int(m[2]) - 1]} {m[3]}", value)
    value = _day_of_month(value, now.date())
    day = now.date()
    explicit_day = False
    word = ""
    match = re.match(rf"^({_DAYS})\b\s*(?:at\s+)?(.*)$", value)
    dated = _DATE.match(value)
    if dated:
        month, number = _MONTHS.index(dated.group(1)[:3]) + 1, int(dated.group(2))
        try:
            day = day.replace(month=month, day=number)
            if day < now.date():  # already gone by this year
                day = day.replace(year=day.year + 1)
        except ValueError:
            raise ValueError(f"'{text}' isn't a date") from None
        word, value, explicit_day = "date", dated.group(3).strip() or "9:00", True
    elif match:
        word, value = match.group(1), match.group(2).strip()
        explicit_day = True
        if word == "tomorrow":
            day = day + timedelta(days=1)
        elif word in WEEKDAYS:
            ahead = (WEEKDAYS.index(word) - now.weekday()) % 7 or 7
            day = day + timedelta(days=ahead)
        if not value:
            value = "9:00" if word not in ("tonight",) else "8 pm"
    if named and day.weekday() != WEEKDAYS.index(named[1]):
        raise ValueError(f"'{text}': that date isn't a {named[1].title()}")
    value = re.sub(r"^at\s+", "", value)
    parsed = _clock_time(value)
    if parsed is None:
        raise ValueError(f"couldn't understand when '{text}' is")
    hour = parsed[0]
    # "9" or "7:30" with no am/pm (and no leading zero, as in "09:00"): tonight means the evening, and today or no
    # day at all means the next 9 o'clock to come, morning or evening ("at 7" said at 6 PM is 7 PM, not 7 AM)
    bare = 1 <= hour <= 11 and not re.search(r"[ap]\.?m\.?$", value) and not value.startswith("0")
    moment = datetime.combine(day, datetime.min.time(), tzinfo=now.tzinfo).replace(hour=hour, minute=parsed[1],
                                                                                   fold=now.fold)  # the second 1:45
    small = (hour == 12 or 1 <= hour <= 4) and not re.search(r"[ap]\.?m\.?$|^0", value)
    if (word in ("today", "tonight") and hour == 0) or (word == "tonight" and small):
        # midnight today or tonight, and "tonight at 1", are the night that's coming
        moment = moment.replace(hour=hour % 12)
        if moment <= now:
            moment += timedelta(days=1)
    elif bare and word == "tonight":
        moment += timedelta(hours=12)
    elif bare and word in ("", "today") and moment <= now < moment + timedelta(hours=12):
        moment += timedelta(hours=12)
    elif bare and word not in ("", "today") and hour <= 6:  # "tomorrow at 3" is the afternoon, not the night
        moment += timedelta(hours=12)
    if moment <= now and not explicit_day:
        moment += timedelta(days=1)
        if bare and word in ("", "today") and 1 <= moment.hour <= 4:
            moment += timedelta(hours=12)  # "at 3" said at 4 PM: tomorrow afternoon, not 3 in the night (Dec 16)
    return moment


def _days_later(moment: datetime, days: int) -> datetime:
    """The same wall time ``days`` later. With no time zone set, the clock's time zone is a fixed offset
    (datetime.now().astimezone()), which can't follow a daylight saving change: there the PC's own rules decide,
    or a 9 PM reminder set before the change fires at 8 or 10 PM ever after (D15-7)."""
    if type(moment.tzinfo) is timezone:
        return (moment.replace(tzinfo=None) + timedelta(days=days)).astimezone()
    return moment + timedelta(days=days)


def next_repeat(moment: datetime, repeat: str) -> datetime | None:
    if repeat in _EVERY_DAYS:
        return _days_later(moment, _EVERY_DAYS[repeat])
    if repeat == "monthly":  # add() keeps these to the 1st through 28th, so every month has the day
        day = moment.date()
        ahead = day.replace(year=day.year + day.month // 12, month=day.month % 12 + 1)
        return _days_later(moment, (ahead - day).days)
    if repeat in ("weekdays", "weekends"):
        nxt = _days_later(moment, 1)
        while (nxt.weekday() >= 5) != (repeat == "weekends"):
            nxt = _days_later(nxt, 1)
        return nxt
    return None


# when a message that waited on the phone was written: "in 10 minutes" in it counts from then, not from when it arrived
WRITTEN: ContextVar[datetime | None] = ContextVar("message_written", default=None)
NotifyFn = Callable[[dict[str, Any]], Awaitable[Any]]
MISSED_AFTER_S = 600  # later than this, a reminder is reported as missed instead of rung
UNTIL_KEY, AGAIN_S, AGAIN_TIMES = "reminders.until_done", 600, 3  # {id: repeats left}, only where the user asked
AWAY_KEY = "reminders.while_away"  # ids that rang since he left; no setting means he isn't away
PAUSED_KEY = "reminders.paused"  # {timer id: seconds left}
LAST_TIMER_KEY = "reminders.last_timer"  # [name, set seconds]
WALL_KEY = "reminders.wall_time"  # {id: "02:30"} for one due in the hour a clock change skips: it rings at 3:30 that day
ALIVE_KEY = "reminders.alive_at"  # written once a minute, so a restart knows when Basil was last running
OUTAGES_KEY, OUTAGE_AFTER_S = "outages", 300  # gaps longer than this are kept: [{"start", "minutes"}], oldest first


class ReminderService:
    def __init__(self, db: Database, bus: EventBus, clock: Clock, notify: NotifyFn | None = None) -> None:
        self.db = db
        self.bus = bus
        self.clock = clock
        self.notify = notify
        self.stop_cause: Callable[[float], str] | None = None  # set by the app: why he stopped, from the Windows log
        self._beat = 0.0
        self._task: asyncio.Task[Any] | None = None
        self.revive_repeats()

    def revive_repeats(self) -> list[int]:
        """Put back on its schedule a repeating reminder that an older version rang once and closed.

        0.1.6 and older know only daily, weekdays and weekly. After going back to one of them, a reminder set here
        to repeat another way rings once and is marked fired, and would never ring again. This version never marks
        a repeating reminder fired, so such a row can only come from there. Returns the ids put back."""
        marks = ",".join("?" * len(OLDER_DONT_REPEAT))
        rows = self.db.query(f"SELECT id, due_at, repeat FROM reminders WHERE status='fired' AND repeat IN ({marks})",
                             OLDER_DONT_REPEAT)
        now = self.clock.now()
        back = []
        for row in rows:
            nxt = next_repeat(datetime.fromtimestamp(row["due_at"], tz=now.tzinfo), row["repeat"])
            while nxt is not None and nxt <= now:
                nxt = next_repeat(nxt, row["repeat"])
            if nxt is not None and self.db.execute(
                    "UPDATE reminders SET status='pending', due_at=? WHERE id=? AND status='fired'",
                    (nxt.timestamp(), row["id"])).rowcount:
                back.append(int(row["id"]))
        if back:
            log.info("put %d repeating reminder(s) back on schedule after an older version ran", len(back))
        return back

    def add(self, text: str, when: str | datetime | timedelta, kind: str = "reminder", repeat: str = "",
            room: str | None = None) -> dict[str, Any]:
        if repeat not in REPEATS:
            raise ValueError(f"repeat must be one of {', '.join(REPEATS[1:])}")
        now = self.clock.now()
        written = WRITTEN.get()
        if isinstance(when, datetime):
            due = when
        else:
            due = after(written or now, when.total_seconds()) if isinstance(when, timedelta) else parse_when(when, written or now)
            if written and due <= now:  # its time passed while it waited on the phone: it rings at once, never lost
                due = parse_when(str(when), now) if repeat else now + timedelta(seconds=1)
        if due <= now - timedelta(seconds=1):
            raise ValueError("that time has already passed")
        while repeat == "weekdays" and due.weekday() >= 5:  # "every weekday" said on a Friday starts Monday
            due += timedelta(days=1)
        while repeat == "weekends" and due.weekday() < 5:
            due += timedelta(days=1)
        if repeat == "monthly" and due.day > 28:
            raise ValueError("a monthly reminder needs a day from the 1st to the 28th")
        cursor = self.db.execute(
            "INSERT INTO reminders(kind, text, due_at, repeat, room, status, created_at) VALUES(?,?,?,?,?,?,?)",
            (kind, text, due.timestamp(), repeat, room, "pending", now.timestamp()))
        if kind == "timer":  # its set length, for "the same timer again"; added or paused time isn't part of it
            self.db.set_setting(LAST_TIMER_KEY, json.dumps(
                [text, round(when.total_seconds() if isinstance(when, timedelta) else due.timestamp() - now.timestamp())]))
        return self.get(int(cursor.lastrowid))  # type: ignore[return-value]

    def last_timer(self) -> "tuple[str, int] | None":
        """Name and set length in seconds of the newest timer."""
        saved = self.db.get_setting(LAST_TIMER_KEY)
        return tuple(json.loads(saved)) if saved else None

    def get(self, reminder_id: int) -> dict[str, Any] | None:
        row =self.db.one("SELECT * FROM reminders WHERE id=?", (reminder_id,))
        return self._fmt(row) if row else None

    def _fmt(self, row: dict[str, Any]) -> dict[str, Any]:
        due = datetime.fromtimestamp(row["due_at"], tz=self.clock.now().tzinfo)
        return {**row, "due": due.isoformat(timespec="minutes"),
                "due_in_min": round((row["due_at"] - self.clock.now().timestamp()) / 60, 1)}

    def list(self, include_done: bool = False) -> list[dict[str, Any]]:
        if include_done:
            rows = self.db.query("SELECT * FROM reminders ORDER BY due_at")
        else:
            rows = self.db.query("SELECT * FROM reminders WHERE status='pending' ORDER BY due_at")
        return [self._fmt(r) for r in rows]

    def upcoming(self, hours: float = 24) -> list[dict[str, Any]]:
        cutoff = self.clock.now().timestamp() + hours * 3600
        return [r for r in self.list() if r["due_at"] <= cutoff]

    def cancel(self, reminder_id: int) -> bool:
        return self.db.execute("UPDATE reminders SET status='cancelled' WHERE id=? AND status IN ('pending','paused')",
                               (reminder_id,)).rowcount > 0

    def rename(self, reminder_id: int, text: str) -> bool:
        return self.db.execute("UPDATE reminders SET text=? WHERE id=? AND status IN ('pending','paused')",
                               (text, reminder_id)).rowcount > 0

    def _paused(self) -> "dict[str, float]":
        try:
            return json.loads(self.db.get_setting(PAUSED_KEY) or "{}")
        except ValueError:
            return {}

    def paused(self) -> "list[dict[str, Any]]":
        """Paused timers, each with the seconds it has ``left``."""
        rows = self.db.query("SELECT * FROM reminders WHERE status='paused' ORDER BY id")
        left = self._paused()
        return [{**self._fmt(r), "left": left.get(str(r["id"]), 0.0)} for r in rows]

    def pause(self, reminder_id: int) -> bool:
        row = self.get(reminder_id)
        if not row or row["status"] != "pending":
            return False
        self.set_left(reminder_id, max(1.0, row["due_at"] - self.clock.now().timestamp()))
        return self.db.execute("UPDATE reminders SET status='paused' WHERE id=?", (reminder_id,)).rowcount > 0

    def set_left(self, reminder_id: int, seconds: float) -> None:
        self.db.set_setting(PAUSED_KEY, json.dumps({**self._paused(), str(reminder_id): seconds}))

    def resume(self, reminder_id: int) -> bool:
        left = self._paused().get(str(reminder_id))
        if left is None:
            return False
        done = self.db.execute("UPDATE reminders SET status='pending', due_at=? WHERE id=? AND status='paused'",
                               (self.clock.now().timestamp() + left, reminder_id)).rowcount > 0
        if done:
            self.db.set_setting(PAUSED_KEY, json.dumps({k: v for k, v in self._paused().items() if k != str(reminder_id)}))
        return done

    def restore(self, reminder_id: int) -> str:
        """Undo a cancel: a timer cancelled while paused comes back paused."""
        status = "paused" if str(reminder_id) in self._paused() else "pending"
        self.db.execute("UPDATE reminders SET status=? WHERE id=? AND status='cancelled'", (status, reminder_id))
        return status

    def move(self, reminder_id: int, due_at: float) -> bool:
        return self.db.execute("UPDATE reminders SET due_at=? WHERE id=? AND status='pending'",
                               (due_at, reminder_id)).rowcount > 0

    def snooze(self, reminder_id: int, minutes: int = 60) -> dict[str, Any]:
        """Bring a reminder back in ``minutes`` (from a notification's Snooze button). A one-off copy, so a
        repeating reminder keeps its own schedule."""
        row = self.db.one("SELECT * FROM reminders WHERE id=?", (int(reminder_id),))
        if row is None:
            raise KeyError(f"no reminder {reminder_id}")
        minutes = max(1, min(int(minutes), 24 * 60))
        away = self._away()
        if away and row["id"] in away:  # answered from the phone: don't say it again at the door
            self.db.set_setting(AWAY_KEY, json.dumps([i for i in away if i != row["id"]]))
        copy = self.add(row["text"], self.clock.now() + timedelta(minutes=minutes), kind=row["kind"],
                        room=row["room"])
        if str(row["id"]) in self._until():  # the snoozed copy carries "until I say done", the original stops
            self.cancel(row["id"])
            self.until_done(row["id"], False)
            self.until_done(copy["id"])
        return copy

    def _until(self) -> "dict[str, int]":
        try:
            return json.loads(self.db.get_setting(UNTIL_KEY) or "{}")
        except ValueError:
            return {}

    def until_done(self, reminder_id: int, on: bool = True) -> None:
        """Say a one-off again every 10 minutes, at most 3 more times, until "done"."""
        left = self._until()
        if on:
            left[str(reminder_id)] = AGAIN_TIMES
        else:
            left.pop(str(reminder_id), None)
        self.db.set_setting(UNTIL_KEY, json.dumps(left))

    def done(self) -> "list[dict[str, Any]]":
        """Stop the ones that already rang and would ring again; their rows, or nothing."""
        stopped = []
        for key in list(self._until()):
            row = self.db.one("SELECT * FROM reminders WHERE id=? AND status='pending'", (int(key),))
            if row and row["fired_at"]:
                self.db.execute("UPDATE reminders SET status='cancelled' WHERE id=?", (row["id"],))
                self.until_done(row["id"], False)
                stopped.append(row)
        return stopped

    def settle(self, reminder_id: int) -> dict[str, Any]:
        """"Done" on its notification: it isn't said again, at the door or every 10 minutes. One that repeats keeps
        its schedule, and one that hasn't rung yet is left alone."""
        row = self.db.one("SELECT * FROM reminders WHERE id=?", (int(reminder_id),))
        if row is None:
            raise KeyError(f"no reminder {reminder_id}")
        if row["status"] == "fired" or (row["fired_at"] and str(row["id"]) in self._until()):
            self.db.execute("UPDATE reminders SET status='cancelled' WHERE id=?", (row["id"],))
            self.until_done(row["id"], False)
        return self._fmt(row)

    def _away(self) -> "list[int] | None":
        try:
            return json.loads(self.db.get_setting(AWAY_KEY) or "null")
        except ValueError:
            return None

    async def on_presence(self, event: Any) -> None:
        """A one-off that rang to an empty house is said once more when he's back, unless he answered it."""
        state = (getattr(event, "data", event) or {}).get("state")
        away = self._away()
        if state == "away" and away is None:
            self.db.set_setting(AWAY_KEY, "[]")
        elif state == "home" and away is not None:
            self.db.set_setting(AWAY_KEY, "null")
            for reminder_id in away:
                row = self.get(reminder_id)
                if row and row["status"] == "fired":  # not cancelled or "done" since
                    # it just rang again, so "snooze that" means this one
                    self.db.execute("UPDATE reminders SET fired_at=? WHERE id=?",
                                    (self.clock.now().timestamp(), reminder_id))
                    await self._deliver({"id": row["id"], "kind": "reminder", "room": None,
                                         "text": f"{row['text']} (it came due while you were out)"})

    def outages(self) -> "list[dict[str, Any]]":
        """The last seven times Basil wasn't running for over five minutes, oldest first."""
        try:
            return json.loads(self.db.get_setting(OUTAGES_KEY) or "[]")
        except ValueError:
            return []

    def _walls(self) -> "dict[str, str]":
        try:
            return json.loads(self.db.get_setting(WALL_KEY) or "{}")
        except ValueError:
            return {}

    def _wall(self, reminder_id: int, due: datetime) -> datetime:
        """The time of day the user asked for, when the last one fell in the hour that a clock change skipped."""
        asked = self._walls().get(str(reminder_id))
        return due.replace(hour=int(asked[:2]), minute=int(asked[3:])) if asked else due

    def _keep_wall(self, reminder_id: int, due: datetime) -> None:
        walls, key = self._walls(), str(reminder_id)
        real = datetime.fromtimestamp(due.timestamp(), tz=due.tzinfo)
        if (real.hour, real.minute) != (due.hour, due.minute):
            walls[key] = f"{due:%H:%M}"
        elif walls.pop(key, None) is None:
            return
        self.db.set_setting(WALL_KEY, json.dumps(walls))

    def _clock_went_back(self, now: datetime) -> None:
        """The PC's clock was ahead and is right again. What "rang" in days that haven't come yet goes back to when it
        was due; a repeating one had moved on to after those days, and would have stayed silent until then. One that rang
        less than an hour early was heard, and isn't told twice."""
        ahead = self.db.query("SELECT * FROM reminders WHERE fired_at>? AND status IN ('pending', 'fired')",
                              (now.timestamp() + 3600,))
        for row in ahead:
            due = datetime.fromtimestamp(row["due_at"], tz=now.tzinfo)
            if row["repeat"]:
                start = now - timedelta(days=1)
                due = due.replace(year=start.year, month=start.month, day=due.day if row["repeat"] == "monthly" else start.day)
                if row["repeat"] in ("weekly", "biweekly", "alternate"):
                    period = _EVERY_DAYS[row["repeat"]]
                    was = datetime.fromtimestamp(row["due_at"], tz=now.tzinfo).date()
                    due = _days_later(due, (was - due.date()).days % period)
                while due <= now:
                    due = next_repeat(due, row["repeat"]) or due + timedelta(days=1)
            elif due <= now:
                continue  # it was due by the right time too, and has been told as missed
            self.db.execute("UPDATE reminders SET status='pending', due_at=?, fired_at=NULL WHERE id=?",
                            (due.timestamp(), row["id"]))
        if ahead:
            log.info("the clock went back: %d reminder(s) put back on schedule", len(ahead))

    async def check_due(self) -> list[dict[str, Any]]:
        now = self.clock.now()
        last_alive = float(self.db.get_setting(ALIVE_KEY) or 0)
        if last_alive and now.timestamp() - last_alive > OUTAGE_AFTER_S:
            gap = {"start": last_alive, "minutes": round((now.timestamp() - last_alive) / 60)}
            self.db.set_setting(OUTAGES_KEY, json.dumps([*self.outages(), gap][-7:]))
            self._beat = 0.0  # write the new heartbeat now, so one gap is counted once
        if now.timestamp() < max(last_alive, self._beat) - 60:
            self._clock_went_back(now)
        if not 0 <= now.timestamp() - self._beat < 60:
            self._beat = now.timestamp()
            self.db.set_setting(ALIVE_KEY, str(self._beat))
        rows = self.db.query("SELECT * FROM reminders WHERE status='pending' AND due_at<=? ORDER BY due_at",
                             (now.timestamp(),))
        fired = []
        missed: list[str] = []
        for row in rows:
            nxt = next_repeat(self._wall(row["id"], datetime.fromtimestamp(row["due_at"], tz=now.tzinfo)), row["repeat"])
            again = self._until().get(str(row["id"]), 0)
            if nxt is None and again and now.timestamp() - row["due_at"] <= MISSED_AFTER_S:
                done = self.db.execute("UPDATE reminders SET due_at=?, fired_at=? WHERE id=? AND status='pending'",
                                       (now.timestamp() + AGAIN_S, now.timestamp(), row["id"]))
                left = self._until()
                left[str(row["id"])] = again - 1
                self.db.set_setting(UNTIL_KEY, json.dumps(left))
            elif nxt is not None:
                while nxt <= now:
                    nxt = next_repeat(nxt, row["repeat"]) or nxt
                self._keep_wall(row["id"], nxt)
                done = self.db.execute("UPDATE reminders SET due_at=?, fired_at=? WHERE id=? AND status='pending'",
                                       (nxt.timestamp(), now.timestamp(), row["id"]))
            else:
                done = self.db.execute("UPDATE reminders SET status='fired', fired_at=? WHERE id=? AND status='pending'",
                                       (now.timestamp(), row["id"]))
            if not done.rowcount:
                continue  # cancelled while an earlier one was being delivered
            if now.timestamp() - row["due_at"] > MISSED_AFTER_S:  # Basil or the PC was off: don't ring it late
                due = datetime.fromtimestamp(row["due_at"], tz=now.tzinfo)
                day = "" if due.date() == now.date() else f"{due:%A} "
                missed.append(f"{day}{due.strftime('%I:%M %p').lstrip('0')}, {row['text']}")
                continue
            payload = {"id": row["id"], "kind": row["kind"], "text": row["text"], "room": row["room"]}
            await self.bus.publish("reminder.fired", payload)
            await self._deliver(payload)
            fired.append(payload)
            away = self._away()
            if (away is not None and row["kind"] == "reminder" and not row["repeat"] and row["text"] != "Alarm"
                    and row["id"] not in away):
                self.db.set_setting(AWAY_KEY, json.dumps([*away, row["id"]]))
        if missed:
            more = f"; and {len(missed) - 5} more" if len(missed) > 5 else ""
            payload = {"id": None, "kind": "missed", "room": None,
                       "text": f"These came due while I wasn't running: {'; '.join(missed[:5])}{more}."}
            if self.stop_cause is not None and last_alive:
                why = await asyncio.to_thread(self.stop_cause, last_alive)
                payload["text"] += f" {why}" if why else ""
            await self.bus.publish("reminder.missed", payload)
            await self._deliver(payload)
        return fired

    async def _deliver(self, payload: dict[str, Any]) -> None:
        if self.notify is not None:
            try:
                await self.notify(payload)
            except Exception:  # noqa: BLE001
                log.exception("reminder notification failed")

    async def run(self, interval: float = 1.0) -> None:
        while True:
            try:
                await self.check_due()
            except Exception:  # noqa: BLE001
                log.exception("reminder check failed")
            await asyncio.sleep(interval)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self.run(), name="reminders")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_reminder_tools(registry: ToolRegistry, service: ReminderService, journal: Any = None) -> None:
    async def remember(kind: str, label: str, inverse: dict[str, Any], c: ToolContext) -> None:
        if journal is not None:  # "undo" cancels what Basil just set, or brings back what he just cancelled
            await journal.record(kind, label, inverse, source=c.source)

    async def set_reminder(a: dict[str, Any], c: ToolContext) -> Any:
        row = service.add(a["text"], a["when"], repeat=a.get("repeat", ""), room=a.get("room") or c.room)
        await remember("reminder_cancel", f"reminder: {row['text']}", {"id": row["id"], "what": "reminder"}, c)
        return row

    async def set_timer(a: dict[str, Any], c: ToolContext) -> Any:
        seconds = float(a.get("minutes", 0)) * 60 + float(a.get("seconds", 0))
        if seconds <= 0:
            raise ValueError("give minutes or seconds")
        row = service.add(a.get("label") or "Timer", timedelta(seconds=seconds), kind="timer", room=a.get("room") or c.room)
        await remember("reminder_cancel", f"timer: {row['text']}", {"id": row["id"], "what": "timer"}, c)
        return row

    async def list_reminders(a: dict[str, Any], c: ToolContext) -> Any:
        return service.list(bool(a.get("include_done", False)))

    async def cancel_reminder(a: dict[str, Any], c: ToolContext) -> Any:
        row = service.get(int(a["id"]))
        cancelled = service.cancel(int(a["id"]))
        if cancelled and row is not None:
            await remember("reminder_restore", f"cancel {row['kind']}: {row['text']}", {"id": row["id"]}, c)
        return {"cancelled": cancelled}

    specs = [
        # no relative example to copy: a small model set "in 20 minutes" when no time was said (Dec 8 model run)
        ("set_reminder", "Set a reminder for a time the user said. If they gave no time, don't call this: ask them "
                         "when. 'when' is their time, such as 'at 6:30 pm', 'tomorrow at 9', 'friday at 7am', "
                         "'in N minutes' or an ISO time. Optional repeat: daily, weekdays, weekends, weekly, "
                         "alternate (every other day), biweekly, monthly (days 1 to 28 only).",
         obj_schema({"text": {"type": "string", "minLength": 1}, "when": {"type": "string"},
                     "repeat": {"type": "string", "enum": list(REPEATS)}, "room": {"type": "string"}},
                    ["text", "when"]), set_reminder),
        ("set_timer", "Start a countdown timer.",
         obj_schema({"minutes": {"type": "number", "minimum": 0}, "seconds": {"type": "number", "minimum": 0},
                     "label": {"type": "string"}, "room": {"type": "string"}}), set_timer),
        ("list_reminders", "List pending reminders and timers.",
         obj_schema({"include_done": {"type": "boolean"}}), list_reminders),
        ("cancel_reminder", "Cancel a reminder or timer by id.",
         obj_schema({"id": {"type": "integer"}}, ["id"]), cancel_reminder),
    ]
    for name, description, schema, handler in specs:
        registry.register(Tool(name, description, schema, handler, category="reminders"))
