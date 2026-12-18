"""What Basil has noticed: patterns from real data, proposed first, used only after the user's yes."""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.events import EventBus
from basil.memory.insights import (InsightEngine, detect_mail, detect_notices, detect_recovery, detect_rhythm,
                                   detect_sleep, detect_training, detect_travel, flight_departures,
                                   register_insight_tools)
from basil.memory.learning import LearningMemory
from basil.memory.store import MemoryStore
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO

NOW = datetime(2026, 11, 26, 10, 0)  # a Thursday


def _engine(db: Any, now: datetime = NOW) -> InsightEngine:
    store = MemoryStore(db, time_fn=lambda: now.timestamp())
    return InsightEngine(LearningMemory(store), time_fn=lambda: now.timestamp(), now_fn=lambda: now)


def _seed_training(db: Any, source: str = "garmin", start: str = "17:30") -> None:
    day = NOW.date() - timedelta(days=41)
    while day < NOW.date():
        if day.weekday() in (0, 2, 4):  # Mon, Wed, Fri
            db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
                       (day.isoformat(), start, "strength", 60, source))
        day += timedelta(days=1)


def _seed_sleep(db: Any, source: str = "garmin") -> None:
    for i in range(1, 22):
        day = NOW.date() - timedelta(days=i)
        hours = 8.6 if day.weekday() >= 5 else 6.9
        db.execute("INSERT INTO health_daily(date, sleep_hours, source, updated_at) VALUES(?,?,?,?)",
                   (day.isoformat(), hours, source, 0))


# ------------------------------------------------------------------ detectors
def test_training_window_and_days_from_workouts() -> None:
    rows = [{"date": (date(2026, 10, 19) + timedelta(days=d)).isoformat(), "start": "17:30", "duration_min": 60}
            for d in range(0, 38) if (date(2026, 10, 19) + timedelta(days=d)).weekday() in (0, 2, 4)]
    found = {i["key"]: i for i in detect_training(rows)}
    window = found["training:window"]
    assert window["params"] == {"start": 17 * 60 + 30, "end": 18 * 60 + 30}
    assert "5:30 PM" in window["text"] and "6:30 PM" in window["text"]
    assert 0 < window["confidence"] <= 0.95
    assert found["training:days"]["params"]["weekdays"] == [0, 2, 4]


def test_scattered_workouts_are_not_a_window() -> None:
    rows = [{"date": f"2026-11-{d:02d}", "start": f"{h:02d}:00", "duration_min": 45}
            for d, h in ((2, 6), (5, 11), (9, 15), (12, 19), (16, 8), (19, 21))]
    assert not [i for i in detect_training(rows) if i["key"] == "training:window"]


def test_sleep_gap_needs_ten_nights() -> None:
    rows = [{"date": (NOW.date() - timedelta(days=i)).isoformat(),
             "sleep_hours": 8.6 if (NOW.date() - timedelta(days=i)).weekday() >= 5 else 6.9} for i in range(1, 22)]
    found = {i["key"]: i for i in detect_sleep(rows)}
    assert "6.9 h on weeknights" in found["sleep:weekend_gap"]["text"]
    assert detect_sleep(rows[:9]) == []


def test_training_days_have_to_beat_chance() -> None:
    # The user's real six weeks: 19 training days spread over the whole week (Sun 4, Thu-Sat 3, Mon-Wed 2). Four
    # weekdays clear "every other week", but 13 of 19 on four days is what chance gives: no "usually".
    spread = {6: 4, 3: 3, 4: 3, 5: 3, 0: 2, 1: 2, 2: 2}
    rows, start = [], date(2026, 10, 15)
    for wd, n in spread.items():
        first = start + timedelta(days=(wd - start.weekday()) % 7)
        rows += [{"date": (first + timedelta(weeks=k)).isoformat(), "start": f"{9 + 3 * k:02d}:00", "duration_min": 50}
                 for k in range(n)]
    assert not [i for i in detect_training(rows) if i["key"] == "training:days"]


def _vitals(early: tuple[float, float], late: tuple[float, float], days: int = 41) -> list[dict[str, Any]]:
    first = date(2026, 10, 16)
    out = []
    for n in range(days):
        rhr, hrv = early if n < days // 2 else late
        out.append({"date": (first + timedelta(days=n)).isoformat(), "resting_hr": rhr + (n % 3) - 1, "hrv": hrv})
    return out


def test_recovery_trend_from_resting_hr_and_hrv() -> None:
    better = detect_recovery(_vitals((65.3, 24.1), (62.5, 28.5)))
    assert len(better) == 1 and better[0]["key"] == "recovery:trend"
    text = better[0]["text"]
    assert text.startswith("Your last two weeks against your first two since October 16")
    assert "resting heart rate down from 65 to 62 bpm" in text and "overnight HRV up from 24 to 28 ms" in text
    assert "recovering well" in text and better[0]["params"]["rhr_before"] == pytest.approx(65.3, abs=0.2)
    worse = detect_recovery(_vitals((58, 40), (63, 33)))[0]["text"]
    assert "up from 58 to 63 bpm" in worse and "down from 40 to 33 ms" in worse and "strain" in worse
    mixed = detect_recovery(_vitals((60, 30), (63, 35)))[0]["text"]
    assert "recovering well" not in mixed and "strain" not in mixed  # numbers only when they disagree
    assert detect_recovery(_vitals((65, 24), (64, 25))) == []  # within normal wobble
    assert detect_recovery(_vitals((65, 24), (60, 30), days=20)) == []  # needs four weeks between the ends


def test_notice_kinds_acted_on_and_dismissed() -> None:
    rows = [{"kind": "package", "outcome": "acted"}] * 5 + [{"kind": "package", "outcome": "dismissed"}] + \
           [{"kind": "weather", "outcome": "dismissed"}] * 6 + [{"kind": "loop", "outcome": "acted"}] * 2
    keys = {i["key"] for i in detect_notices(rows)}
    assert keys == {"notices:acts_on:package", "notices:dismisses:weather"}  # 2 loop answers isn't a pattern


def test_chat_rhythm() -> None:
    stamps = [datetime(2026, 11, d, 20, m).timestamp() for d in range(10, 20) for m in (5, 40)]
    found = detect_rhythm(stamps)
    assert found and found[0]["params"]["start_hour"] in (18, 19, 20)
    assert detect_rhythm(stamps[:10]) == []


def test_mail_reply_rhythm() -> None:
    rows = [{"received": f"2026-11-{d:02d}T13:00", "replied": f"2026-11-{d:02d}T20:{10 + d:02d}"} for d in range(1, 10)]
    found = detect_mail(rows)
    assert found and "7:00 PM" in found[0]["text"] and "about 7 h" in found[0]["text"]
    assert detect_mail(rows[:7]) == []


def test_travel_rhythm_groups_legs_into_trips() -> None:
    events = []
    for start in ("2026-06-05T07:00", "2026-07-17T07:10", "2026-08-28T06:50", "2026-10-09T07:00"):
        events.append({"title": "Flight to Chicago (UA 512)", "start": start})
        events.append({"title": "Flight to Springfield (UA 4410)", "start": (datetime.fromisoformat(start) + timedelta(days=1)).isoformat()})
    events.append({"title": "Dentist", "start": "2026-09-01T09:00"})
    departures = flight_departures(events)
    assert len(departures) == 8
    found = {i["key"]: i for i in detect_travel(departures)}
    assert found["travel:departure_day"]["params"]["weekday"] == 4  # Friday
    assert "every 6 weeks" in found["travel:cadence"]["text"]
    assert detect_travel(departures[:4]) == []


async def test_travel_only_from_the_real_calendar(db) -> None:  # type: ignore[no-untyped-def]
    class Cal:
        def __init__(self, name: str) -> None:
            self.name = name

        async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
            return [{"title": "Flight to Chicago", "start": f"2026-{m:02d}-06T07:00"} for m in (6, 7, 8, 9, 10)]

    engine = _engine(db)
    assert await engine.refresh_travel(Cal("fixture")) == 0
    assert await engine.refresh_travel(None) == 0
    assert await engine.refresh_travel(Cal("google")) == 5
    engine.scan()
    assert "travel:cadence" in {i["key"] for i in engine.list()}


def test_fixture_inbox_replies_dont_count(db) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.inbox import SCHEMA_SQL

    db.conn.executescript(SCHEMA_SQL)
    cols = [r["name"] for r in db.query("PRAGMA table_info(inbox_items)")]
    if "replied" not in cols:
        db.execute("ALTER TABLE inbox_items ADD COLUMN replied TEXT")
    for d in range(1, 12):
        for source in ("fixture", "gmail"):
            db.execute("INSERT INTO inbox_items(msg_id, received, replied, source) VALUES(?,?,?,?)",
                       (f"{source}-{d}", f"2026-11-{d:02d}T13:00", f"2026-11-{d:02d}T20:30", source))
    engine = _engine(db)
    engine.scan()
    mail = [i for i in engine.list() if i["key"] == "mail:reply_rhythm"]
    assert mail and "11 replies" in mail[0]["evidence"]  # the 11 fixture rows are left out


# ------------------------------------------------------------------ the propose -> confirm flow
async def test_patterns_are_proposed_not_used_until_yes(db) -> None:  # type: ignore[no-untyped-def]
    _seed_training(db)
    engine = _engine(db)
    assert engine.scan()["proposed"] >= 2
    items = {i["key"]: i for i in engine.list()}
    assert items["training:window"]["status"] == "proposed"
    assert items["training:window"]["first_seen"] == NOW.date().isoformat()
    wednesday_6pm = datetime(2026, 11, 25, 18, 0)
    assert not engine.in_training_window(wednesday_6pm)  # proposed: shapes nothing
    assert engine.context_block() == ""

    await engine.answer("training:window", "yes")
    assert engine.in_training_window(wednesday_6pm)
    assert engine.in_training_window(datetime(2026, 11, 26, 18, 0))  # days not confirmed: any day
    await engine.answer("training:days", "yes")
    assert not engine.in_training_window(datetime(2026, 11, 26, 18, 0))  # Thursday isn't a training day
    assert not engine.in_training_window(datetime(2026, 11, 25, 19, 0))  # after the window
    assert "You usually train" in engine.context_block()


async def test_no_is_never_asked_again_and_forget_is_never_relearned(db) -> None:  # type: ignore[no-untyped-def]
    _seed_training(db)
    engine = _engine(db)
    engine.scan()
    await engine.answer("training:window", "no")
    db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES('2026-11-25','17:35','run',40,'garmin')")
    engine.scan(force=True)
    assert {i["key"]: i["status"] for i in engine.list()}["training:window"] == "rejected"

    await engine.answer("training:days", "forget")
    assert "training:days" not in {i["key"] for i in engine.list()}
    engine.scan(force=True)
    assert "training:days" not in {i["key"] for i in engine.list()}
    with pytest.raises(KeyError):
        await engine.answer("training:days", "yes")


async def test_a_guess_that_stops_holding_is_withdrawn_but_answers_stay(db) -> None:  # type: ignore[no-untyped-def]
    _seed_training(db)
    engine = _engine(db)
    engine.scan()
    await engine.answer("training:window", "no")
    assert {"training:window", "training:days"} <= {i["key"] for i in engine.list()}
    db.execute("DELETE FROM workouts")  # the pattern is gone from the data
    out = engine.scan(force=True)
    assert out["withdrawn"] == 1
    left = {i["key"]: i["status"] for i in engine.list()}
    assert "training:days" not in left  # never asked, now untrue: withdrawn quietly
    assert left["training:window"] == "rejected"  # his no stays, so it's never put to him again
    assert not db.query("SELECT 1 FROM memories WHERE status='proposed' AND content LIKE 'Your training days%'")


def test_simulator_and_demo_data_never_count(db) -> None:  # type: ignore[no-untyped-def]
    _seed_training(db, source="demo")
    _seed_sleep(db, source="demo")
    _seed_training(db, source="simulator", start="06:00")
    engine = _engine(db)
    assert engine.scan()["proposed"] == 0
    assert engine.list() == []


def test_test_sessions_and_briefing_dont_count_as_rhythm(db) -> None:  # type: ignore[no-untyped-def]
    for d in range(10, 20):
        for m in (5, 40):
            ts = datetime(2026, 11, d, 20, m).timestamp()
            db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)", (ts, "zz-test-1", "user", "hi"))
            db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)", (ts, "briefing", "user", "x"))
    assert _engine(db).scan()["proposed"] == 0


def test_scan_is_throttled(db) -> None:  # type: ignore[no-untyped-def]
    engine = _engine(db)
    assert engine.scan()["scanned"]
    assert not engine.scan()["scanned"]
    assert engine.scan(force=True)["scanned"]


async def test_feedback_becomes_acts_on_ranking(db) -> None:  # type: ignore[no-untyped-def]
    engine = _engine(db)
    for _ in range(6):
        engine.record_feedback("package", "acted")
    for _ in range(5):
        engine.record_feedback("headsup", "acted")
    engine.record_feedback("headsup", "dismissed")
    with pytest.raises(ValueError):
        engine.record_feedback("package", "maybe")
    engine.scan()
    assert engine.acts_on() == []
    await engine.answer("notices:acts_on:package", "yes")
    await engine.answer("notices:acts_on:headsup", "yes")
    assert engine.acts_on() == ["package", "headsup"]


async def test_api_feedback_list_and_answer(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        note = await basil.notifier.notify("package", "The router arrives Saturday instead of Friday.", speak=False)
        for _ in range(5):
            resp = await client.post(f"/api/notifications/{note['id']}/feedback", json={"outcome": "acted"})
            assert resp.status == 200, await resp.text()
        assert (await client.post(f"/api/notifications/{note['id']}/feedback", json={"outcome": "meh"})).status == 400
        assert (await client.post("/api/notifications/99999/feedback", json={"outcome": "acted"})).status == 404
        body = await (await client.get("/api/insights?rescan=1")).json()
        keys = {i["key"]: i for i in body["insights"]}
        assert keys["notices:acts_on:package"]["status"] == "proposed"
        resp = await client.post("/api/insights/notices:acts_on:package/answer", json={"answer": "yes"})
        assert (await resp.json())["outcome"] == "confirmed"
        assert basil.insights.acts_on() == ["package"]
        assert "Patterns the user confirmed" in await basil._context("what's new?", "chat", None)
        assert (await client.post("/api/insights/nope/answer", json={"answer": "yes"})).status == 404
    finally:
        await client.close()
        await basil.stop()


# ------------------------------------------------------------------ behaviour: notifier holds, tools gated
async def test_notifier_holds_non_urgent_during_confirmed_training(db) -> None:  # type: ignore[no-untyped-def]
    _seed_training(db)
    engine = _engine(db)
    engine.scan()
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 25, 17, 50, tzinfo=CHICAGO))
    notifier = Notifier(db, EventBus(), clock, None, "22:00", "08:00")
    notifier.insights = engine
    assert not (await notifier.notify("note", "Your package moved to Saturday."))["held_for_quiet"]
    await engine.answer("training:window", "yes")
    assert (await notifier.notify("note", "Your package moved to Saturday."))["held_for_quiet"]
    assert not (await notifier.notify("alarm", "Garage open", urgent=True))["held_for_quiet"]


async def test_only_owner_can_answer_through_the_tool(db) -> None:  # type: ignore[no-untyped-def]
    _seed_training(db)
    engine = _engine(db)
    registry = ToolRegistry()
    register_insight_tools(registry, engine)
    listed = await registry.get("what_basil_noticed").handler({}, ToolContext(source="chat"))
    assert any(i["key"] == "training:window" for i in listed["insights"])
    answer = registry.get("answer_noticed").handler
    refused = await answer({"key": "training:window", "answer": "yes"}, ToolContext(source="autonomous"))
    assert "error" in refused
    assert (await answer({"key": "training:window", "answer": "yes"}, ToolContext(source="voice")))["outcome"] == "confirmed"


def test_mail_reply_rhythm_reads_real_gmail_dates() -> None:
    rows = [{"received": f"Sun, {d:02d} Nov 2026 13:00:00 -0600", "replied": f"2026-11-{d:02d}T20:{10 + d:02d}:00-06:00"}
            for d in range(1, 10)]
    assert detect_mail(rows)


async def test_new_data_never_moves_a_confirmed_window_without_a_new_yes(db) -> None:  # type: ignore[no-untyped-def]
    _seed_training(db)
    engine = _engine(db)
    engine.scan(force=True)
    await engine.answer("training:window", "yes")
    db.execute("UPDATE workouts SET start='09:00'")
    engine.scan(force=True)
    window = next(i for i in engine.confirmed() if i["key"] == "training:window")
    assert window["params"]["start"] == 17 * 60 + 30 and "5:30 PM" in window["text"]


async def test_the_noticed_tool_scans_off_the_event_loop(db) -> None:  # type: ignore[no-untyped-def]
    engine = _engine(db)
    seen: list[int] = []
    engine.scan = lambda force=False: seen.append(threading.get_ident()) or {}  # type: ignore[method-assign]
    registry = ToolRegistry()
    register_insight_tools(registry, engine)
    await registry.get("what_basil_noticed").handler({}, ToolContext(source="chat"))
    assert seen and seen[0] != threading.get_ident()
