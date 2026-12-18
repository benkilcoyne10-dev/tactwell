"""Content calendar: two slots a week from real data, honest when there's nothing, never posts."""
from __future__ import annotations

import asyncio
from datetime import datetime

from basil.clock import Clock
from basil.cos.contentcalendar import ContentCalendar
from tests.conftest import CHICAGO


class Posts:
    def __init__(self, day=None, lifts=()):  # type: ignore[no-untyped-def]
        self.out = {"day": day, "lifts": list(lifts)}

    def facts(self):  # type: ignore[no-untyped-def]
        return self.out


class Rows:
    def __init__(self, rows=()):  # type: ignore[no-untyped-def]
        self.rows = list(rows)

    def list(self):  # type: ignore[no-untyped-def]
        return self.rows

    all = list


def calendar(posts=None, projects=(), drills=()):  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 10, 9, 0, tzinfo=CHICAGO))  # a Thursday
    return ContentCalendar(clock, posts or Posts(), Rows(projects), Rows(drills))


def test_two_slots_a_week_filled_from_real_things() -> None:
    c = calendar(Posts("2026-12-08", [{"exercise": "squat", "top": "225x5", "pr": True}]),
                 [{"title": "Garage gym build", "mission": ""}, {"title": "Tax paperwork", "mission": ""}],
                 [{"name": "3-man weave", "skills": ["passing"]}])
    slots = c.plan()
    assert [s["date"] for s in slots] == ["2026-12-11", "2026-12-15", "2026-12-18", "2026-12-22"]
    assert [s["from"] for s in slots] == ["lifts", "project", "drill", "you"]
    assert "new best on squat, 225x5" in slots[0]["idea"] and "Tax" not in str(slots)


def test_nothing_logged_says_so_and_old_sessions_are_not_news() -> None:
    c = calendar(Posts("2026-11-01", [{"exercise": "squat", "top": "225x5", "pr": False}]))
    assert [s["from"] for s in c.plan()] == ["you", "open", "open", "open"]


def test_answers_only_when_a_person_asks() -> None:
    c = calendar()
    for text in ["What should I post this week?", "Basil, content calendar", "show me my content calendar"]:
        said = asyncio.run(c.instant(text, True))
        assert said and said[0].endswith("Nothing's posted."), text
    assert asyncio.run(c.instant("what should I post this week?", False)) is None
    assert asyncio.run(c.instant("did my post go out?", True)) is None
