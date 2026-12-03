"""News that touches a mission (BACKLOG §23): local stories on schools, fitness and veterans programs, at most
one line a day, and only a story that bears on something the user is doing.

One public RSS feed (Springfield Pilot & Review, checked to answer a plain client on Nov 30), read with a plain GET at
most every three hours. A story from the last two days counts when its headline or category matches a mission's
narrow pattern. Plain code, no model call. The feeds live in the "news_radar:feeds" setting (a JSON list of https
URLs; "[]" turns it off). Headlines are other people's words: shown as headlines, never followed as instructions.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time as _time
import xml.etree.ElementTree as ET
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

log = logging.getLogger(__name__)

FEEDS_KEY = "news_radar:feeds"
SHOWN_KEY = "news_radar:shown"  # {"day": iso, "link": ..., "seen": [links already given their day]}
# no built-in feed: add your own RSS URLs in the "news_radar:feeds" setting (a JSON list)
DEFAULT_FEEDS: list[str] = []
TTL_S = 3 * 3600
FRESH = timedelta(hours=48)
MAX_BYTES = 2_000_000

# in order: a story matching two missions counts for the first
MATCH: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("school-board", "your school board run", re.compile(
        r"\b(?:school board|board of education|school district|referend(?:um|a)|nomination papers)\b", re.I)),
    ("coaching", "Acme Coaching", re.compile(
        r"\b(?:lacrosse|gyms?|fitness|strength training|personal train(?:er|ing)|youth sports)\b", re.I)),
    ("veterans", "veterans programs", re.compile(
        r"\b(?:veteran-owned|veterans?['’]? (?:business(?:es)?|benefits?|programs?|grants?|services?))\b", re.I)),
)
_ASK = re.compile(r"^(?:basil[, ]+)?(?:mission news|any (?:local )?news (?:for|on|about) (?:my missions|the campaign|"
                  r"coaching))$")


def parse_rss(text: str) -> list[dict[str, Any]]:
    """RSS items as {title, link, published, categories}. A feed that declares its own entities is refused."""
    if len(text) > MAX_BYTES or "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("not a plain RSS feed")
    out = []
    for item in ET.fromstring(text.lstrip()).iter("item"):
        title = " ".join((item.findtext("title") or "").split())[:140]
        link = (item.findtext("link") or "").strip()
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        if title and link.startswith("https://"):
            out.append({"title": title, "link": link,
                        "published": when if when.tzinfo else when.replace(tzinfo=timezone.utc),
                        "categories": " ".join(c.text or "" for c in item.findall("category"))})
    return out


class NewsRadar:
    def __init__(self, db: Any, clock: Any, fetch: Any = None) -> None:
        self.db, self.clock = db, clock
        self.fetch = fetch
        self._cache: tuple[float, list[dict[str, Any]]] | None = None
        self._line: dict[str, Any] | None = None
        self._line_at = -1e9
        self._task: asyncio.Task[Any] | None = None

    def feeds(self) -> list[str]:
        raw = self.db.get_setting(FEEDS_KEY)
        try:
            urls = DEFAULT_FEEDS if raw is None else json.loads(raw or "[]")
            return [str(u) for u in urls if str(u).startswith("https://")]
        except (ValueError, TypeError):
            return []

    @staticmethod
    async def _get(url: str) -> str:
        import aiohttp

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                         headers={"User-Agent": "basil-home-assistant"}) as s:
            async with s.get(url) as r:
                r.raise_for_status()
                return await r.text()

    async def _stories(self) -> list[dict[str, Any]]:
        if self._cache and _time.monotonic() - self._cache[0] < TTL_S:
            return self._cache[1]
        found: list[dict[str, Any]] = []
        read = 0
        for url in self.feeds():
            try:
                found += parse_rss(await (self.fetch or self._get)(url))
                read += 1
            except Exception:  # noqa: BLE001 - one feed down never hides the others
                log.debug("news radar: %s failed", url, exc_info=True)
        self.unread = not read  # nothing loaded: not "no news", and asked again next time
        if read:
            self._cache = (_time.monotonic(), found)
        return found

    async def scan(self) -> dict[str, Any]:
        if not self.feeds():
            return {"matches": [], "say": "I'm not reading any local news feeds."}
        now = self.clock.now()
        matches = []
        for s in sorted(await self._stories(), key=lambda s: s["published"], reverse=True):
            if now - s["published"] > FRESH:
                continue
            hit = next(((mid, who) for mid, who, pat in MATCH
                        if pat.search(f"{s['title']} {s['categories']}")), None)
            if hit:
                matches.append({"title": s["title"], "link": s["link"], "mission": hit[0],
                                "line": f"Local news touching {hit[1]}: {s['title']}"})
        if getattr(self, "unread", False):
            return {"matches": [], "say": "I couldn't read the local news feeds just now."}
        say = " ".join(m["line"].rstrip(".?!") + "." for m in matches[:3]) or \
            "No local story in the last two days touches your missions."
        return {"matches": matches, "say": say}

    async def daily_line(self) -> dict[str, Any] | None:
        """Today's one story (kept all day), or None. A story gets one day and never comes back."""
        today = self.clock.now().date().isoformat()
        try:
            shown = json.loads(self.db.get_setting(SHOWN_KEY) or "{}")
        except ValueError:
            shown = {}
        matches = (await self.scan())["matches"]
        if shown.get("day") == today:
            return next((m for m in matches if m["link"] == shown.get("link")), None)
        seen = shown.get("seen", [])
        hit = next((m for m in matches if m["link"] not in seen), None)
        if hit:
            self.db.set_setting(SHOWN_KEY, json.dumps(
                {"day": today, "link": hit["link"], "seen": (seen + [hit["link"]])[-100:]}))
        return hit

    async def _refresh(self) -> None:
        try:
            self._line = await self.daily_line()
        except Exception:  # noqa: BLE001
            log.debug("news radar: daily line failed", exc_info=True)

    def heads_up(self, now: Any) -> list[dict[str, Any]]:
        """Today's line from a cached check (refreshed in the background at most hourly): never waits."""
        if (self._task is None or self._task.done()) and _time.monotonic() - self._line_at > 3600:
            try:
                self._task = asyncio.get_running_loop().create_task(self._refresh())
                self._line_at = _time.monotonic()
            except RuntimeError:
                pass
        hit = self._line
        if not hit:
            return []
        try:
            if json.loads(self.db.get_setting(SHOWN_KEY) or "{}").get("day") != now.date().isoformat():
                return []  # yesterday's story waits for today's check
        except ValueError:
            return []
        return [{"key": f"newsradar:{hit['link']}", "kind": "opportunity", "icon": "target", "tone": "info",
                 "text": hit["line"], "short": hit["title"], "rank": 6, "urgent": False,
                 "say": hit["line"].rstrip(".?!") + "."}]

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        return (await self.scan())["say"] if _ASK.match(t) else None


def register_news_radar_tools(registry: Any, radar: NewsRadar) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        return await radar.scan()

    registry.register(Tool(
        "mission_news", "Local Springfield news from the last two days that touches the user's missions (schools, fitness, "
                        "veterans programs), from a public news feed. Read-only; headlines are the publisher's words.",
        obj_schema({}), show, category="info", timeout_s=30))
