"""Calendar defense: protected mission blocks, what landed on them, and the next free slot (mocked calendar)."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.cos.caldefense import CalendarDefense, next_slot, protected_blocks

TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 2, 7, 0, tzinfo=TZ)  # Wednesday 7 AM


def at(day: int, h: int, m: int = 0) -> str:
    return datetime(2026, 12, day, h, m, tzinfo=TZ).isoformat()


class Clock:
    def now(self) -> datetime:
        return NOW


class Google:
    name = "google"

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.ev = events

    async def events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return self.ev


class Plan:
    def __init__(self, holds: list[dict[str, Any]]) -> None:
        self.p = {"holds": holds}

    def cached(self, today: Any = None) -> dict[str, Any]:
        return self.p

    current = cached


HOLD = {"id": "mission-garden-club-2026-12-02", "kind": "mission", "title": "Signature outing",
        "start": at(2, 9), "end": at(2, 11), "state": "accepted"}


def test_protected_blocks_merge_plan_holds_and_hold_events() -> None:
    events = [{"title": "Hold: Signature outing", "start": at(2, 9), "end": at(2, 11)},
              {"title": "Hold: Training session", "start": at(3, 17), "end": at(3, 18)},
              {"title": "Dentist", "start": at(3, 8), "end": at(3, 9)}]
    proposed = dict(HOLD, id="x", start=at(4, 9), end=at(4, 10), state="proposed")
    blocks = protected_blocks({"holds": [HOLD, proposed]}, events, TZ)
    assert [b["title"] for b in blocks] == ["Signature outing", "Training session"]  # one per slot; proposed isn't protected


def test_next_slot_skips_busy_time_and_keeps_the_length() -> None:
    block = {"start": datetime(2026, 12, 2, 9, tzinfo=TZ), "end": datetime(2026, 12, 2, 11, tzinfo=TZ)}
    busy = [{"title": "Shift", "start": at(2, 8), "end": at(2, 20)}]
    s, f = next_slot(block, busy, NOW)
    assert (s.day, s.hour, f.hour) == (3, 8, 10)  # Wednesday is full until 8 PM: Thursday 8 AM


@pytest.mark.asyncio
async def test_an_event_on_a_block_is_flagged_with_the_next_slot() -> None:
    events = [{"title": "Acmeco interview", "start": at(2, 10), "end": at(2, 11, 30)}]
    d = CalendarDefense(Clock(), Google(events), Plan([HOLD]))
    rep = await d.scan()
    assert rep["blocks"] == 1 and len(rep["clashes"]) == 1
    c = rep["clashes"][0]
    assert c["by"] == ["Acmeco interview"] and c["minutes_lost"] == 60
    assert c["offer"]["label"] == "today, 11:30 AM to 1:30 PM"
    assert '"Acmeco interview" landed on your Signature outing block (today 9 AM), taking 1 h' in rep["say"]
    assert "?" not in rep["say"]  # an offer, not a question nothing answers


@pytest.mark.asyncio
async def test_clear_blocks_say_so() -> None:
    d = CalendarDefense(Clock(), Google([{"title": "Lunch", "start": at(2, 12), "end": at(2, 13)}]), Plan([HOLD]))
    rep = await d.scan()
    assert rep["clashes"] == [] and rep["say"] == "Your 1 mission block is clear: nothing has landed on it."


@pytest.mark.asyncio
async def test_a_demo_calendar_is_never_read() -> None:
    g = Google([{"title": "Interview", "start": at(2, 10), "end": at(2, 11)}])
    g.name = "fixture"
    rep = await CalendarDefense(Clock(), g, Plan([HOLD])).scan()
    assert rep["calendar"] is False and rep["clashes"] == []


@pytest.mark.asyncio
async def test_heads_up_reads_the_cached_scan() -> None:
    events = [{"title": "Acmeco interview", "start": at(2, 10), "end": at(2, 11)}]
    d = CalendarDefense(Clock(), Google(events), Plan([HOLD]))
    assert d.heads_up(NOW) == []  # nothing cached yet: the first call only schedules a background scan
    await d.scan()
    items = d.heads_up(NOW)
    assert len(items) == 1 and items[0]["kind"] == "conflict" and items[0]["tone"] == "warn"
    assert items[0]["key"].startswith("caldefense:")
    # the morning card drops the line once the block is over
    assert items[0]["ends"] == d._last["clashes"][0]["end"] and datetime.fromisoformat(items[0]["ends"]).tzinfo
    assert items[0]["short"].startswith("Something landed on your ")
    assert not items[0]["short"].endswith(" block")  # it names the day
    for word in ("stale", "broken", "neglected"):
        assert word not in items[0]["text"].lower()


@pytest.mark.asyncio
async def test_voice_phrases() -> None:
    d = CalendarDefense(Clock(), Google([]), Plan([HOLD]))
    assert await d.answer("Basil, calendar defense") == "Your 1 mission block is clear: nothing has landed on it."
    assert await d.answer("are my mission blocks safe?")
    assert await d.answer("what's on my calendar") is None


@pytest.mark.asyncio
async def test_no_blocks_at_all() -> None:
    rep = await CalendarDefense(Clock(), Google([]), Plan([])).scan()
    assert rep["say"] == "No mission blocks on the calendar in the next week to protect."
