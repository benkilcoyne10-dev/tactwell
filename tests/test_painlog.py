"""Pain journal: quick ratings, and honest patterns against sleep, training, rucks, sauna and cold."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

import pytest

from basil.clock import Clock
from basil.cos.painlog import PainLog, norm_area, register_pain_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO

TODAY = date(2027, 1, 31)


def build(db):  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2027, 1, 31, 20, tzinfo=CHICAGO))
    return PainLog(db, clock)


def test_logging_rules(db):
    pain = build(db)
    assert pain.log(4, "Neck", "stiff on the left")["area"] == "neck"
    assert pain.log(6, "neck")["rating"] == 6  # the latest rating that day wins
    assert pain.recent() == [{"day": "2027-01-31", "area": "neck", "rating": 6, "note": "stiff on the left"}]
    assert norm_area("shoulders") == "shoulder" and norm_area("traps") == "neck"
    with pytest.raises(ValueError):
        pain.log(11)
    with pytest.raises(ValueError):
        pain.log(3, day="2027-02-02")
    with pytest.raises(ValueError):
        pain.tag("yoga")
    assert pain.tag("cold plunge") == "cold"


def test_too_few_days_says_how_many_more(db):
    pain = build(db)
    pain.log(3)
    out = pain.patterns()
    assert out["found"] == [] and out["need"] == 7 and "not medical advice" in out["note"]


def test_rucks_and_short_sleep_show_up_with_counts(db):
    pain = build(db)
    for back in range(12):
        day = TODAY - timedelta(days=back)
        ruck = back % 3 == 0
        short = back % 2 == 0
        db.execute("INSERT INTO health_daily(date, sleep_hours, source, updated_at) VALUES(?,?,?,?)",
                   (day.isoformat(), 5.5 if short else 8.0, "garmin", time.time()))
        if ruck:
            db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
                       ((day - timedelta(days=1)).isoformat(), "07:00", "Rucking", 60, "garmin"))
        pain.log(3 + (3 if ruck else 0) + (1 if short else 0), day=day.isoformat())
    # a fake simulator workout never counts
    db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
               ((TODAY - timedelta(days=2)).isoformat(), "08:00", "Rucking", 90, "demo"))
    out = pain.patterns()
    found = {f["factor"]: f for f in out["found"]}
    assert found["ruck"]["n_with"] == 4 and found["ruck"]["n_without"] == 8
    assert found["ruck"]["text"].startswith("Neck pain averages ") and "the day after a ruck" in found["ruck"]["text"]
    assert found["ruck"]["diff"] >= 2.5
    assert "short sleep" in found and found["short sleep"]["diff"] > 0
    assert out["found"][0]["factor"] == "ruck"  # the biggest difference first
    assert "sauna" not in found  # never tagged: no pattern invented


def _train(db, back, minutes, source="garmin"):  # type: ignore[no-untyped-def]
    db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
               ((TODAY - timedelta(days=back)).isoformat(), "07:00", "Running", minutes, source))


def _rate(pain, ratings, area="neck"):  # type: ignore[no-untyped-def]
    for back, rating in ratings:
        pain.log(rating, area, day=(TODAY - timedelta(days=back)).isoformat())


def test_injury_watch_needs_pain_and_load_up_together(db):
    pain = build(db)
    assert "no pain ratings" in pain.watch()["say"]
    _rate(pain, [(0, 5)])
    need = pain.watch()["areas"][0]
    assert need["state"] == "need" and (need["need_week"], need["need_before"]) == (1, 2)
    assert pain.answer("Basil, injury watch?") == "Neck: injury watch needs 1 more from this week and " \
                                                  "2 more from the three weeks before to compare."
    _rate(pain, [(2, 4), (10, 2), (20, 2)])
    for back in (8, 15, 22):
        _train(db, back, 100)
    _train(db, 1, 120)
    _train(db, 3, 500, source="demo")  # a simulator workout never counts
    out = pain.watch()
    assert out["load"] == {"week_min": 120, "usual_min": 100, "up": False}
    assert out["areas"][0]["state"] == "pain_up" and "hasn't jumped" in out["say"]
    _train(db, 4, 140)
    out = pain.watch()
    assert out["load"]["up"] and out["areas"][0]["state"] == "flag"
    assert out["areas"][0]["text"].startswith("Injury watch: your neck averaged 4.5 this week against 2 in")
    assert "260 training minutes against a usual 100" in out["say"] and "not a diagnosis" in out["say"]


def test_injury_watch_quiet_when_pain_is_flat_or_low_and_without_history(db):
    pain = build(db)
    _rate(pain, [(0, 2), (2, 2), (10, 0), (20, 0)])  # up, but still under 3
    _train(db, 1, 400)
    out = pain.watch()
    assert out["load"] is None and out["areas"][0]["state"] == "quiet"
    _rate(pain, [(0, 6), (2, 6)])
    out = pain.watch()
    assert out["areas"][0]["state"] == "pain_up" and "enough training history" in out["say"]
    assert pain.answer("what's my neck like") is None


async def test_injury_watch_tells_him_once_a_week_and_never_aloud(db):
    pain = build(db)
    _rate(pain, [(0, 6), (1, 6), (10, 2), (20, 2)])
    for back, minutes in ((1, 300), (8, 90), (15, 90)):
        _train(db, back, minutes)
    sent = []

    class Notifier:
        async def notify(self, kind, text, **kw):  # type: ignore[no-untyped-def]
            sent.append((kind, text, kw))

    assert await pain.alert(Notifier()) == ["neck"]
    assert await pain.alert(Notifier()) == []
    assert sent[0][0] == "injury_watch" and sent[0][2] == {"speak": False} and len(sent) == 1
    pain.clock.freeze(datetime(2027, 2, 7, 20, tzinfo=CHICAGO))
    for day in ("2027-02-07", "2027-02-06"):
        pain.log(8, "neck", day=day)
    db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
               ("2027-02-06", "07:00", "Running", 600, "garmin"))
    assert await pain.alert(Notifier()) == ["neck"]


async def test_tools_tag_yesterday(db):
    pain = build(db)
    reg = ToolRegistry()
    register_pain_tools(reg, pain)
    out = (await reg.execute("pain_log", {"rating": 5, "area": "shoulder", "yesterday_tags": ["sauna"]},
                             ToolContext())).data
    assert out["saved"] == {"day": "2027-01-31", "area": "shoulder", "rating": 5}
    assert db.one("SELECT tag FROM pain_tags WHERE day='2027-01-30'")["tag"] == "sauna"
    listed = (await reg.execute("pain_patterns", {"area": "shoulder"}, ToolContext())).data
    assert listed["area"] == "shoulder" and listed["recent"][0]["rating"] == 5
