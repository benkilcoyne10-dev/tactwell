"""The one-time Garmin history pull: six weeks on the first round with a thin history, then a pattern scan,
so "What Basil has noticed" has real nights to work from on day one instead of weeks later."""
from __future__ import annotations

import json
from datetime import date, timedelta

from basil.db import Database
from basil.integrations.health import HISTORY_DAYS, HealthStore
from basil.memory.insights import LOOKBACK_DAYS

TODAY = date(2026, 11, 26)


class FakeGarmin:
    """Mocked Garmin Connect payloads: short weeknights, long weekends, lifting Mon/Wed/Fri at 6:15."""

    def __init__(self) -> None:
        self.days_asked: list[str] = []

    def get_stats(self, day):  # type: ignore[no-untyped-def]
        self.days_asked.append(day)
        return {"totalSteps": 9000, "restingHeartRate": 52, "bodyBatteryHighestValue": 70, "averageStressLevel": 28}

    def get_sleep_data(self, day):  # type: ignore[no-untyped-def]
        weekend = date.fromisoformat(day).weekday() >= 5
        return {"dailySleepDTO": {"sleepTimeSeconds": int((8.2 if weekend else 6.1) * 3600),
                                  "sleepScores": {"overall": {"value": 74}}}}

    def get_hrv_data(self, day):  # type: ignore[no-untyped-def]
        return {"hrvSummary": {"lastNightAvg": 41}}

    def get_activities_by_date(self, start, end):  # type: ignore[no-untyped-def]
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
        return [{"startTimeLocal": f"{d.isoformat()} 06:15:00", "activityType": {"typeKey": "strength_training"},
                 "duration": 3300, "averageHR": 121, "calories": 380} for d in days if d.weekday() in (0, 2, 4)]


def test_history_window_matches_the_pattern_lookback() -> None:
    assert HISTORY_DAYS == LOOKBACK_DAYS  # the pull covers exactly what the patterns look back over


def test_sync_window_pulls_the_history_once_while_it_is_thin(db: Database) -> None:
    store = HealthStore(db)
    assert store.sync_window(TODAY, backfilled=False) == HISTORY_DAYS  # nothing on file yet
    for n in range(6):  # tonight's real state: six Garmin nights
        store.upsert_daily((TODAY - timedelta(days=n)).isoformat(), source="garmin", sleep_hours=7.0)
    for n in range(6, 40):  # the simulator's samples never count as history
        store.upsert_daily((TODAY - timedelta(days=n)).isoformat(), source="demo", sleep_hours=7.0)
    assert store.real_days((TODAY - timedelta(days=HISTORY_DAYS)).isoformat()) == 6
    assert store.sync_window(TODAY, backfilled=False) == HISTORY_DAYS
    assert store.sync_window(TODAY, backfilled=True) == 3  # once it's been pulled, back to the last 3 days
    for n in range(6, 30):
        store.upsert_daily((TODAY - timedelta(days=n)).isoformat(), source="garmin", sleep_hours=7.0)
    assert store.sync_window(TODAY, backfilled=False) == 3  # half the window or more is already here


def test_a_watch_that_stopped_syncing_says_since_when(db: Database) -> None:
    store = HealthStore(db)
    assert store.summary(TODAY)["readiness"]["reasons"] == ["no recent Garmin data"]  # nothing ever synced
    store.upsert_daily("2026-11-25", source="garmin", sleep_hours=6.4, resting_hr=62)
    out = store.summary(date(2026, 11, 27))  # after midnight, with nothing for the 26th or 27th
    assert out["latest"] is None and out["last_data"] == "2026-11-25"
    assert out["readiness"]["reasons"] == ["the newest numbers from your watch are from Wednesday, Nov 25"]
    assert store.summary(date(2026, 11, 26))["last_data"] == "2026-11-25"  # yesterday's row still counts


async def test_first_round_pulls_six_weeks_and_finds_patterns(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        garmin = FakeGarmin()
        first = await basil._garmin_round(garmin)
        assert first["window"] == HISTORY_DAYS and first["days"] == HISTORY_DAYS
        assert len(garmin.days_asked) == HISTORY_DAYS and garmin.days_asked[-1] == "2026-10-16"
        assert first["workouts"] == 18  # Mon/Wed/Fri over six weeks
        marker = json.loads(basil.db.get_setting("garmin.backfilled", "") or "{}")
        assert marker["window"] == HISTORY_DAYS and marker["days"] == HISTORY_DAYS
        noticed = {i["key"]: i for i in basil.insights.list()}
        # real patterns straight away, each still only a guess until the user says yes
        assert {"sleep:weekend_gap", "sleep:often_short", "training:window"} <= set(noticed)
        assert all(i["status"] == "proposed" for i in noticed.values())
        assert "6.1 h on weeknights and 8.2 h on weekends" in noticed["sleep:weekend_gap"]["text"]

        again = FakeGarmin()
        second = await basil._garmin_round(again)
        assert second["window"] == 3 and len(again.days_asked) == 3  # the long pull happens once
        assert json.loads(basil.db.get_setting("garmin.last_sync", "") or "{}")["ok"] is True
    finally:
        await basil.stop()


async def test_an_empty_pull_tries_the_history_again_next_round(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    class Down(FakeGarmin):
        def get_stats(self, day):  # type: ignore[no-untyped-def]
            raise RuntimeError("Garmin is down")

        def get_sleep_data(self, day):  # type: ignore[no-untyped-def]
            raise RuntimeError("Garmin is down")

        def get_hrv_data(self, day):  # type: ignore[no-untyped-def]
            raise RuntimeError("Garmin is down")

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        out = await basil._garmin_round(Down())
        assert out["window"] == HISTORY_DAYS and out["days"] == 0
        assert not basil.db.get_setting("garmin.backfilled", "")  # nothing landed, so it isn't marked done
        assert (await basil._garmin_round(FakeGarmin()))["window"] == HISTORY_DAYS
    finally:
        await basil.stop()
