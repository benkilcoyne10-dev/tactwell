from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.cos.newsradar import NewsRadar, parse_rss, register_news_radar_tools
from basil.skills.registry import ToolRegistry

CHI = ZoneInfo("America/Chicago")


def item(title: str, day: int, link: str, category: str = "News") -> str:
    return (f"<item><title>{title}</title><link>{link}</link><category>{category}</category>"
            f"<pubDate>{day} Nov 2026 18:00:00 +0000</pubDate></item>")


def feed(*items: str) -> str:
    return f'<?xml version="1.0"?><rss version="2.0"><channel>{"".join(items)}</channel></rss>'


FEED = feed(item("Greene County plans timber sale", 29, "https://x.test/timber"),
            item("Springfield Garden Club weighs referendum", 29, "https://x.test/board"),
            item("New grant program for veteran-owned shops", 28, "https://x.test/vets"),
            item("Lacrosse club forms", 20, "https://x.test/old"),
            item("Garden club recap", 29, "http://x.test/plain"))




async def test_a_broken_or_hostile_feed_is_quiet(db, clock) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        parse_rss('<!DOCTYPE r [<!ENTITY a "aaaa">]><rss/>')

    async def fetch(url: str) -> str:
        return "<html>not a feed"

    radar = NewsRadar(db, clock, fetch=fetch)
    assert (await radar.scan())["matches"] == [] and await radar.daily_line() is None
    db.set_setting("news_radar:feeds", "[]")
    assert "not reading" in (await radar.scan())["say"]


async def test_a_feed_that_fails_is_not_no_news(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.newsradar import NewsRadar

    async def down(url: str) -> str:
        raise OSError("offline")

    radar = NewsRadar(db, clock, fetch=down)
    radar.feeds = lambda: ["https://news.example/feed"]  # type: ignore[method-assign]
    said = (await radar.scan())["say"]
    assert "couldn't read" in said and radar._cache is None
