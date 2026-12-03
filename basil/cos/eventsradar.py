"""Local events radar (BACKLOG §23): local events where coaching clients or voters gather, matched to a
mission, at most one line a week.

Public iCal feeds (a city or chamber calendar's ".ics" export) and RunSignup's public race search are read
with a plain GET, at most every six hours. Each upcoming event in the next three weeks is matched to the mission it serves by what it is: races, gym
and fitness events go to coaching; the chamber, forums, school and veteran events go to the campaign (where
voters gather). The heads-up carries one line, the best match, once a week, and only for an event the user doesn't
already have on his calendar: something he can't easily see himself.

Plain code, no model call. The feeds live in the "events_radar:feeds" setting (a JSON list of https URLs; "[]" turns
the radar off, and Basil says so plainly). Unset, Basil reads DEFAULT_FEEDS: the public sources checked to answer
a plain client (Nov 29 and 30). A "{month}" in a URL reads this month and next (YYYY-MM), for calendars whose feed
is one month at a time. The City of Springfield's, the library's and the Springfield chamber's calendars answer automated
clients with 403, and no school-district iCal feed was found, so they aren't read.
"""
from __future__ import annotations

from ..localpack import L

import json
import logging
import re
import time as _time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger(__name__)

FEEDS_KEY = "events_radar:feeds"
SHOWN_KEY = "events_radar:shown"  # {"week": monday iso, "uid": ...}
TTL_S = 6 * 3600
AHEAD_DAYS = 21
FETCH_TIMEOUT_S = 10
# no built-in feeds: add your own iCal / race-listing URLs in the "events_radar:feeds" setting (a JSON list)
DEFAULT_FEEDS: list[str] = []
# race-site listings that aren't a day people gather
_NOT_A_RACE = re.compile(r"\b(?:registration|membership|virtual|donations?|gift cards?|volunteer sign[- ]?ups?)\b", re.I)

MATCH: dict[str, tuple[str, re.Pattern[str]]] = {
    "coaching": ("coaching clients", re.compile(
        r"\b(?:5k|10k|half marathon|marathon|fun run|race|triathlon|gym|crossfit|fitness|bootcamp|wellness|"
        r"health fair|powerlifting|strongman|yoga)\b", re.I)),
    "school-board": ("voters", re.compile(
        r"\b(?:chamber|forum|town hall|school|pta|pto|veterans?|vfw|american legion|candidate|community meeting|"
        r"library|parade|festival|business expo|rotary|kiwanis|lions club|public hearing|listening session|"
        r"village board|city council|county board)\b", re.I)),
}
_ASK = re.compile(r"^(?:basil[, ]+)?(?:local events|events radar|what's happening (?:around|in) (?:town|springfield)|"
                  r"any (?:local )?events (?:worth going to|for the campaign|for coaching))\??$")


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _ics_time(value: str) -> datetime | date | None:
    v = value.strip()
    try:
        if len(v) == 8:
            return datetime.strptime(v, "%Y%m%d").date()
        if v.endswith("Z"):
            return datetime.strptime(v, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
    except ValueError:
        return None


def parse_ics(text: str) -> list[dict[str, Any]]:
    """VEVENTs as {uid, title, start, location}: only what the radar needs, unescaped."""
    out, cur = [], None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur and cur.get("title") and cur.get("start") is not None:
                out.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name = head.split(";", 1)[0].upper()
            value = value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
            if name == "SUMMARY":
                cur["title"] = value[:120]
            elif name == "DTSTART":
                cur["start"] = _ics_time(value)
            elif name == "LOCATION":
                cur["location"] = value[:120]
            elif name == "UID":
                cur["uid"] = value[:200]
    for e in out:
        e.setdefault("uid", f"{e['title']}|{e['start']}")
        e.setdefault("location", "")
    return out


def parse_runsignup(text: str) -> list[dict[str, Any]]:
    """RunSignup's race search as events. A race is where coaching clients are, whatever it's called."""
    out = []
    for row in json.loads(text).get("races") or []:
        r = row.get("race") or {}
        name = " ".join(str(r.get("name") or "").split())[:120]
        if not name or _NOT_A_RACE.search(name) or "T" in (r.get("is_draft_race"), r.get("is_private_race")):
            continue
        try:
            day = datetime.strptime(str(r.get("next_date")), "%m/%d/%Y").date()
        except ValueError:
            continue
        a = r.get("address") or {}
        out.append({"uid": f"runsignup:{r.get('race_id')}:{day}", "title": name, "start": day,
                    "location": ", ".join(str(a[k]) for k in ("city", "state") if a.get(k))[:120],
                    "mission": ("coaching", MATCH["coaching"][0]), "at": "in"})  # a town, not a venue
    return out


# a local town, county or park can share its name with a kind of race: those aren't races
_PLACE = re.compile(L(r"\bmarathon(?= city| county| park|,? fr\b)"), re.I)


def match(event: dict[str, Any]) -> tuple[str, str] | None:
    """(mission id, who gathers there) for an event, or None."""
    text = _PLACE.sub("place", f"{event.get('title', '')} {event.get('location', '')}")
    for mid, (who, pat) in MATCH.items():
        if pat.search(text):
            return mid, who
    return None


def _day(d: datetime | date) -> date:
    return d.date() if isinstance(d, datetime) else d


class EventsRadar:
    def __init__(self, db: Any, clock: Any, fetch: Any = None, google: Any = None) -> None:
        self.db, self.clock, self.google = db, clock, google
        self.fetch = fetch or self._get
        self._cache: dict[str, Any] = {"at": 0.0, "events": None}

    def feeds(self) -> list[str]:
        raw = self.db.get_setting(FEEDS_KEY)
        try:
            urls = DEFAULT_FEEDS if raw is None else json.loads(raw or "[]")
            return [str(u) for u in urls if str(u).startswith("https://")]
        except (ValueError, TypeError):
            return []

    def urls(self) -> list[str]:
        """The feeds to fetch now: a "{month}" feed becomes this month's and next month's."""
        today = self.clock.now().date()
        nxt = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
        out: list[str] = []
        for u in self.feeds():
            for x in ([u.replace("{month}", d.strftime("%Y-%m")) for d in (today, nxt)] if "{month}" in u else [u]):
                if x not in out:
                    out.append(x)
        return out

    @staticmethod
    async def _get(url: str) -> str:
        import aiohttp

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=FETCH_TIMEOUT_S),
                                         headers={"User-Agent": "basil-home-assistant"}) as s:
            async with s.get(url) as r:
                r.raise_for_status()
                return await r.text()

    async def _events(self) -> list[dict[str, Any]]:
        if self._cache["events"] is not None and _time.monotonic() - self._cache["at"] < TTL_S:
            return self._cache["events"]
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        failed: list[str] = []
        urls = list(self.urls())
        for url in urls:
            try:
                text = await self.fetch(url)
                parse = parse_runsignup if text.lstrip().startswith("{") else parse_ics
                for e in parse(text):
                    if e["uid"] not in seen:  # one event in two months' feeds counts once
                        seen.add(e["uid"])
                        found.append(e)
            except Exception:  # noqa: BLE001 - one feed down never hides the others
                log.debug("events radar: %s failed", url, exc_info=True)
                failed.append(urlparse(url).netloc or url)
        self._failed = list(dict.fromkeys(failed))
        self._blind = bool(urls) and len(failed) == len(urls)
        if self._blind:
            return found  # nothing was read (offline): not cached, so the next ask tries again
        self._cache = {"at": _time.monotonic(), "events": found}
        return found

    async def _mine(self, start: datetime, end: datetime) -> set[str]:
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return set()
        try:
            return {str(e.get("title") or "").strip().lower() for e in await g.events(start, end) or []}
        except Exception:  # noqa: BLE001
            return set()

    async def scan(self) -> dict[str, Any]:
        now = self.clock.now()
        today = now.date()
        feeds = self.feeds()
        if not feeds:
            return {"feeds": 0, "matches": [], "say": "I'm not reading any local event calendars yet."}
        mine = await self._mine(now, now + timedelta(days=AHEAD_DAYS))
        matches = []
        for e in await self._events():
            at = e["start"]
            if isinstance(at, datetime) and at.tzinfo:  # a UTC evening is still that evening here
                at = at.astimezone(now.tzinfo)
            d = _day(at)
            if not (today <= d <= today + timedelta(days=AHEAD_DAYS)) or e["title"].strip().lower() in mine:
                continue
            hit = e.get("mission") or match(e)
            if hit is None:
                continue
            venue = e["location"].split(",", 1)[0].strip()  # the venue's name, not its street address
            matches.append({"uid": e["uid"], "title": e["title"], "date": d.isoformat(), "location": e["location"],
                            "mission": hit[0], "who": hit[1],
                            "line": f"{e['title']} on {d.strftime('%a %b')} {d.day}"
                                    + (f" {e.get('at', 'at')} {venue}" if venue else "") + f": {hit[1]} will be there"})
        matches.sort(key=lambda m: m["date"])
        one = len(matches) == 1
        say = (f"{len(matches)} local event{'' if one else 's'} in the next three weeks match{'es' if one else ''} your missions. "
               + " ".join(m["line"] + "." for m in matches[:3])) if matches else \
            "Nothing on the local calendars in the next three weeks matches your missions."
        failed = getattr(self, "_failed", [])
        if failed:
            missed = f"I couldn't read {', '.join(failed)} just now."
            say = missed if getattr(self, "_blind", False) else f"{say} {missed}"
        return {"feeds": len(feeds), "matches": matches, "failed": failed, "say": say}

    async def weekly_line(self) -> dict[str, Any] | None:
        """The one heads-up line this week (the soonest match not yet shown), or None."""
        now = self.clock.now()
        week = (now.date() - timedelta(days=now.weekday())).isoformat()
        try:
            shown = json.loads(self.db.get_setting(SHOWN_KEY) or "{}")
        except ValueError:
            shown = {}
        rep = await self.scan()
        if shown.get("week") == week:
            hit = next((m for m in rep["matches"] if m["uid"] == shown.get("uid")), None)
            return hit  # this week's line stays the same; no second one
        past = [u for u in [*shown.get("past", []), shown.get("uid")] if u]  # an event gets its line once
        hit = next((m for m in rep["matches"] if m["uid"] not in past), None)
        if hit is None:
            return None
        self.db.set_setting(SHOWN_KEY, json.dumps({"week": week, "uid": hit["uid"], "past": past[-50:]}))
        return hit

    async def _refresh_line(self) -> None:
        try:
            self._line = await self.weekly_line()
        except Exception:  # noqa: BLE001
            log.debug("events radar: weekly line failed", exc_info=True)
        self._line_at = _time.monotonic()

    def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        """The week's one line from a cached check (refreshed in the background at most hourly): never waits."""
        import asyncio

        task = getattr(self, "_line_task", None)
        if (task is None or task.done()) and _time.monotonic() - getattr(self, "_line_at", -1e9) > 3600:
            try:
                self._line_task = asyncio.get_running_loop().create_task(self._refresh_line())
            except RuntimeError:
                pass
        hit = getattr(self, "_line", None)
        if not hit or hit["date"] < now.date().isoformat():
            return []
        return [{"key": f"eventsradar:{hit['uid']}", "kind": "opportunity", "icon": "calendar", "tone": "info",
                 "text": hit["line"], "short": hit["title"], "rank": 6, "urgent": False, "say": hit["line"] + "."}]

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        return (await self.scan())["say"] if _ASK.match(t) else None


def register_events_radar_tools(registry: Any, radar: EventsRadar) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        return await radar.scan()

    registry.register(Tool(
        "local_events_radar", "local events in the next 3 weeks from public calendars and race listings, matched "
                              "to the user's missions (where coaching clients or voters gather). Read-only.",
        obj_schema({}), show, category="info", timeout_s=30))


async def test_next_week_shows_a_different_event() -> None:
    class Later(Clock):
        t = NOW

        def now(self) -> datetime:
            return self.t

    clock = Later()
    r = EventsRadar(DB(["https://example.org/events.ics"]), clock, fetch)
    assert (await r.weekly_line())["uid"] == "expo-1"
    clock.t = datetime(2026, 12, 7, 9, 0, tzinfo=TZ)  # the next Monday, the event still ahead
    assert (await r.weekly_line())["uid"] == "race-1"
    clock.t = datetime(2026, 12, 9, 9, 0, tzinfo=TZ)
    assert (await r.weekly_line())["uid"] == "race-1"
