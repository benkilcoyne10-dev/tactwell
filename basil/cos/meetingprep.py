"""Meeting prep: an hour before a calendar event with a person or organization in it, one card with what to know.

Who's in it: the attendees other than the user, a name after "with" in the title ("VBOC call with Dana"), and any
short all-caps organization in the title (VBOC, SCORE) that the user's own mail or notes actually mention. For them:
the last three email threads, open loops either way, decisions and memories that name them, and the event's own
notes. Real calendar, mail and memory only; no model call. The demo calendar never gets a prep card.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)
LEAD_MIN = 60
_WITH = re.compile(r"\bwith\s+((?:Dr\.?\s+)?[A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){0,2})")
_ORG = re.compile(r"\b[A-Z][A-Z0-9&]{2,5}\b")
_NOT_ORGS = {"AM", "PM", "CST", "CDT", "EST", "EDT", "PST", "PDT", "UTC", "TBD", "ETA", "FYI", "ASAP", "RSVP",
             "LLC", "INC", "USA", "ZOOM", "CALL", "MTG", "OOO", "WFH", "PTO"}


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _parse(value: Any, tz: Any) -> datetime | None:
    text = str(value or "")
    if len(text) <= 10:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.replace(tzinfo=tz) if moment.tzinfo is None else moment.astimezone(tz)


def _like(term: str) -> str:
    return "%" + term.replace("%", "").replace("_", "") + "%"


def _says(term: str, *texts: Any) -> bool:
    """The whole word, not a piece of one: "Ed" is not in "edited"."""
    pattern = rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])"
    return any(re.search(pattern, str(t or ""), re.I) for t in texts)


def who_from_title(title: str) -> tuple[list[str], list[str]]:
    """Names after "with" and organization-looking tokens in an event title."""
    names = [m.group(1).strip(" .") for m in _WITH.finditer(title)]
    names = [re.sub(r"\s+(?:and|&)\s+.*$", "", n) for n in names]
    orgs = [t for t in _ORG.findall(title) if t not in _NOT_ORGS and not any(t in n for n in names)]
    return names, orgs


class MeetingPrep:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.vboc: Any = None  # the drafted brief for the VBOC / MSBC call (cos/vbocbrief.py), set by the app

    def _mentioned(self, term: str) -> bool:
        """Does the user's own data mention this organization (so "SALE" in a title doesn't count as one)?"""
        like = _like(term)
        for sql in ("SELECT sender, subject, snippet FROM inbox_items WHERE (sender LIKE ? OR subject LIKE ? "
                    "OR snippet LIKE ?) AND source NOT IN ('fixture','demo') LIMIT 200",
                    "SELECT content FROM memories WHERE content LIKE ? AND status='active' LIMIT 200",
                    "SELECT who, what FROM open_loops WHERE (who LIKE ? OR what LIKE ?) LIMIT 200"):
            try:
                args = (like,) * sql.count("?")
                if any(_says(term, *dict(row).values()) for row in self.db.query(sql, args)):
                    return True
            except Exception:  # noqa: BLE001 - a table that doesn't exist yet just doesn't count
                continue
        return False

    def who(self, ev: dict[str, Any]) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for email in ev.get("attendees") or []:
            out.append({"kind": "email", "term": str(email), "label": str(email).split("@")[0]})
        names, orgs = who_from_title(str(ev.get("title") or ""))
        out += [{"kind": "name", "term": n.split()[0] if n.split()[0] not in ("Dr", "Dr.") else n, "label": n}
                for n in names]
        out += [{"kind": "org", "term": o, "label": o} for o in orgs if self._mentioned(o)]
        seen, unique = set(), []
        for w in out:
            key = w["term"].lower()
            if key not in seen:
                seen.add(key)
                unique.append(w)
        return unique

    def gather(self, people: list[dict[str, str]], ev: dict[str, Any]) -> dict[str, Any]:
        threads: dict[str, dict[str, Any]] = {}
        loops: list[dict[str, Any]] = []
        decisions: list[dict[str, Any]] = []
        memories: list[str] = []
        for w in people:
            like = _like(w["term"])
            try:
                rows = self.db.query("SELECT thread_id, msg_id, sender, subject, summary, snippet, received, created_at "
                                     "FROM inbox_items WHERE (sender LIKE ? OR subject LIKE ? OR snippet LIKE ?) "
                                     "AND source NOT IN ('fixture','demo') ORDER BY created_at DESC LIMIT 400",
                                     (like, like, like))
                rows = [r for r in rows if _says(w["term"], r["sender"], r["subject"], r["snippet"])][:40]
            except Exception:  # noqa: BLE001
                rows = []
            for r in rows:
                key = r["thread_id"] or r["subject"] or r["msg_id"]
                if key not in threads:
                    threads[key] = {"from": str(r["sender"] or "").split("<")[0].strip().strip('"'),
                                    "subject": r["subject"] or "", "gist": r["summary"] or r["snippet"] or "",
                                    "at": r["created_at"] or 0, "msg_id": r["msg_id"]}
            try:
                loops += [r for r in self.db.query(
                    "SELECT id, what, who, direction, due FROM open_loops WHERE status='open' "
                    "AND (who LIKE ? OR what LIKE ?)", (like, like)) if _says(w["term"], r["who"], r["what"])]
            except Exception:  # noqa: BLE001
                pass
            try:
                decisions += [r for r in self.db.query(
                    "SELECT id, what, why, day, topic FROM decisions WHERE what LIKE ? OR why LIKE ? OR topic LIKE ? "
                    "ORDER BY created_at DESC LIMIT 50", (like, like, like))
                    if _says(w["term"], r["what"], r["why"], r["topic"])][:3]
            except Exception:  # noqa: BLE001
                pass
            try:
                memories += [m["content"] for m in self.db.query(
                    "SELECT content FROM memories WHERE content LIKE ? AND status='active' AND kind != 'episode_summary' "
                    "ORDER BY updated_at DESC LIMIT 50", (like,)) if _says(w["term"], m["content"])][:3]
            except Exception:  # noqa: BLE001
                pass
        from ..redact import strip_street_address

        latest = sorted(threads.values(), key=lambda t: -float(t["at"] or 0))[:3]
        from .vbocbrief import CALL

        called = f"{ev.get('title') or ''} {' '.join(str(w.get('label') or '') for w in people)}"
        draft = [self.vboc()] if self.vboc and CALL.search(called) else []
        return {
            "threads": [{k: v for k, v in t.items() if k != "at"} for t in latest],
            "loops": list({l["id"]: l for l in loops}.values())[:5],
            "decisions": list({d["id"]: d for d in decisions}.values())[:3],
            "memories": draft + list(dict.fromkeys(memories))[:3],
            "notes": strip_street_address(" ".join(str(ev.get("description") or "").split()))[:400],
            "where": strip_street_address(str(ev.get("location") or ""), keep_if_empty=False)[:120],
        }

    async def upcoming(self) -> list[dict[str, Any]]:
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return []
        now = self.clock.now()
        try:
            events = await self.google.events(now - timedelta(minutes=10), now + timedelta(minutes=LEAD_MIN))
        except Exception:  # noqa: BLE001
            log.debug("meeting prep: calendar read failed", exc_info=True)
            return []
        out = []
        for ev in events:
            if ev.get("all_day"):
                continue
            start = _parse(ev.get("start"), now.tzinfo)
            if start is None or not (now - timedelta(minutes=10) <= start <= now + timedelta(minutes=LEAD_MIN)):
                continue
            people = self.who(ev)
            if not people:
                continue
            out.append({"id": ev.get("id"), "title": ev.get("title"), "starts": _clock(start),
                        "in_min": max(0, int((start - now).total_seconds() // 60)),
                        "who": [w["label"] for w in people], "prep": self.gather(people, ev)})
        return out
