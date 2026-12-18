"""Conflict radar: overlaps, events during a flight, tight connections, deadlines on a travel day, and the
heads-up wiring that flags tomorrow's clashes the day before."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.conflicts import find_conflicts, split_calendar
from basil.cos.headsup import HeadsUp, register_headsup_tools

CHI = ZoneInfo("America/Chicago")
DAY = date(2026, 12, 8)


def _t(h: int, m: int = 0, d: date = DAY) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=CHI)


def test_overlap_and_back_to_back() -> None:
    events = [{"title": "Clerk call", "start": _t(14), "end": _t(14, 30)},
              {"title": "Lift with Sam", "start": _t(14, 15), "end": _t(15)},
              {"title": "Dinner", "start": _t(15), "end": _t(16)},  # back to back is fine
              {"title": "Holiday", "start": _t(0), "end": _t(23, 59), "all_day": True}]
    out = find_conflicts(DAY, events)
    assert [c["kind"] for c in out] == ["overlap"]
    assert out[0]["text"] == "Clerk call (2:00 PM–2:30 PM) overlaps Lift with Sam (2:15 PM–3:00 PM)."
    assert out[0]["at"] == _t(14, 15)


def test_short_block_inside_a_long_window_is_not_a_clash() -> None:
    events = [{"title": "Fiber install window", "start": _t(8), "end": _t(12)},
              {"title": "Meditate (10 min)", "start": _t(9, 40), "end": _t(9, 50)},
              {"title": "Stretch", "start": _t(11, 50), "end": _t(12, 10)}]  # sticks out past the window
    out = find_conflicts(DAY, events)
    assert [c["items"] for c in out] == [["Fiber install window", "Stretch"]]


def test_event_during_flight_and_deadline_on_travel_day() -> None:
    flights = [{"title": "DL 1432 DEN→SGF", "start": _t(9, 5), "end": _t(10, 20)}]
    events = [{"title": "Coaching call", "start": _t(9, 30), "end": _t(10)}]
    deadlines = [{"title": "LLC annual report", "date": DAY}, {"title": "Other", "date": date(2026, 12, 9)}]
    out = find_conflicts(DAY, events, flights, deadlines)
    assert [c["kind"] for c in out] == ["during_flight", "deadline_travel_day"]
    assert "while you're on DL 1432" in out[0]["text"]
    assert out[1]["text"] == "LLC annual report is due the day you fly (DL 1432 DEN→SGF at 9:05 AM)."
    assert find_conflicts(date(2026, 12, 9), events, flights, deadlines) == []


def test_tight_connection_and_deadline_due_in_the_air() -> None:
    flights = [{"title": "AA 4482 DEN→ORD", "start": _t(15), "end": _t(16, 40)},
               {"title": "UA 5521 ORD→SGF", "start": _t(17, 5), "end": _t(18, 10)}]
    deadlines = [{"title": "Signature sheets to the clerk", "date": DAY, "time": "17:30"}]
    out = find_conflicts(DAY, [], flights, deadlines)
    assert [c["kind"] for c in out] == ["tight_connection", "deadline_in_flight"]
    assert out[0]["text"] == "Only 25 min to connect: AA 4482 lands 4:40 PM, UA 5521 leaves 5:05 PM."
    assert out[1]["text"].startswith("Signature sheets to the clerk is due at 5:30 PM, while you're on UA 5521")
    roomy = [flights[0], {**flights[1], "start": _t(18), "end": _t(19)}]
    assert [c["kind"] for c in find_conflicts(DAY, [], roomy)] == []  # 80 minutes is a normal connection


def test_split_calendar_reads_google_rows() -> None:
    raw = [{"title": "Flight to Springfield (DL 1432)", "start": "2026-12-08T09:05:00-06:00",
            "end": "2026-12-08T10:20:00-06:00"},
           {"title": "Clerk call", "start": "2026-12-08T14:00:00-06:00"},  # no end: an hour
           {"title": "Holiday", "start": "2026-12-08", "all_day": True},
           {"title": "Broken", "start": "not a date"}]
    events, flights = split_calendar(raw, CHI, lambda t: "Flight" in t)
    assert [f["title"] for f in flights] == ["Flight to Springfield (DL 1432)"]
    assert [e["title"] for e in events] == ["Clerk call", "Holiday"]
    assert events[0]["end"] == _t(15) and events[1]["all_day"]


# ------------------------------------------------------------------ heads-up wiring
class FakeGoogle:
    def __init__(self, events):
        self._events = events

    async def events(self, start, end):
        return [dict(e) for e in self._events]


class FakeKeyDates:
    def upcoming(self, days=60):
        return [{"date": "2026-11-27", "time": "17:30", "title": "LLC annual report due", "days_left": 1,
                 "warn_days": 0}]


class FakeNotifier:
    def __init__(self):
        self.said = []

    async def notify(self, kind, text, urgent=False, room=None, speak=True):
        self.said.append((kind, text))
        return {}


TRIP = [  # The user flies home Fri Nov 27
    {"id": "f1", "title": "Flight to Chicago O'Hare (AA 4482)", "start": "2026-11-27T15:00:00-06:00",
     "end": "2026-11-27T16:40:00-06:00"},
    {"id": "f2", "title": "Flight to Springfield (UA 5521)", "start": "2026-11-27T17:05:00-06:00",
     "end": "2026-11-27T18:10:00-06:00"},
    {"id": "c", "title": "Call with Dana", "start": "2026-11-27T16:00:00-06:00",
     "end": "2026-11-27T16:30:00-06:00"},
    {"id": "past", "title": "Breakfast", "start": "2026-11-26T08:00:00-06:00", "end": "2026-11-26T09:00:00-06:00"},
    {"id": "past2", "title": "Gym", "start": "2026-11-26T08:30:00-06:00", "end": "2026-11-26T09:30:00-06:00"},
]


def _hu(db, h=19, events=TRIP, notifier=None):  # type: ignore[no-untyped-def]
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 11, 26, h, 0, tzinfo=CHI))
    hu = HeadsUp(c, db, None, FakeGoogle(events), None, notifier=notifier)
    hu.keydates = FakeKeyDates()
    return hu


async def test_tomorrows_clashes_show_as_chips_and_past_ones_dont(db) -> None:  # type: ignore[no-untyped-def]
    items = [i for i in await _hu(db).items() if i["kind"] == "conflict"]
    texts = [i["text"] for i in items]
    assert "Tomorrow: Call with Dana at 4:00 PM is while you're on Flight to Chicago O'Hare (AA 4482) " \
           "(3:00 PM–4:40 PM)" in texts
    assert any(t.startswith("Tomorrow: Only 25 min to connect: AA 4482") for t in texts)
    assert all(i["short"].startswith("Tomorrow: ") for i in items)  # the morning card reads only "short"
    assert all(i["ends"].startswith("2026-11-27T") for i in items)
    assert any("LLC annual report due is due at 5:30 PM, while you're on" in t for t in texts)
    assert not any("Breakfast" in t for t in texts)  # this morning's overlap is over: nothing to do about it
    assert not any(i["urgent"] for i in items)  # the day before is for the evening look-ahead, not a ping


async def test_evening_look_ahead_says_the_clash_once(db) -> None:  # type: ignore[no-untyped-def]
    notifier = FakeNotifier()
    hu = _hu(db, h=20, notifier=notifier)
    hu.evening_time = "19:30"
    text = await hu.evening_tick()
    assert "3 clashes: Call with Dana at 4:00 PM is while you're on" in text
    assert "Only 25 min to connect" in text
    assert notifier.said == [("evening", text)]
    assert await hu.evening_tick() == ""  # once a day


async def test_clean_calendar_says_nothing(db) -> None:  # type: ignore[no-untyped-def]
    calm = [{"id": "a", "title": "Lift", "start": "2026-11-27T09:00:00-06:00", "end": "2026-11-27T10:00:00-06:00"},
            {"id": "b", "title": "Lunch", "start": "2026-11-27T12:00:00-06:00", "end": "2026-11-27T13:00:00-06:00"}]
    hu = _hu(db, events=calm)
    assert [i for i in await hu.items() if i["kind"] == "conflict"] == []
    assert "clash" not in (await hu.evening()).lower()


async def test_conflict_radar_tool(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    registry = ToolRegistry()
    register_headsup_tools(registry, _hu(db))
    tool = registry.get("conflict_radar")
    out = await tool.handler({"days": 3}, None)
    assert out["days_checked"] == 3
    assert {c["date"] for c in out["conflicts"]} == {"2026-11-26", "2026-11-27"}
    assert "tight_connection" in {c["kind"] for c in out["conflicts"]}


async def test_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        body = await (await client.get("/api/conflicts?days=3")).json()
        assert body["days"] == 3 and isinstance(body["conflicts"], list)
        assert (await client.get("/api/conflicts?days=x")).status == 400
    finally:
        await client.close()
        await basil.stop()
