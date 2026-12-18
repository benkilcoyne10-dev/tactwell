"""Term start: whether the VA school certification has shown up, books, and what's due the first week.

The user gives each term its first day. Certification counts as seen when a VA or school email about it arrived near
that term (only the date and the sender's domain are kept, never the words), or when the user says it's done. One
heads-up in the last two weeks, only if Gmail was checked and nothing came. Nothing is sent to the VA or school.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timedelta
from email.utils import parseaddr
from typing import Any

from .utilities import _sent

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS terms(
    name TEXT PRIMARY KEY COLLATE NOCASE,
    start TEXT NOT NULL,
    certified TEXT NOT NULL DEFAULT '',   -- why it counts: "you said so" or "email from va.gov, Dec 3"
    books INTEGER NOT NULL DEFAULT 0
);
"""
DOMAINS = ("va.gov", "saintpaul.edu", "minnstate.edu")
QUERY = "{certification certified certify} {" + " ".join(f"from:{d}" for d in DOMAINS) + "}"
# something that happened ("has been certified", "certification submitted"), never a request for it
_CERT = re.compile(r"\b(?:(?:has been|have been|was|were|is now|successfully|we(?:'ve| have)?)\s+(?:\w+\s+)?"
                   r"certified|certification\s+(?:\w+\s+){0,3}?(?:submitted|processed|complete[d]?|sent|approved|"
                   r"received)|(?:submitted|processed|approved|received)\s+(?:\w+\s+){0,3}?certification)\b", re.I)
_NOT_YET = re.compile(r"\b(?:reminder|please (?:submit|complete|verify|request)|submit your|action (?:is )?required|"
                      r"not (?:yet )?(?:been )?(?:certified|submitted|received)|once|after (?:you|your))\b", re.I)
_ABOUT = re.compile(r"enrol+ment|gi bill|chapter 3[0-9]|veteran|\bVA\b", re.I)
BEFORE = 75  # days before a term that its certification mail can arrive; older mail is about another term
WARN = 14
CHECK_EVERY = timedelta(hours=6)
_LIST = re.compile(r"^(?:what(?:'s| is) (?:on )?)?(?:my |the )?term(?: start)? checklist$", re.I)
_BOOKS = re.compile(r"^i(?:'ve| have)? (?:got|bought|have) (?:all )?my (?:school )?books$", re.I)


def _short(d: date) -> str:
    return f"{d:%b} {d.day}"


def cert_mail(mail: dict[str, Any], tz: Any) -> tuple[date, str] | None:
    """(day, sender domain) when this is a VA or school email about the enrollment certification."""
    address = str(mail.get("from_addr") or "") or parseaddr(str(mail.get("from") or ""))[1]
    host = address.rpartition("@")[2].lower()
    domain = next((d for d in DOMAINS if host == d or host.endswith("." + d)), "")
    text = f"{mail.get('subject') or ''} {mail.get('snippet') or ''}"
    sent = _sent(mail.get("date"), tz)
    if not domain or sent is None or not _CERT.search(text) or _NOT_YET.search(text) or not _ABOUT.search(text):
        return None
    return sent.date(), domain


NEW_TERM_DAYS = 60  # a start moved further than this is another term under a reused name


class Terms:
    def __init__(self, db: Any, clock: Any, courses: Any = None, google: Any = None) -> None:
        self.db = db
        self.undo: Any = None  # set by the app
        self.clock = clock
        self.courses = courses
        self.google = google  # real Gmail only (the app passes None for the simulator)
        self.checked: datetime | None = None
        db.conn.executescript(SCHEMA)

    def next(self) -> dict[str, Any] | None:
        """The term coming up, or the one in its first week."""
        since = (self.clock.now().date() - timedelta(days=7)).isoformat()
        return self.db.one("SELECT * FROM terms WHERE start>=? ORDER BY start LIMIT 1", (since,))

    def set(self, name: str = "", start: str = "", certified: bool | None = None,
            books: bool | None = None) -> dict[str, Any]:
        name = " ".join(name.split())[:60]
        self.checked = None  # another start date is another search window
        row = self.db.one("SELECT * FROM terms WHERE name=?", (name,)) if name else self.next()
        if start:
            date.fromisoformat(start)
        if row is None:
            if not name or not start:
                raise ValueError("a new term needs a name and its first day")
            row = {"name": name, "start": start, "certified": "", "books": 0}
        elif start and start != row["start"]:
            moved = abs((date.fromisoformat(start) - date.fromisoformat(row["start"])).days)
            row = {**row, "start": start, **({"certified": "", "books": 0} if moved > NEW_TERM_DAYS else {})}
        if certified is not None:
            row["certified"] = "you said so" if certified else ""
        if books is not None:
            row["books"] = int(books)
        self.db.execute("INSERT OR REPLACE INTO terms(name, start, certified, books) VALUES(?,?,?,?)",
                        (row["name"], row["start"], row["certified"], row["books"]))
        return row

    async def check_mail(self) -> bool:
        """Look for the certification mail. True when Gmail answered recently (so "none seen" can be said)."""
        now = self.clock.now()
        term = self.next()
        if self.google is None or term is None or term["certified"]:
            return False
        if self.checked is not None and now - self.checked < CHECK_EVERY:
            return True
        try:
            mails = await asyncio.wait_for(self.google.emails(hours=24 * BEFORE, limit=25, query=QUERY), 8)
        except Exception:  # noqa: BLE001 - not checked is said as not checked, never as "nothing came"
            log.debug("terms: mail check failed", exc_info=True)
            return False
        self.checked = now
        start = date.fromisoformat(term["start"])
        for mail in mails:
            hit = cert_mail(mail, now.tzinfo)
            if hit and start - timedelta(days=BEFORE) <= hit[0] <= start + timedelta(days=7):
                self.db.execute("UPDATE terms SET certified=? WHERE name=?",
                                (f"email from {hit[1]}, {_short(hit[0])}", term["name"]))
                break
        return True

    async def status(self) -> dict[str, Any] | None:
        checked = await self.check_mail()
        term = self.next()
        if term is None:
            return None
        today = self.clock.now().date()
        start = date.fromisoformat(term["start"])
        first_week: list[str] | None = None
        if self.courses is not None and getattr(self.courses, "enabled", False):
            ahead = await self.courses.upcoming(max(1, (start - today).days + 7))
            first_week = [str(i["title"]) for i in ahead
                          if start <= datetime.fromisoformat(i["due"]).date() < start + timedelta(days=7)]
        return {"name": term["name"], "start": term["start"], "days_left": (start - today).days,
                "certification": term["certified"], "mail_checked": checked, "books": bool(term["books"]),
                "first_week_due": first_week}

    async def line(self) -> str:
        s = await self.status()
        if s is None:
            return "No term saved yet. Tell me its name and first day."
        left = s["days_left"]
        when = f"in {left} day{'s' if left != 1 else ''}" if left > 0 else "today" if left == 0 else "this week"
        verb = "started" if left < 0 else "starts"
        cert = s["certification"] or ("no email seen yet" if s["mail_checked"] else "not confirmed, and I couldn't check mail")
        due = s["first_week_due"]
        if due is None:
            week = "no course calendar to read"
        elif not due:
            week = "nothing on the course calendar yet"
        else:
            week = f"{len(due)} due, first {due[0]}"
        return (f"{s['name']} {verb} {_short(date.fromisoformat(s['start']))}, {when}. VA certification: {cert}. "
                f"Books: {'done' if s['books'] else 'not marked'}. First week: {week}.")

    async def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        checked = await self.check_mail()
        term = self.next()
        if not checked or term is None or term["certified"]:
            return []
        left = (date.fromisoformat(term["start"]) - now.date()).days
        if not 0 <= left <= WARN:
            return []
        text = (f"No VA school certification email seen for {term['name']}, which starts "
                f"{'today' if left == 0 else f'in {left} day' + ('s' if left != 1 else '')}")
        return [{"key": f"termcert:{term['name']}:{now.date()}", "kind": "course", "icon": "tasks", "tone": "warn",
                 "text": text, "rank": 4, "urgent": False, "say": text + "."}]

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        t = text.strip().rstrip("?.! ")
        if _LIST.match(t):
            return await self.line(), "terms"
        if _BOOKS.match(t) and (term := self.next()) is not None:
            name = self.set(books=True)["name"]
            if self.undo is not None and not term["books"]:
                await self.undo.record("term_books", f"books done: {name}", {"name": name}, source="voice")
            return f"Noted: books done for {name}.", "terms"
        return None


def register_term_tools(registry: Any, terms: Terms) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def listing(a: dict[str, Any], c: Any) -> Any:
        return {"term": await terms.status()}

    async def saving(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "terms are saved only from the user's own words"}
        try:
            return {"saved": terms.set(str(a.get("name") or ""), str(a.get("start") or ""),
                                       a.get("certified"), a.get("books"))}
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "term_checklist", "The coming school term: whether the VA / GI Bill certification email has been seen, books, "
        "and what's due the first week.", obj_schema(), listing, category="cos"))
    registry.register(Tool(
        "term_save", "Save a school term or tick it off when the user says so: name and start (YYYY-MM-DD) for a new one; "
        "certified or books true when he says that's done. Without a name it means the coming term.",
        obj_schema({"name": {"type": "string", "maxLength": 60}, "start": {"type": "string"},
                    "certified": {"type": "boolean"}, "books": {"type": "boolean"}}),
        saving, category="cos", skill_callable=False))
