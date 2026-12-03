"""Client session prep: thirty minutes before a session with a coaching client, Today shows who it is and what
to pick up: their goal and weeks in, the last session (when, how long, its notes), the sets the user logged during it,
the latest CRM notes and what was planned next.

The session is a real calendar event whose title names a trial or paying client from the CRM (the full name, or
a first name only one client has). Nothing shows until real clients exist, and the demo calendar never counts.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from .lifts import set_text, top_set

log = logging.getLogger(__name__)
LEAD_MIN = 30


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


def match_client(title: str, clients: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The client an event title names: a full name first, else a first name only one client has."""
    low = f" {re.sub(r'[^a-z0-9 ]+', ' ', title.lower())} "
    full = [c for c in clients if f" {re.sub(r'[^a-z0-9 ]+', ' ', c['name'].lower()).strip()} " in low]
    if full:
        return max(full, key=lambda c: len(c["name"]))
    firsts: dict[str, list[dict[str, Any]]] = {}
    for c in clients:
        first = re.sub(r"[^a-z0-9]+", "", c["name"].lower().split()[0]) if c["name"].split() else ""
        if len(first) >= 2:
            firsts.setdefault(first, []).append(c)
    for first, group in firsts.items():
        if len(group) == 1 and f" {first} " in low:
            return group[0]
    return None


class SessionPrep:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google

    def _clients(self) -> list[dict[str, Any]]:
        try:
            return self.db.query("SELECT * FROM clients WHERE stage IN ('trial', 'paying') ORDER BY name")
        except Exception:  # noqa: BLE001 - no CRM table yet: no clients
            return []

    async def now(self) -> dict[str, Any] | None:
        clients = self._clients()
        if not clients or self.google is None or getattr(self.google, "name", "") == "fixture":
            return None
        now = self.clock.now()
        tz = now.tzinfo
        try:
            events = await self.google.events(now - timedelta(hours=3), now + timedelta(minutes=LEAD_MIN + 1))
        except Exception:  # noqa: BLE001
            log.debug("session prep: calendar read failed", exc_info=True)
            return None
        for ev in sorted(events, key=lambda e: str(e.get("start") or "")):
            if ev.get("all_day"):
                continue
            start, end = _parse(ev.get("start"), tz), _parse(ev.get("end"), tz)
            if start is None or end is None or not (start - timedelta(minutes=LEAD_MIN) <= now < end):
                continue
            client = match_client(str(ev.get("title") or ""), clients)
            if client is not None:
                return self.card(client, start, end, now)
        return None

    def card(self, client: dict[str, Any], start: datetime, end: datetime, now: datetime) -> dict[str, Any]:
        notes = json.loads(client.get("notes") or "[]") if isinstance(client.get("notes"), str) else client.get("notes") or []
        weeks = None
        if client.get("stage") == "paying" and client.get("start_date"):
            try:
                weeks = (now.date() - datetime.fromisoformat(client["start_date"]).date()).days // 7
            except ValueError:
                weeks = None
        last = self._last_session(client["name"], start)
        planned = client.get("next_what") or ""
        if not planned:
            for n in reversed(notes):
                if re.search(r"\bnext\b", str(n.get("text") or ""), re.I):
                    planned = str(n["text"])
                    break
        minutes = int((start - now).total_seconds() // 60)
        return {
            "client": client["name"], "stage": client.get("stage"), "goal": client.get("goal") or "", "weeks_in": weeks,
            "starts": _clock(start), "ends": _clock(end), "in_min": max(0, minutes), "under_way": now >= start,
            "last_session": last, "notes": [{"day": n.get("day"), "text": n.get("text")} for n in notes[-2:]],
            "next": planned,
        }

    def _last_session(self, name: str, before: datetime) -> dict[str, Any] | None:
        try:
            row = self.db.one("SELECT * FROM gym_sessions WHERE lower(client)=lower(?) AND status='completed' "
                              "AND started_at < ? ORDER BY started_at DESC LIMIT 1", (name, before.timestamp()))
        except Exception:  # noqa: BLE001
            return None
        if row is None:
            return None
        began = datetime.fromtimestamp(row["started_at"], tz=before.tzinfo)
        ended = datetime.fromtimestamp(row["ended_at"], tz=before.tzinfo) if row.get("ended_at") else None
        lifts: list[str] = []
        if ended is not None:
            try:
                sets = self.db.query("SELECT * FROM lift_sets WHERE created_at BETWEEN ? AND ? ORDER BY created_at",
                                     (row["started_at"], row["ended_at"]))
            except Exception:  # noqa: BLE001
                sets = []
            by_ex: dict[str, list[dict[str, Any]]] = {}
            for s in sets:
                by_ex.setdefault(s["exercise"], []).append(s)
            for ex, group in by_ex.items():
                best = top_set(group)
                if best is not None:
                    lifts.append(f"{ex.title()} {len(group)} set{'s' if len(group) != 1 else ''}, top {set_text(best)}")
        return {"day": f"{began:%a %b} {began.day}", "minutes": int((ended - began).total_seconds() // 60) if ended else None,
                "notes": str(row.get("notes") or ""), "lifts": lifts}
