"""Calendar asks, answered from the real calendar with no model call."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

import pytest

from basil.clock import Clock
from basil.cos.agenda import Agenda, parse
from tests.conftest import CHICAGO

EVENTS = [  # Friday Nov 27 2026
    {"title": "Standup", "start": "2026-11-27T08:00:00-06:00", "end": "2026-11-27T08:30:00-06:00"},
    {"title": "Gym", "start": "2026-11-27T12:00:00-06:00", "end": "2026-11-27T13:00:00-06:00"},
    {"title": "Flight home", "start": "2026-11-27T17:33:00-06:00", "end": "2026-11-27T19:52:00-06:00"},
    {"title": "Frontier install", "start": "2026-11-28T08:00:00-06:00", "end": "2026-11-28T12:00:00-06:00"},
    {"title": "Move help", "start": "2026-11-28", "end": "2026-11-30", "all_day": True},
    {"title": "Advisor call", "start": "2026-12-09T15:00:00+00:00", "end": "2026-12-09T16:00:00+00:00"},
    {"title": "Broken", "start": "soon"},
]


class Cal:
    def __init__(self, events: list[dict[str, Any]] | None = None, name: str = "google") -> None:
        self.name, self._events = name, EVENTS if events is None else events

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return [dict(e) for e in self._events]


def make(events: list[dict[str, Any]] | None = None, hour: int = 9, name: str = "google") -> Agenda:
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 27, hour, 0, tzinfo=CHICAGO))
    return Agenda(clock, Cal(events, name))


@pytest.mark.parametrize("said,kind,days", [
    ("what's on my calendar today", "list", [27]),
    ("Basil, what's my schedule tomorrow?", "list", [28]),
    ("what do I have tomorrow", "list", [28]),
    ("what's tomorrow look like", "list", [28]),
    ("what does Sunday look like", "list", [29]),
    ("do I have anything on Saturday", "list", [28]),
    ("what's on for the weekend", "list", [28, 29]),
    ("what's on this week", "list", [27, 28, 29]),
    ("what time is my first thing tomorrow", "first", [28]),
    ("when does my day start tomorrow", "first", [28]),
    ("what's my last thing today", "last", [27]),
    ("how many meetings do I have this week", "count", [27, 28, 29]),
    ("what's my next meeting", "next", [27]),
    ("what's next on my calendar", "next", [27]),
    ("when is my next appointment", "next", [27]),
])
def test_reading_the_question(said: str, kind: str, days: list[int]) -> None:
    asked = parse(said, date(2026, 11, 27))
    assert asked and asked["kind"] == kind and asked["days"] == [date(2026, 11, d) for d in days]


@pytest.mark.parametrize("said", [
    "what do I have in the fridge", "what's on TV", "what do I have to do about the LLC",
    "what's on my calendar on December 9th", "do I have anything from Nia", "what's my next move",
    "do I have anything after lunch with Sam", "do I have anything after 25", "what's the weather tomorrow",
    "when is my next workout",
])
def test_other_questions_go_to_the_model(said: str) -> None:
    assert parse(said, date(2026, 11, 27)) is None


def test_after_five_means_the_afternoon() -> None:
    today = date(2026, 11, 27)
    assert parse("do I have anything after 5", today)["after"] == time(17)
    assert parse("do I have anything after 8 am tomorrow", today)["after"] == time(8)
    assert parse("is there anything tomorrow after 11", today)["days"] == [date(2026, 11, 28)]


async def test_a_day_leaves_out_what_is_over() -> None:
    assert await make(hour=10).answer("what do I have today") == "Today: Gym at 12 PM; Flight home at 5:33 PM."
    assert await make().answer("what's tomorrow look like") == \
        "Tomorrow: Frontier install at 8 AM; Move help, all day."
    assert await make(hour=23).answer("what's on my calendar today") == "Nothing left on your calendar today."


async def test_after_a_time() -> None:
    assert await make().answer("do I have anything after 5") == "Yes. Today: Flight home at 5:33 PM."
    assert await make().answer("do I have anything after 9 pm") == "Nothing after 9 PM today."


async def test_first_last_next_and_count() -> None:
    assert await make(hour=7).answer("what's my first thing today") == "Your first thing today is Standup, at 8 AM."
    assert await make().answer("what's my last thing today") == "Your last thing today is Flight home, at 5:33 PM."
    assert await make().answer("what's my next meeting") == "Next on your calendar: Gym, today at 12 PM."
    assert await make().answer("how many meetings do I have tomorrow") == "2 things on your calendar tomorrow."
    assert await make([]).answer("how many meetings do I have this week") == \
        "Nothing on your calendar the rest of this week."


async def test_a_far_next_event_says_its_date_in_local_time() -> None:
    assert await make([EVENTS[5]]).answer("when is my next appointment") == \
        "Next on your calendar: Advisor call, Wednesday, December 9 at 9 AM."


async def test_never_from_the_fixture_and_says_when_unreachable() -> None:
    assert await make(name="fixture").answer("what do I have today") == "I can't see your real calendar right now."

    class Down(Cal):
        async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
            raise OSError("offline")

    agenda = make()
    agenda.google = Down()
    assert await agenda.answer("what do I have today") == "I couldn't reach your calendar just now."
    assert await agenda.answer("what's the weather") is None


async def test_the_app_answers_it_before_the_model(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        assert await app.voice.protocol_runner("what's tomorrow look like") == "I can't see your real calendar right now."
    finally:
        await app.stop()
