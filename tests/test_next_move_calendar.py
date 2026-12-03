"""Next best move, calendar gaps: the missions engine reads today's real events (cached, async) so the training
move can name a free time. Fake calendar and fake workouts only; no Google calls."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from basil.cos.missions import Missions

TZ = ZoneInfo("America/Chicago")


class _Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment


class _Kpis:
    """One training day in the last week, three in the last four: strength is 3 short of 4."""

    def _training_days(self, start: date, end: date) -> list[date]:
        days = [end - timedelta(days=2), end - timedelta(days=10), end - timedelta(days=17)]
        return [d for d in days if start <= d <= end]


class _Cal:
    name = "google"

    def __init__(self, events: list[dict]) -> None:
        self.events_list, self.calls = events, 0

    async def events(self, start: datetime, end: datetime) -> list[dict]:
        self.calls += 1
        return self.events_list


def _ev(h1: int, m1: int, h2: int, m2: int, title: str = "busy") -> dict:
    d = date(2026, 11, 28)
    return {"title": title, "start": datetime(d.year, d.month, d.day, h1, m1, tzinfo=TZ).isoformat(),
            "end": datetime(d.year, d.month, d.day, h2, m2, tzinfo=TZ).isoformat(), "all_day": False}


def _strength(m: Missions) -> dict:
    return next(r for r in m.board()["missions"] if r["id"] == "strength")


async def test_the_training_move_names_todays_longest_free_block(db):
    clock = _Clock(datetime(2026, 11, 28, 9, 0, tzinfo=TZ))
    cal = _Cal([_ev(9, 0, 13, 0), _ev(13, 30, 15, 0), _ev(18, 0, 21, 0)])
    m = Missions(db, clock, kpis=_Kpis(), google=cal)
    assert _strength(m)["next_move"]["move"] == "Train today"  # nothing read yet
    assert await m.refresh_calendar()
    mv = _strength(m)["next_move"]
    assert mv["move"] == "Train at 3 PM; you're free until 6 PM"
    assert mv["why"] == "1 of 4 days in the last 7; 3 short of the target."


async def test_the_calendar_is_cached_and_reread_after_ten_minutes(db):
    clock = _Clock(datetime(2026, 11, 28, 9, 0, tzinfo=TZ))
    cal = _Cal([])
    m = Missions(db, clock, kpis=_Kpis(), google=cal)
    await m.refresh_calendar()
    await m.refresh_calendar()
    assert cal.calls == 1
    clock.moment += timedelta(minutes=11)
    await m.refresh_calendar()
    assert cal.calls == 2
    clock.moment += timedelta(days=1)  # a new day always re-reads
    await m.refresh_calendar()
    assert cal.calls == 3


async def test_free_time_is_counted_from_now_and_yesterdays_cache_is_ignored(db):
    clock = _Clock(datetime(2026, 11, 28, 16, 20, tzinfo=TZ))
    m = Missions(db, clock, kpis=_Kpis(), google=_Cal([_ev(18, 0, 21, 0)]))
    await m.refresh_calendar()
    assert _strength(m)["next_move"]["move"] == "Train at 4:20 PM; you're free until 6 PM"
    clock.moment = datetime(2026, 11, 29, 8, 0, tzinfo=TZ)  # the cache is yesterday's: no time is named
    assert m.free_block() is None
    assert _strength(m)["next_move"]["move"] == "Train today"


async def test_a_demo_calendar_is_never_read(db):
    cal = _Cal([_ev(9, 0, 10, 0)])
    cal.name = "fixture"
    m = Missions(db, _Clock(datetime(2026, 11, 28, 9, 0, tzinfo=TZ)), kpis=_Kpis(), google=cal)
    assert await m.refresh_calendar() is False
    assert cal.calls == 0 and _strength(m)["next_move"]["move"] == "Train today"


async def test_a_failing_or_missing_calendar_leaves_the_plain_move(db):
    class _Broken(_Cal):
        async def events(self, start, end):
            raise RuntimeError("offline")

    clock = _Clock(datetime(2026, 11, 28, 9, 0, tzinfo=TZ))
    m = Missions(db, clock, kpis=_Kpis(), google=_Broken([]))
    assert await m.refresh_calendar() is False
    assert _strength(m)["next_move"]["move"] == "Train today"
    assert await Missions(db, clock, kpis=_Kpis()).refresh_calendar() is False


async def test_a_packed_day_with_no_hour_free_keeps_train_today(db):
    clock = _Clock(datetime(2026, 11, 28, 9, 0, tzinfo=TZ))
    events = [_ev(h, 0, h, 50) for h in range(9, 22)]
    m = Missions(db, clock, kpis=_Kpis(), google=_Cal(events))
    await m.refresh_calendar()
    assert _strength(m)["next_move"]["move"] == "Train today"
