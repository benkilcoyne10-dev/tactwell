"""Coaching job radar: one weekly search, only listings the search returned, told once."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from basil.brain.taint import UNTRUSTED_TOOLS
from basil.cos.jobradar import JobRadar, listings, register_jobradar_tools
from basil.skills.registry import ToolRegistry

CHI = ZoneInfo("America/Chicago")
REAL = {"title": "Part-time strength coach", "employer": "Springfield Gymco", "url": "https://example.org/jobs/1/"}
MADE_UP = {"title": "Head coach", "employer": "Nobody", "url": "https://example.org/jobs/999"}


def reply(items: list[dict[str, str]]) -> dict[str, object]:
    return {"content": [
        {"type": "web_search_tool_result", "content": [{"type": "web_search_result", "url": "https://example.org/jobs/1"}]},
        {"type": "text", "text": "Here: " + json.dumps(items)}], "usage": {"input_tokens": 1}}


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 30, 10, 0, tzinfo=CHI)

    def now(self) -> datetime:
        return self.t


class Db:
    def __init__(self) -> None:
        self.d: dict[str, str] = {}

    def get_setting(self, key: str, default: str = "") -> str:
        return self.d.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self.d[key] = value


def radar(out: object, said: list[str], calls: list[dict[str, object]]) -> JobRadar:
    async def create(**kw: object) -> object:
        calls.append(kw)
        if isinstance(out, Exception):
            raise out
        return out

    async def notify(text: str) -> None:
        said.append(text)

    brain = SimpleNamespace(available=True, settings=SimpleNamespace(web_search=True), over_budget=lambda: False,
                            ledger=SimpleNamespace(record=lambda *a: 0.02),
                            client=SimpleNamespace(messages=SimpleNamespace(create=create)))
    return JobRadar(Db(), Clock(), brain, notify=notify)


def test_a_link_the_search_never_returned_is_dropped() -> None:
    assert [i["title"] for i in listings(reply([REAL, MADE_UP])["content"])] == ["Part-time strength coach"]


async def test_one_search_a_week_and_a_listing_is_told_once() -> None:
    said: list[str] = []
    calls: list[dict[str, object]] = []
    r = radar(reply([REAL]), said, calls)
    assert "hasn't run" in str(r.answer("any new coaching jobs?"))
    await r.check()
    await r.check()  # same week
    assert len(calls) == 1 and calls[0]["tools"][0]["max_uses"] == 1  # type: ignore[index]
    assert len(said) == 1 and "Springfield Gymco" in said[0]
    assert r.heads_up()[0]["url"] == REAL["url"] and r.status()["cost_a_month"] == 0.09
    r.clock.t += timedelta(days=7)
    await r.check()  # the same listing next week: searched, not told again
    assert len(calls) == 2 and len(said) == 1
    assert str(r.answer("any new coaching jobs?")).startswith("Nothing new this week")
    assert r.answer("add a task about coaching") is None


async def test_a_failed_search_waits_a_week_and_night_never_searches() -> None:
    calls: list[dict[str, object]] = []
    r = radar(RuntimeError("boom"), [], calls)
    r.clock.t = r.clock.t.replace(hour=2)
    await r.check()
    assert not calls
    r.clock.t = r.clock.t.replace(hour=10)
    await r.check()
    await r.check()
    assert len(calls) == 1 and "didn't go through" in str(r.answer("job radar"))


def test_the_tool_is_untrusted_reading() -> None:
    registry = ToolRegistry()
    register_jobradar_tools(registry, radar(reply([]), [], []))
    assert registry.get("job_radar") is not None and "job_radar" in UNTRUSTED_TOOLS
