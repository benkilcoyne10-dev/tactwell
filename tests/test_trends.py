"""Seven-day sparkline data: real rows only, gaps stay gaps, fixture mail and demo health never count."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from basil.integrations.health import HealthStore
from basil.trends import long_term, trends

TODAY = date(2026, 11, 26)


class Usage:
    def summary(self, days: int = 7) -> dict:
        return {"days": [{"date": "2026-11-26", "cost": 1.25}, {"date": "2026-11-24", "cost": 0.4}]}


def test_long_term_weeks_best_weeks_and_four_against_four(db) -> None:  # type: ignore[no-untyped-def]
    health = HealthStore(db)
    assert "Not enough" in long_term(db, TODAY)["say"]
    first = date(2026, 9, 28)  # a Monday, eight finished weeks before TODAY's week
    for n in range(8 * 7):
        week = n // 7
        health.upsert_daily((first + timedelta(days=n)).isoformat(), source="garmin",
                            sleep_hours=8.0 if week == 2 else (6.0 if week < 4 else 7.0), resting_hr=60 - week)
    health.upsert_daily("2026-11-23", source="garmin", sleep_hours=12)  # this week: listed, never compared
    health.upsert_daily("2026-09-21", source="demo", sleep_hours=12)  # simulator sample
    out = long_term(db, TODAY)
    assert [w["week"] for w in out["weeks"]][0] == "2026-09-28" and out["weeks"][-1]["finished"] is False
    assert out["weeks"][-1]["sleep_hours"] is None  # one day isn't a week's average
    assert out["best"]["sleep_hours"] == {"week": "2026-10-12", "value": 8.0}
    assert out["best"]["resting_hr"] == {"week": "2026-11-16", "value": 53.0}
    assert out["changes"] == {"sleep_hours": 0.5, "resting_hr": -4.0} and "hrv" not in out["best"]
    assert "week of Oct 12" in out["say"] and "down 4 bpm" in out["say"]


def test_trends_are_seven_days_oldest_first_with_gaps(db) -> None:  # type: ignore[no-untyped-def]
    health = HealthStore(db)
    health.upsert_daily("2026-11-25", source="garmin", sleep_hours=7.2, steps=9100)
    health.upsert_daily("2026-11-26", source="garmin", sleep_hours=6.1, steps=4000)
    health.upsert_daily("2026-11-23", source="demo", sleep_hours=9.9, steps=99999)  # simulator sample
    out = trends(db, Usage(), TODAY)
    assert out["days"][0] == "2026-11-20" and out["days"][-1] == "2026-11-26" and len(out["days"]) == 7
    assert out["sleep"][-2:] == [7.2, 6.1] and out["sleep"][3] is None  # the demo day is a gap
    assert out["steps"][-1] == 4000
    assert out["spend"][-1] == 1.25 and out["spend"][-3] == 0.4 and out["spend"][0] is None
    assert out["inbox"] == [None] * 7 or out["inbox"] == [0] * 7  # no inbox table in a bare db, or empty


def test_vitals_strip_only_while_garmin_is_fresh(db) -> None:  # type: ignore[no-untyped-def]
    health = HealthStore(db)
    health.upsert_daily("2026-11-22", source="garmin", resting_hr=52, body_battery=70, stress=30)
    out = trends(db, Usage(), TODAY)["vitals"]
    assert out["fresh"] is False and out["latest"] is None  # four days old: hidden
    health.upsert_daily("2026-11-25", source="garmin", resting_hr=55, body_battery=41, stress=38)
    out = trends(db, Usage(), TODAY)["vitals"]
    assert out["fresh"] and out["as_of"] == "2026-11-25"
    assert out["latest"] == {"resting_hr": 55, "body_battery": 41, "stress": 38}
    assert out["resting_hr"][2] == 52 and out["resting_hr"][-2] == 55 and out["resting_hr"][-1] is None
    health.upsert_daily("2026-11-26", source="csv", resting_hr=60)  # an import, not Garmin: not "fresh Garmin"
    assert trends(db, Usage(), TODAY)["vitals"]["as_of"] == "2026-11-25"


async def test_inbox_counts_only_actionable_real_mail(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        noon = datetime(2026, 11, 26, 12, 0).timestamp()
        rows = [("a", "gmail", "reply_needed", noon), ("b", "gmail", "fyi", noon), ("c", "fixture", "action", noon),
                ("d", "gmail", "action", noon - 86400), ("e", "gmail", "deadline", noon - 30 * 86400)]
        for mid, src, kind, ts in rows:
            basil.db.execute("INSERT INTO inbox_items(msg_id, source, kind, created_at, updated_at) VALUES(?,?,?,?,?)",
                             (mid, src, kind, ts, time.time()))
        out = trends(basil.db, basil.usage, TODAY)
        assert out["inbox"][-1] == 1 and out["inbox"][-2] == 1 and sum(out["inbox"]) == 2
    finally:
        basil.db.close()
