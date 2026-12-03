"""Contradiction catcher (BACKLOG §23): two of the user's own records that disagree about a date or a time.

Compared in plain code, no model: his key dates against each other, against the calendar, and against a mission's
deadline, and a time or date that an email says has moved against both. Each disagreement shows both sources side by
side in heads-up on the day it's first found, once; nothing shows when they agree. Mail is read on this PC, and only
the sender's name and the new date or time are shown.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

KEY = "contradictions.seen"
AHEAD_DAYS = 120  # key dates this far out are checked
NEAR_DAYS = 45  # a calendar event further than this from the key date is a different occasion
SAME = 0.7  # share of title words two entries need in common to be about the same thing
_SKIP = {"the", "and", "for", "with", "day"}
log = logging.getLogger(__name__)

MAIL_DAYS = 14  # how far back a "this moved" email still counts
MAIL_EVERY = timedelta(hours=1)  # heads-up is built often; Gmail is asked at most this often
MAIL_QUERY = ('in:inbox -category:promotions -category:social '
              '{moved rescheduled postponed "new time" "new date" "changed to" "pushed back"}')
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MOVED = re.compile(r"\b(?:(?:moved|rescheduled|pushed(?: back)?|changed|postponed)\b[^.!?]{0,40}?\b(?:to|for|until)\b"
                    r"|new (?:date|time)(?: is|:))\s*([^.!?]{3,60})", re.I)
_DAY = re.compile(r"\b(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?(?!\d|:)"
                  r"(?:,?\s+(\d{4}))?|(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?)", re.I)
_TIME = re.compile(r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])m\b", re.I)


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(title).lower()) if len(w) > 2 and w not in _SKIP}


def same_subject(a: str, b: str) -> bool:
    x, y = _words(a), _words(b)
    return len(x & y) >= 2 and len(x & y) / len(x | y) >= SAME


def _say(day: str, time_: str = "") -> str:
    d = date.fromisoformat(day)
    text = f"{d:%a %b} {d.day}, {d.year}"
    if time_:
        t = datetime.strptime(time_[:5], "%H:%M")
        text += f" at {t.hour % 12 or 12}:{t:%M} {t:%p}"
    return text


def _found(subject: str, one: str, one_when: str, two: str, two_when: str) -> dict[str, Any]:
    return {"key": f"clash:{subject.lower()}:{one_when}:{two_when}", "subject": subject,
            "text": f"Two records disagree on \"{subject}\": {one} says {one_when}; {two} says {two_when}"}


def moved_to(text: str, sent: date) -> tuple[str, str]:
    """(ISO day, "HH:MM") that an email says something moved to; either is "" when it isn't stated. A weekday alone
    is too loose to count."""
    text = re.sub(r"\b([ap])\.\s?m\.?", r"\1m", text, flags=re.I)
    text = re.sub(r"\b(jan|feb|mar|apr|aug|sep|sept|oct|nov|dec)\.", r"\1", text, flags=re.I)
    for m in _MOVED.finditer(text):
        tail, day, at = m.group(1), "", ""
        d, t = _DAY.search(tail), _TIME.search(tail)
        if d and d.start() <= 25:  # further along it belongs to some other sentence part
            month = _MONTHS.index(d[1][:3].lower()) + 1 if d[1] else int(d[4])
            year = d[3] or d[6]
            try:
                got = date(int(year) + (2000 if len(year) == 2 else 0) if year else sent.year, month, int(d[2] or d[5]))
                if not year and got < sent - timedelta(days=30):
                    got = got.replace(year=got.year + 1)
                day = got.isoformat()
            except ValueError:
                pass
        if t and t.start() <= (45 if day else 25):
            at = f"{int(t[1]) % 12 + (12 if t[3].lower() == 'p' else 0):02d}:{t[2] or '00'}"
        if day or at:
            return day, at
    return "", ""


def _about(title: str, subject: str) -> bool:
    x = _words(title)
    both = x & _words(subject)
    return len(both) >= 2 and len(both) / len(x) >= SAME


def find_mail(dates: list[dict[str, Any]], events: list[dict[str, Any]], mails: list[dict[str, Any]],
              today: date) -> list[dict[str, Any]]:
    """Emails (newest first, each with "text" and "sent") that move something the user's records still show elsewhere."""
    records: dict[str, list[tuple[str, str, str]]] = {}  # title -> [(source, day, time)]
    for source, rows in (("your calendar", events), ("your key dates", dates)):
        for r in rows:
            start = str(r.get("start") or "")
            day = str(r.get("date") or start[:10])
            at = "" if r.get("all_day") else str(r.get("time") or start[11:16])[:5]
            if today.isoformat() <= day <= (today + timedelta(days=AHEAD_DAYS)).isoformat():
                records.setdefault(str(r.get("title") or ""), []).append((source, day, at))
    out: list[dict[str, Any]] = []
    for title, rows in records.items():
        for mail in mails:
            if not _about(title, str(mail.get("subject") or "")):
                continue
            day, at = moved_to(str(mail.get("text") or ""), mail["sent"])
            if not (day or at):
                continue
            # the newest email that states a new value settles it; any record that already matches means no clash
            if not any((not day or d == day) and (not at or not t or t == at) for _, d, t in rows):
                source, d, t = min(rows, key=lambda r: r[1])
                sender = " ".join(str(mail.get("from") or "someone").split())[:40]
                out.append(_found(title, source, _say(d, t if at else ""),
                                  f"an email from {sender}", _say(day or d, at)))
            break
    return out


def find(dates: list[dict[str, Any]], events: list[dict[str, Any]], missions: list[dict[str, Any]],
         today: date) -> list[dict[str, Any]]:
    ahead = [d for d in dates if today.isoformat() <= d["date"] <= (today + timedelta(days=AHEAD_DAYS)).isoformat()]
    out: list[dict[str, Any]] = []
    for n, k in enumerate(ahead):
        title, day, at = k["title"], k["date"], str(k.get("time") or "")
        for other in ahead[n + 1:]:
            if other["title"].lower() == title.lower() and other["date"] != day:
                out.append(_found(title, "one key date", _say(day), "another key date", _say(other["date"])))
        near = []
        for e in events:
            start = str(e.get("start") or "")
            if e.get("all_day"):
                start = start[:10]  # an all-day entry states no time, so it can't disagree about one
            try:
                gap = abs((date.fromisoformat(start[:10]) - date.fromisoformat(day)).days)
            except ValueError:
                continue
            if gap <= NEAR_DAYS and same_subject(title, str(e.get("title") or "")):
                near.append((gap, start))
        if not near:
            continue
        on_day = [s for gap, s in near if gap == 0]
        if not on_day:
            start = min(near)[1]
            out.append(_found(title, "your key dates", _say(day), "your calendar", _say(start[:10])))
        elif at and all(len(s) >= 16 and s[11:16] != at[:5] for s in on_day):
            out.append(_found(title, "your key dates", _say(day, at), "your calendar", _say(day, on_day[0][11:16])))
    for m in missions:
        tag = str(m.get("id") or "").replace("_", " ")
        tagged = [d for d in ahead if str(d.get("tag") or "").lower() == tag]
        deadline = str(m.get("deadline") or "")
        if not deadline or not tagged or any(d["date"] == deadline for d in tagged):
            continue
        for d in tagged:
            if d["title"].lower().endswith(" due"):
                out.append(_found(d["title"], "your key dates", _say(d["date"]),
                                  f"the {m.get('name') or tag} mission deadline", _say(deadline)))
    return out


class Contradictions:
    def __init__(self, db: Any, keydates: Any, missions: Any = None, google: Any = None) -> None:
        self.db, self.keydates, self.missions = db, keydates, missions
        # the fixture calendar is demo data and never passes as real
        self.google = google if google is not None and getattr(google, "name", "") != "fixture" else None
        self._mails: tuple[datetime, list[dict[str, Any]]] | None = None

    async def _moves(self, now: datetime, titles: list[str]) -> list[dict[str, Any]]:
        """Recent mail that mentions a move and is about one of ``titles``, with its body read once an hour."""
        if self._mails is not None and now - self._mails[0] < MAIL_EVERY:
            return self._mails[1]
        out = []
        for mail in await self.google.emails(hours=24 * MAIL_DAYS, limit=30, query=MAIL_QUERY):
            subject = str(mail.get("subject") or "")
            if not any(_about(t, subject) for t in titles):
                continue
            try:
                sent = parsedate_to_datetime(str(mail.get("date") or "")).date()
            except (TypeError, ValueError):
                sent = now.date()
            body = await self.google.message_text(str(mail.get("id") or ""), limit=2000)
            out.append({**mail, "sent": sent, "text": f"{subject}. {body or mail.get('snippet') or ''}"})
        self._mails = (now, out)
        return out

    async def check(self, now: datetime) -> list[dict[str, Any]]:
        dates = [d for d in self.keydates.all() if not d.get("routine")]  # one title on many days isn't a clash
        missions = self.missions.board()["missions"] if self.missions is not None else []
        events: list[dict[str, Any]] = []
        if self.google is not None:
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            events = await self.google.events(start, start + timedelta(days=AHEAD_DAYS + NEAR_DAYS))
        found = find(dates, events, missions, now.date())
        if self.google is not None:
            try:
                mails = await self._moves(now, [str(r.get("title") or "") for r in [*dates, *events]])
                found += find_mail(dates, events, mails, now.date())
            except Exception:  # noqa: BLE001 - mail being unreachable must not hide the other disagreements
                log.warning("contradiction catcher couldn't read mail", exc_info=True)
        return found

    async def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        found = await self.check(now)
        try:
            seen = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except ValueError:
            seen = {}
        seen = seen if isinstance(seen, dict) else {}
        today = now.date().isoformat()
        new = {f["key"]: today for f in found if f["key"] not in seen}
        if new:
            self.db.set_setting(KEY, json.dumps({**seen, **new}))
            seen.update(new)
        return [{"key": f["key"], "kind": "deadline", "icon": "flag", "tone": "warn", "text": f["text"],
                 "short": f"Dates disagree: {f['subject']}", "urgent": False, "rank": 3,
                 "say": f"Heads up: {f['text']}."}
                for f in found if seen[f["key"]] == today]
