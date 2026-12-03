"""Course calendar feed: The user's Brightspace (D2L) calendar subscription, so your college due dates flow
into heads-up and Basil's answers ("ENGL 1711: Essay 2 due tomorrow 11:59 PM").

Brightspace gives each student a private iCal link (Calendar → Subscribe). That link carries the user's token, so it
lives only in .env as ``BASIL_COURSE_ICS_URL``, set by the user; Basil never writes it anywhere. Blank turns this off.

The iCal parser here is native and small (no dependency): line unfolding, DTSTART/DTEND with UTC "Z", TZID or
all-day VALUE=DATE, text unescaping. Brightspace titles look like "Essay 2 - Due" with the course in LOCATION
or CATEGORIES; both are cleaned up. The feed is fetched at most every 3 hours and the last good copy is kept,
so a flaky connection never empties the list.

Each event's own page is kept too (``link``): the feed's URL line, or the "View event" address Brightspace puts
in the description. Only an https address on the feed's own host under /d2l/ is kept, and never one that carries a
token, so "pull up my coursework" (cos/coursework.py) can open every page and nothing else.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)
TTL_S = 3 * 3600
DUE_SUFFIX = re.compile(r"\s*[-–:]\s*(due|availability ends|ends|end date)\s*$", re.I)
LINK = re.compile(r"https://[^\s<>\"'\\]+", re.I)
NOT_CONNECTED = ("The Brightspace calendar isn't connected, so there are no due dates or page links yet. Only the user can "
                 "connect it: in Brightspace, Calendar → Subscribe, copy the link, and put it in Basil's .env file as "
                 "BASIL_COURSE_ICS_URL=<link>, then restart Basil. Pasting it in chat does NOT connect it (you can't "
                 "write .env), so never ask him to paste it here. Say so briefly.")


def feed_host(url: str) -> str:
    """The feed's host (never the rest of the URL: its query carries the user's token)."""
    url = (url or "").strip()
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def safe_link(candidate: str, host: str) -> str:
    """An event page Basil may open: https, on the feed's own host, under /d2l/, and not the feed or a token."""
    link = (candidate or "").strip().rstrip(".,;)>]")
    if not host or not link or len(link) > 400:
        return ""
    try:
        parts = urlsplit(link)
    except ValueError:
        return ""
    if parts.scheme.lower() != "https" or (parts.hostname or "").lower() != host or parts.username or parts.port:
        return ""
    if not parts.path.lower().startswith("/d2l/") or "/feed" in parts.path.lower():
        return ""
    if re.search(r"token|key=|password|secret", parts.query, re.I):
        return ""
    return link


def _links(text: str) -> list[str]:
    return LINK.findall(text or "")


def _unfold(text: str) -> list[str]:
    out: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        elif line:
            out.append(line)
    return out


def _unescape(v: str) -> str:
    return v.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip()


def _when(value: str, params: dict[str, str], tz: Any) -> tuple[datetime | None, bool]:
    value = value.strip()
    try:
        if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
            d = datetime.strptime(value[:8], "%Y%m%d")
            return d.replace(tzinfo=tz), True
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(tz), False
        local = tz
        if params.get("TZID"):
            try:
                local = ZoneInfo(params["TZID"])
            except Exception:  # noqa: BLE001
                local = tz
        fmt = "%Y%m%dT%H%M%S" if len(value) >= 15 else "%Y%m%dT%H%M"
        return datetime.strptime(value, fmt).replace(tzinfo=local).astimezone(tz), False
    except ValueError:
        return None, False


def course_code(text: str) -> str:
    """'ENGL 1711-02 Composition I (Fall 2026)' -> 'ENGL 1711'."""
    m = re.search(r"\b([A-Z]{2,5})\s?-?(\d{3,4})\b", text or "")
    return f"{m.group(1)} {m.group(2)}" if m else " ".join(str(text or "").split())[:40]


def parse_ics(text: str, tz: Any, host: str = "") -> list[dict[str, Any]]:
    """``host`` is the feed's own host: event links are kept only when they point there (see ``safe_link``)."""
    events: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in _unfold(text or ""):
        if line == "BEGIN:VEVENT":
            cur = {}
            continue
        if line == "END:VEVENT":
            if cur is not None and cur.get("title") and cur.get("due") is not None:
                events.append(cur)
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name, *rest = head.split(";")
        params = dict(p.split("=", 1) for p in rest if "=" in p)
        name = name.upper()
        if name == "SUMMARY":
            raw = _unescape(value)
            cur["_opens"] = bool(re.search(r"[-–:]\s*available\s*$", raw, re.I))
            cur["_closes"] = bool(re.search(r"[-–:]\s*availability ends\s*$", raw, re.I))
            cur["title"] = DUE_SUFFIX.sub("", raw)[:160]
        elif name == "UID":
            cur["uid"] = value.strip()
        elif name == "URL":
            cur.setdefault("_links", []).insert(0, value.strip())  # the event's own URL wins over the description's
        elif name == "DESCRIPTION":
            cur.setdefault("_links", []).extend(_links(_unescape(value)))
        elif name in ("LOCATION", "CATEGORIES") and not cur.get("course_raw"):
            cur["course_raw"] = _unescape(value)
        elif name == "DTEND":
            end, all_day = _when(value, params, tz)
            cur["_end"] = end
            cur.setdefault("_all_day", all_day)
        elif name == "DTSTART":
            start, all_day = _when(value, params, tz)
            cur["_start"] = start
            cur["_all_day"] = all_day
        if "_start" in cur or "_end" in cur:
            # an assignment's due moment is its end (Brightspace due items are zero-length or end at the due time)
            due = cur.get("_end") or cur.get("_start")
            if cur.get("_all_day") and cur.get("_end") and cur.get("_start") and cur["_end"] > cur["_start"]:
                due = cur["_start"]
            cur["due"] = due
    # "- Available" is the opening, not a due date; "- Availability Ends" only counts when nothing else dates the work
    dated = {(e["title"], e.get("course_raw")) for e in events if not (e.get("_opens") or e.get("_closes"))}
    events = [e for e in events if not e.get("_opens")
              and not (e.get("_closes") and (e["title"], e.get("course_raw")) in dated)]
    out = []
    for e in events:
        course = course_code(e.get("course_raw", ""))
        link = next((ok for ok in (safe_link(c, host) for c in e.get("_links", [])) if ok), "")
        out.append({"uid": e.get("uid") or f"{e['title']}@{e['due'].isoformat()}", "title": e["title"],
                    "course": course, "due": e["due"].isoformat(timespec="minutes"), "all_day": bool(e.get("_all_day")),
                    "link": link})
    return sorted(out, key=lambda e: e["due"])


def due_text(item: dict[str, Any], now: datetime) -> str:
    due = datetime.fromisoformat(item["due"])
    days = (due.date() - now.date()).days
    day = "today" if days == 0 else "tomorrow" if days == 1 else due.strftime("%a %b ") + str(due.day)
    at = "" if item.get("all_day") else " " + due.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    lead = f"{item['course']}: " if item.get("course") else ""
    return f"{lead}{item['title']} due {day}{at}"


class CourseCalendar:
    def __init__(self, url: str, db: Any, clock: Any, session_factory: Any = None) -> None:
        self.url = (url or "").strip()
        self.db = db
        self.clock = clock
        self._session_factory = session_factory
        self._lock = asyncio.Lock()
        self._fetched = 0.0
        self.error = ""

    @property
    def enabled(self) -> bool:
        return self.url.startswith(("https://", "webcal://"))

    @property
    def host(self) -> str:
        return feed_host(self.url) if self.enabled else ""

    @property
    def home(self) -> str:
        """Brightspace's home page, for items the feed gave no page of their own."""
        return f"https://{self.host}/d2l/home" if self.host else ""

    def cached(self) -> list[dict[str, Any]]:
        import json

        try:
            return json.loads(self.db.get_setting("coursecal.items", "[]") or "[]")
        except json.JSONDecodeError:
            return []

    async def refresh(self, force: bool = False) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        async with self._lock:
            if not force and time.time() - self._fetched < TTL_S:
                return self.cached()
            import json

            url = "https://" + self.url[len("webcal://"):] if self.url.startswith("webcal://") else self.url
            try:
                import aiohttp

                factory = self._session_factory or (lambda: aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=15), headers={"User-Agent": "basil-home-assistant"}))
                async with factory() as session:
                    async with session.get(url) as resp:
                        resp.raise_for_status()
                        text = await resp.text()
                if "BEGIN:VCALENDAR" not in text:
                    raise ValueError("not an iCal feed")
                items = parse_ics(text, self.clock.now().tzinfo, self.host)
                self.db.set_setting("coursecal.items", json.dumps(items))
                self.error = ""
            except Exception as exc:  # noqa: BLE001
                # never log the URL: it carries the user's token
                log.warning("course calendar unavailable: %s", type(exc).__name__)
                self.error = type(exc).__name__
            self._fetched = time.time()
            return self.cached()

    async def upcoming(self, days: int = 14) -> list[dict[str, Any]]:
        now = self.clock.now()
        items = await self.refresh()
        out = []
        for i in items:
            due = datetime.fromisoformat(i["due"])
            if (due >= now or (i.get("all_day") and due.date() == now.date())) and due - now <= timedelta(days=days):
                out.append({**i, "days_left": (due.date() - now.date()).days, "text": due_text(i, now)})
        return out


def heads_up_items(upcoming: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Coursework due within two days, one line each (at most three)."""
    out = []
    for i in upcoming:
        if i["days_left"] > 2:
            continue
        due = datetime.fromisoformat(i["due"])
        soon = not i.get("all_day") and due - now <= timedelta(hours=6)
        out.append({"key": f"course:{i['uid']}:{due:%Y-%m-%d}", "kind": "course", "icon": "tasks",
                    "tone": "warn" if i["days_left"] == 0 else "", "text": i["text"], "rank": 2 if i["days_left"] == 0 else 4,
                    "urgent": bool(soon), "say": f"Heads up: {i['text']}."})
    return out[:3]


def register_course_tools(registry: Any, cal: CourseCalendar) -> None:
    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        if not cal.enabled:
            return {"available": False, "note": NOT_CONNECTED}
        items = await cal.upcoming(int(a.get("days") or 14))
        return {"due": [{"course": i["course"], "title": i["title"], "due": i["due"], "text": i["text"]} for i in items],
                "stale": bool(cal.error), "note": "From the user's Brightspace calendar. Answer briefly, soonest first."}

    registry.register(Tool(
        "coursework_due",
        "What's due for the user's your college courses, from his Brightspace calendar: assignments, quizzes, "
        "discussions with their due times. Use for 'what's due this week?', 'when is the ENGL essay due?'.",
        obj_schema({"days": {"type": "integer", "minimum": 1, "maximum": 60}}, []), run, category="info", timeout_s=30))
