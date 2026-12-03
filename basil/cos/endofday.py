"""End-of-day shutdown: "shut down my day" answers with what got done today and what's first tomorrow.

Only when the user asks (never prompted), from his own records, in plain code. A calendar that isn't really connected
is left out, so demo events never pass as his.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

log = logging.getLogger(__name__)

_ASK = re.compile(r"^(?:(?:shut ?down|wrap up|close out|end) (?:my |the )day|end of (?:the )?day(?: review)?|"
                  r"(?:the |my )?(?:evening|end of day) shut ?down)$", re.I)


def _clock(d: datetime) -> str:
    return d.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _some(items: list[str], n: int = 4) -> str:
    return "; ".join(items[:n]) + (f"; and {len(items) - n} more" if len(items) > n else "")


class EndOfDay:
    def __init__(self, db: Any, clock: Any, reminders: Any = None, google: Any = None, captainslog: Any = None) -> None:
        self.db, self.clock, self.reminders, self.google, self.log = db, clock, reminders, google, captainslog

    def done(self, today: date) -> list[str]:
        tz = self.clock.now().tzinfo
        start = datetime.combine(today, time(0), tzinfo=tz).timestamp()
        rows = self.db.query(
            "SELECT title AS what, done_at AS at FROM tasks WHERE state='done' AND done_at>=? "
            "UNION ALL SELECT what, closed_at AS at FROM open_loops WHERE status='closed' AND closed_at>=? "
            "ORDER BY at", (start, start))
        out = [str(r["what"]).rstrip(".") for r in rows]
        if self.log is not None:  # focus blocks, night-shift jobs and decisions, in the captain's log's own words
            try:
                for line in self.log.compose(today)["lines"]:
                    head, _, body = line.partition(": ")
                    if head in ("Work and training", "Decided"):
                        bits = [b for b in body.split("; ") if b != "no training logged"]
                        if bits:
                            out.append(("decided " if head == "Decided" else "") + "; ".join(bits))
            except Exception:  # noqa: BLE001
                log.debug("endofday: captain's log failed", exc_info=True)
        return out

    async def first(self, day: date) -> list[str]:
        """The first calendar event, the first reminder and anything the user owes that is due on ``day``."""
        tz = self.clock.now().tzinfo
        start = datetime.combine(day, time(0), tzinfo=tz)
        out: list[str] = []
        if getattr(self.google, "name", "") == "google":
            try:
                events = await self.google.events(start, start + timedelta(days=1))
                timed = sorted((datetime.fromisoformat(e["start"]).astimezone(tz), str(e["title"]))
                               for e in events if not e.get("all_day"))
                timed = [t for t in timed if t[0].date() == day]
                if timed:
                    out.append(f"{timed[0][1]} at {_clock(timed[0][0])}")
            except Exception:  # noqa: BLE001
                log.warning("endofday: calendar read failed", exc_info=True)
                out.append("the calendar didn't answer")
        if self.reminders is not None:
            due = [r for r in self.reminders.list() if datetime.fromisoformat(r["due"]).date() == day]
            if due:
                out.append(f"reminder at {_clock(datetime.fromisoformat(due[0]['due']))}: {due[0]['text']}")
        owed = self.db.query("SELECT what FROM open_loops WHERE status='open' AND direction='i_owe' AND due LIKE ? "
                             "ORDER BY created_at", (f"{day.isoformat()}%",))
        if owed:
            out.append("due: " + _some([str(r["what"]).rstrip(".") for r in owed], 3))
        return out

    async def spoken(self) -> str:
        now = self.clock.now()
        today = now.date() - timedelta(days=1 if now.hour < 4 else 0)  # past midnight, the day isn't over yet
        done = self.done(today)
        ahead = await self.first(today + timedelta(days=1))
        got = f"Done today: {_some(done)}." if done else "Nothing marked done today."
        nxt = f"First tomorrow: {'. Also '.join(ahead)}." if ahead else "Nothing timed or due tomorrow in my records."
        return f"{got} {nxt}"

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person or not _ASK.match(text.strip(" .?!")):
            return None
        return await self.spoken(), "end_of_day"
