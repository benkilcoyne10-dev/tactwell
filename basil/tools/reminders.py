"""Timers and reminders, stored in SQLite and fired by a small scheduler loop."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from ..clock import Clock
from ..db import Database
from ..events import EventBus
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

log = logging.getLogger(__name__)

UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "d": 86400, "day": 86400, "days": 86400}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
REPEATS = ("", "daily", "weekdays", "weekly")
_DAYS = "today|tonight|tomorrow|" + "|".join(WEEKDAYS)
PARTS = {"morning": ("am", "9 am"), "afternoon": ("pm", "1 pm"), "evening": ("pm", "6 pm"), "night": ("pm", "8 pm")}


def parse_duration(text: str) -> float | None:
    """'10 minutes', '1h30m', '90s', 'an hour', '1 hour and 30 minutes' -> seconds."""
    value = text.strip().lower()
    value = re.sub(r"\bhalf an hour\b", "30 minutes", value)
    value = re.sub(r"\b(an|a)\s+(hour|minute|second|day)\b", r"1 \2", value)
    value = re.sub(r"(?<![\d.])(\d+) (hour|minute|day)s? and a half\b",
                   lambda m: f"{m.group(1)}.5 {m.group(2)}s", value)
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


def _plain_day(value: str) -> str:
    """Spoken day phrases in the form parse_when reads: "next tuesday" -> "tuesday", "by friday" -> "friday",
    "friday evening at 7" -> "friday 7 pm", "tomorrow morning" -> "tomorrow 9 am"."""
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


def parse_when(text: str, now: datetime) -> datetime:
    """Parse when a reminder is due. Accepts ISO times, 'in 10 minutes', 'at 7:30 pm',
    'tomorrow at 9', 'friday at 6pm', '18:00'."""
    from ..timewords import normalize_times

    raw = normalize_times(text.strip())  # "330 pm" -> "3:30 PM" (Dec 7)
    value = raw.lower()
    try:
        moment = datetime.fromisoformat(raw)
        return moment if moment.tzinfo else moment.replace(tzinfo=now.tzinfo)
    except ValueError:
        pass
    if value.startswith("in "):
        seconds = parse_duration(value[3:])
        if seconds is None or seconds <= 0:
            raise ValueError(f"couldn't understand '{text}'")
        return after(now, seconds)
    seconds = parse_duration(value)
    if seconds is not None and not re.search(r"\b(am|pm)\b", value):
        return after(now, seconds)
    value = _plain_day(value)
    day = now.date()
    explicit_day = False
    match = re.match(rf"^({_DAYS})\b\s*(?:at\s+)?(.*)$", value)
    if match:
        word, value = match.group(1), match.group(2).strip()
        explicit_day = True
        if word == "tomorrow":
            day = day + timedelta(days=1)
        elif word in WEEKDAYS:
            ahead = (WEEKDAYS.index(word) - now.weekday()) % 7 or 7
            day = day + timedelta(days=ahead)
        if not value:
            value = "9:00" if word not in ("tonight",) else "8 pm"
    value = re.sub(r"^at\s+", "", value)
    parsed = _clock_time(value)
    if parsed is None:
        raise ValueError(f"couldn't understand when '{text}' is")
    hour = parsed[0]
    # "9" or "7:30" with no am/pm (and no leading zero, as in "09:00"): tonight means the evening, and today or no
    # day at all means the next 9 o'clock to come, morning or evening ("at 7" said at 6 PM is 7 PM, not 7 AM)
    bare = 1 <= hour <= 11 and not re.search(r"[ap]\.?m\.?$", value) and not value.startswith("0")
    moment = datetime.combine(day, datetime.min.time(), tzinfo=now.tzinfo).replace(hour=hour, minute=parsed[1])
    word = match.group(1) if match else ""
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
    return moment


def _days_later(moment: datetime, days: int) -> datetime:
    """The same wall time ``days`` later. With no time zone set, the clock's time zone is a fixed offset
    (datetime.now().astimezone()), which can't follow a daylight saving change: there the PC's own rules decide,
    or a 9 PM reminder set before the change fires at 8 or 10 PM ever after (D15-7)."""
    if type(moment.tzinfo) is timezone:
        return (moment.replace(tzinfo=None) + timedelta(days=days)).astimezone()
    return moment + timedelta(days=days)


def next_repeat(moment: datetime, repeat: str) -> datetime | None:
    if repeat == "daily":
        return _days_later(moment, 1)
    if repeat == "weekly":
        return _days_later(moment, 7)
    if repeat == "weekdays":
        nxt = _days_later(moment, 1)
        while nxt.weekday() >= 5:
            nxt = _days_later(nxt, 1)
        return nxt
    return None


NotifyFn = Callable[[dict[str, Any]], Awaitable[Any]]


class ReminderService:
    def __init__(self, db: Database, bus: EventBus, clock: Clock, notify: NotifyFn | None = None) -> None:
        self.db = db
        self.bus = bus
        self.clock = clock
        self.notify = notify
        self._task: asyncio.Task[Any] | None = None

    def add(self, text: str, when: str | datetime, kind: str = "reminder", repeat: str = "",
            room: str | None = None) -> dict[str, Any]:
        if repeat not in REPEATS:
            raise ValueError("repeat must be one of daily, weekdays, weekly")
        now = self.clock.now()
        due = when if isinstance(when, datetime) else parse_when(when, now)
        if due <= now - timedelta(seconds=1):
            raise ValueError("that time has already passed")
        while repeat == "weekdays" and due.weekday() >= 5:  # "every weekday" said on a Friday starts Monday
            due += timedelta(days=1)
        cursor = self.db.execute(
            "INSERT INTO reminders(kind, text, due_at, repeat, room, status, created_at) VALUES(?,?,?,?,?,?,?)",
            (kind, text, due.timestamp(), repeat, room, "pending", now.timestamp()))
        return self.get(int(cursor.lastrowid))  # type: ignore[return-value]

    def get(self, reminder_id: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM reminders WHERE id=?", (reminder_id,))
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
        return self.db.execute("UPDATE reminders SET status='cancelled' WHERE id=? AND status='pending'",
                               (reminder_id,)).rowcount > 0

    def snooze(self, reminder_id: int, minutes: int = 60) -> dict[str, Any]:
        """Bring a reminder back in ``minutes`` (from a notification's Snooze button). A one-off copy, so a
        repeating reminder keeps its own schedule."""
        row = self.db.one("SELECT * FROM reminders WHERE id=?", (int(reminder_id),))
        if row is None:
            raise KeyError(f"no reminder {reminder_id}")
        minutes = max(1, min(int(minutes), 24 * 60))
        return self.add(row["text"], self.clock.now() + timedelta(minutes=minutes), kind=row["kind"],
                        room=row["room"])

    async def check_due(self) -> list[dict[str, Any]]:
        now = self.clock.now()
        rows = self.db.query("SELECT * FROM reminders WHERE status='pending' AND due_at<=? ORDER BY due_at",
                             (now.timestamp(),))
        fired = []
        for row in rows:
            nxt = next_repeat(datetime.fromtimestamp(row["due_at"], tz=now.tzinfo), row["repeat"])
            if nxt is not None:
                while nxt <= now:
                    nxt = next_repeat(nxt, row["repeat"]) or nxt
                done = self.db.execute("UPDATE reminders SET due_at=?, fired_at=? WHERE id=? AND status='pending'",
                                       (nxt.timestamp(), now.timestamp(), row["id"]))
            else:
                done = self.db.execute("UPDATE reminders SET status='fired', fired_at=? WHERE id=? AND status='pending'",
                                       (now.timestamp(), row["id"]))
            if not done.rowcount:
                continue  # cancelled while an earlier one was being delivered
            payload = {"id": row["id"], "kind": row["kind"], "text": row["text"], "room": row["room"]}
            await self.bus.publish("reminder.fired", payload)
            if self.notify is not None:
                try:
                    await self.notify(payload)
                except Exception:  # noqa: BLE001
                    log.exception("reminder notification failed")
            fired.append(payload)
        return fired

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
        now = service.clock.now()
        due = after(now, seconds)
        row = service.add(a.get("label") or "Timer", due, kind="timer", room=a.get("room") or c.room)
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
                         "'in N minutes' or an ISO time. Optional repeat: daily, weekdays, weekly.",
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
