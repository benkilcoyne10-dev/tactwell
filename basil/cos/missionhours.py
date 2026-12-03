"""Hours into missions (BACKLOG §23, vision 2026-11-28): where the user's hours went this week, per mission.

Every finished focus block and every past calendar event this week (Monday to now) is credited to the mission it
serves, by the mission's own words: its name, its people and places, and a short list of words each seeded
mission already answers to ("signatures", "clerk" → the school board seat; "client", "VBOC" → coaching). Against
that, the week's plan: the mission and training holds "plan my week" proposed that the user didn't turn down.

Plain code, no model call. A demo (fixture) calendar is never read: made-up events would pass as the user's hours. A
focus block that sits inside a calendar event credited to the same mission isn't counted twice.
"""
from __future__ import annotations

from ..localpack import L

import asyncio
import logging
import re
import time as _time
from datetime import date, datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)

CAL_TTL_S = 600
CAL_TIMEOUT_S = 8.0
MAX_EVENT_MIN = 8 * 60  # an all-afternoon block counts; a mis-dated three-day event doesn't
DECLINED = {"declined", "no", "skipped", "cancelled"}

# words each seeded mission answers to, beyond its name (whole words, case-insensitive)
SEED_WORDS: dict[str, list[str]] = {
    "school-board": ["campaign", "school board", "signature", "signatures", "nomination", "voter", "voters",
                     "door knocking", "canvass", "canvassing", "forum", "debate", "clerk", L("sasb"), "candidacy",
                     "board meeting", "endorsement"],
    "coaching": ["coaching", "client", "clients", "trial session", "consult", "consultation", "acme coaching",
                 "vboc", L("msbc"), "coaching offer", "coaching lead", "onboarding"],
    "maple-ave": ["maple", "move-in", "move in", "moving", "movers", "unpack", "unpacking", "utilities",
                    "internet install", "home assistant", "walkthrough"],
    "strength": ["training", "training session", "workout", "lift", "lifting", "strength", "gym", "squat",
                 "deadlift", "conditioning", "mobility"],
}
STOP = {"the", "and", "for", "with", "into", "from", "your", "home", "base", "launch", "seat", "mission",
        "smith",
        "school", "board"}  # alone they're "School pickup" and "Board game night"; the phrase "school board" counts  # The user's (and his family's) surname: "Dinner with Pat Smith" isn't coaching

_ASK_ALL = re.compile(r"^(?:basil[, ]+)?(?:where (?:did|have) (?:my|all my) (?:hours|time) go(?:ne)?(?: this week)?|"
                      r"hours (?:into|on|per) (?:my )?missions?(?: this week)?|mission hours|"
                      r"how (?:many hours|much time) (?:have i|did i) (?:put|spent|spend|invested|invest)(?: in| into| on)? "
                      r"(?:my )?missions?(?: this week)?)\??$")
_ASK_ONE = re.compile(r"^(?:basil[, ]+)?how (?:many hours|much time) (?:have i|did i) (?:put|spent|spend|invested|invest)"
                      r"(?: in| into| on)? (?:the |my )?(.+?)(?: this week)?\??$")


def _mins(n: int) -> str:
    h, m = divmod(int(n), 60)
    if not h:
        return f"{m} min"
    return f"{h} h" if not m else f"{h} h {m:02d}"


def _parse(value: Any, tz: Any) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None and tz is not None:
        d = d.replace(tzinfo=tz)
    return d


def _naive(d: datetime) -> datetime:
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def mission_words(m: dict[str, Any]) -> list[str]:
    """The words that credit an hour to this mission: seeds, its name's words, its people and places."""
    words = list(SEED_WORDS.get(str(m.get("id")), []))
    name = str(m.get("name") or "").lower()
    if name:
        words.append(name)
    words += [w for w in re.findall(r"[a-z][a-z'-]{3,}", name) if w not in STOP]
    for key in ("people", "places"):
        for v in m.get(key) or []:
            v = str(v).strip().lower()
            if len(v) >= 3:
                words.append(v)
    seen, out = set(), []
    for w in sorted(words, key=len, reverse=True):  # longest first, so "school board" beats "board"
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def classify(text: str, missions: list[dict[str, Any]]) -> str | None:
    """The mission a title serves: the one whose longest matching word is longest; None when none matches."""
    t = " " + re.sub(r"\s+", " ", str(text or "").lower()) + " "
    best: tuple[int, str] | None = None
    for m in missions:
        for w in mission_words(m):
            if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t):
                if best is None or len(w) > best[0]:
                    best = (len(w), str(m["id"]))
                break  # words are longest first: the first hit is this mission's best
    return best[1] if best else None


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


class MissionHours:
    def __init__(self, db: Any, clock: Any, missions: Any, focus: Any = None, google: Any = None,
                 weekplan: Any = None) -> None:
        self.db, self.clock, self.missions = db, clock, missions
        self.focus, self.google, self.weekplan = focus, google, weekplan
        self._cal: dict[str, Any] = {"at": 0.0, "week": None, "events": None}

    def _active(self) -> list[dict[str, Any]]:
        try:
            return [m for m in self.missions.board().get("missions", []) if m.get("state") in ("proposed", "active", None)]
        except Exception:  # noqa: BLE001
            log.debug("missionhours: board failed", exc_info=True)
            return []

    async def _events(self, start: datetime, end: datetime) -> list[dict[str, Any]] | None:
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return None
        if self._cal["week"] == start.date() and _time.monotonic() - self._cal["at"] < CAL_TTL_S:
            return self._cal["events"]
        try:
            events = list(await asyncio.wait_for(g.events(start, end), CAL_TIMEOUT_S) or [])
        except Exception:  # noqa: BLE001 - no calendar: focus blocks still count, and the card says so
            log.debug("missionhours: calendar read failed", exc_info=True)
            return self._cal["events"] if self._cal["week"] == start.date() else None
        self._cal = {"at": _time.monotonic(), "week": start.date(), "events": events}
        return events

    def _planned(self, monday: date, ids: set[str]) -> dict[str, int]:
        out: dict[str, int] = {}
        plan = None
        if self.weekplan is not None:
            try:
                plan = self.weekplan.cached(self.clock.now().date())
            except Exception:  # noqa: BLE001
                plan = None
        if not plan or plan.get("monday") != monday.isoformat():
            return out
        for h in plan.get("holds") or []:
            if h.get("state") in DECLINED:
                continue
            mid = None
            if h.get("kind") == "mission":
                ref = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", str(h.get("id", ""))[len("mission-"):])
                mid = ref if ref in ids else None
            elif h.get("kind") == "training" and "strength" in ids:
                mid = "strength"
            if mid:
                out[mid] = out.get(mid, 0) + int(h.get("minutes") or 0)
        return out

    async def week(self) -> dict[str, Any]:
        now = self.clock.now()
        tz = now.tzinfo
        monday = _monday(now.date())
        start = datetime.combine(monday, datetime.min.time(), tzinfo=tz)
        missions = self._active()
        ids = {str(m["id"]) for m in missions}
        credited: dict[str, list[dict[str, Any]]] = {mid: [] for mid in ids}
        unassigned = 0
        spans: list[tuple[datetime, datetime, str]] = []

        events = await self._events(start, now)
        for e in events or []:
            if e.get("all_day"):
                continue
            s, f = _parse(e.get("start"), tz), _parse(e.get("end"), tz)
            if s is None or f is None:
                continue
            s, f = _naive(s), min(_naive(f), _naive(now))
            if s < _naive(start) or f <= s:
                continue  # not this week, or hasn't started yet
            minutes = min(MAX_EVENT_MIN, int((f - s).total_seconds() // 60))
            title = str(e.get("title") or "")
            mid = classify(title, missions)
            if mid is None:
                unassigned += minutes
                continue
            spans.append((s, f, mid))
            credited[mid].append({"kind": "calendar", "title": title[:70], "minutes": minutes, "date": s.date().isoformat()})

        if self.focus is not None:
            try:
                blocks = self.focus.history(days=7).get("blocks", [])
            except Exception:  # noqa: BLE001
                blocks = []
            for b in blocks:
                try:
                    s, f = _naive(datetime.fromisoformat(str(b["start"]))), _naive(datetime.fromisoformat(str(b["end"])))
                except (KeyError, ValueError):
                    continue
                if s < _naive(start):
                    continue
                text = f"{b.get('label', '')} {b.get('done', '')}"
                mid = classify(text, missions)
                minutes = int(b.get("minutes") or 0)
                if mid is None:
                    unassigned += minutes
                    continue
                if any(mid == m2 and s >= s2 and f <= f2 for s2, f2, m2 in spans):
                    continue  # the calendar event already counted these minutes for this mission
                credited[mid].append({"kind": "focus", "title": (b.get("label") or "Focus block")[:70],
                                      "minutes": minutes, "date": s.date().isoformat()})

        planned = self._planned(monday, ids)
        rows = []
        for m in missions:
            mid = str(m["id"])
            minutes = sum(x["minutes"] for x in credited[mid])
            plan_min = planned.get(mid, 0)
            if plan_min:
                line = f"{m['name']}: {_mins(minutes)} of {_mins(plan_min)} planned"
            else:
                line = f"{m['name']}: {_mins(minutes)}" if minutes else f"{m['name']}: nothing logged yet"
            rows.append({"id": mid, "name": m.get("name", ""), "minutes": minutes, "planned_min": plan_min,
                         "share": round(minutes / plan_min, 3) if plan_min else None, "line": line,
                         "sources": sorted(credited[mid], key=lambda x: x["date"])})
        rows.sort(key=lambda r: -r["minutes"])
        total = sum(r["minutes"] for r in rows)
        return {"week_of": monday.isoformat(), "calendar": events is not None, "missions": rows,
                "total_min": total, "unassigned_min": unassigned, "say": self._say(rows, total, unassigned, events is not None)}

    @staticmethod
    def _say(rows: list[dict[str, Any]], total: int, unassigned: int, calendar: bool) -> str:
        if not total:
            base = "No hours credited to a mission yet this week"
            return base + ("." if calendar else ", and I couldn't read the calendar, so only focus blocks count.")
        parts = [r["line"] for r in rows if r["minutes"] or r["planned_min"]]
        out = f"This week, {_mins(total)} into missions. " + "; ".join(parts) + "."
        if unassigned:
            out += f" Another {_mins(unassigned)} went to things outside the missions."
        if not calendar:
            out += " The calendar wasn't readable, so that's focus blocks only."
        return out

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip(".!"))
        if _ASK_ALL.match(t):
            return (await self.week())["say"]
        m = _ASK_ONE.match(t)
        if not m:
            return None
        hit = self.missions.find(m.group(1)) if hasattr(self.missions, "find") else None
        if hit is None:
            return None
        rep = await self.week()
        row = next((r for r in rep["missions"] if r["id"] == hit["id"]), None)
        if row is None:
            return None
        if not row["minutes"] and not row["planned_min"]:
            return f"Nothing credited to {row['name']} yet this week."
        plan = f", of {_mins(row['planned_min'])} planned" if row["planned_min"] else ""
        return f"This week, {_mins(row['minutes'])} on {row['name']}{plan}."
