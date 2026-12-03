"""Body trend: weigh-ins become 7-day averages, from Garmin or from what the user says. Mocked payloads only."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from basil.db import Database
from basil.integrations.health import GRAMS_PER_LB, HealthStore

TODAY = date(2026, 11, 30)


@pytest.fixture
def store(tmp_path):
    return HealthStore(Database(tmp_path / "t.db"))


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


def test_nothing_on_file_says_nothing(store):
    assert store.body_trend(TODAY) is None
    assert store.summary(TODAY)["body"] is None


def test_weekly_averages_and_change(store):
    for days, pounds in ((0, 186), (3, 184), (7, 188), (13, 190), (14, 200)):
        store.add_weigh_in(ago(days), pounds)
    trend = store.body_trend(TODAY)
    assert [w["weight_lb"] for w in trend["weeks"][-3:]] == [200.0, 189.0, 185.0]
    assert trend["change"]["weight_lb"] == -4.0
    assert trend["say"] == ("Weight averaged 185.0 lb from Nov 24 to Nov 30 (2 weigh-ins), "
                            "down 4.0 lb from the week before.")
    assert trend["when"] == "Nov 24 to Nov 30 · weigh-ins: 2"
    assert (trend["chip"], trend["tiles"]) == ("▼ 4.0 lb vs the week before", [])


def test_a_gap_stays_a_gap_and_the_comparison_names_its_week(store):
    store.add_weigh_in(ago(0), 185)
    store.add_weigh_in(ago(21), 185)
    trend = store.body_trend(TODAY)
    assert trend["weeks"][-2] == {"start": ago(13), "end": ago(7), "weigh_ins": 0,
                                  "weight_lb": None, "fat_pct": None, "muscle_lb": None}
    assert trend["say"].endswith("(1 weigh-in), level with Nov 3 to Nov 9.")


def test_garmin_grams_several_a_day_and_bad_rows(store):
    grams = 185 * GRAMS_PER_LB
    count = store.import_body({"dateWeightList": [
        {"calendarDate": ago(1), "weight": grams - GRAMS_PER_LB, "bodyFat": 18.0, "muscleMass": 90 * GRAMS_PER_LB},
        {"calendarDate": ago(1), "weight": grams + GRAMS_PER_LB, "bodyFat": None},
        {"calendarDate": ago(2), "weight": 5.0},  # nonsense: skipped, the rest still lands
        {"calendarDate": ago(3), "weight": None},
    ]})
    assert count == 1
    latest = store.body_trend(TODAY)["latest"]
    assert (latest["weight_lb"], latest["fat_pct"], latest["muscle_lb"]) == (185.0, 18.0, 90.0)
    assert store.body_trend(TODAY)["tiles"] == [["Body fat", "18.0%", ""], ["Muscle", "90.0 lb", ""]]
    assert store.import_body(None) == 0 and store.import_body({"dateWeightList": None}) == 0


def test_a_spoken_weight_keeps_the_scales_body_fat(store):
    store.add_weigh_in(ago(0), 186, fat_pct=18.5, source="garmin")
    store.add_weigh_in(ago(0), 185)
    latest = store.body_trend(TODAY)["latest"]
    assert (latest["weight_lb"], latest["fat_pct"]) == (185.0, 18.5)


@pytest.mark.parametrize("day, pounds, fat", [(None, 20, None), (None, 900, None), (None, 185, 95), ("monday", 185, None)])
def test_implausible_weigh_ins_are_refused(store, day, pounds, fat):
    with pytest.raises(ValueError):
        store.add_weigh_in(day or ago(0), pounds, fat)
    assert store.body_trend(TODAY) is None


class Client:
    def __init__(self, body=None, error=None):
        self.body, self.error, self.asked = body, error, []

    def get_stats(self, day):
        return {}

    def get_sleep_data(self, day):
        return {}

    def get_hrv_data(self, day):
        return {}

    def get_activities_by_date(self, start, end):
        return []

    def get_body_composition(self, start, end):
        self.asked.append((start, end))
        if self.error:
            raise self.error
        return self.body


def test_the_full_pull_asks_once_for_eight_weeks_and_quick_rounds_do_not(store):
    client = Client({"dateWeightList": [{"calendarDate": ago(0), "weight": 185 * GRAMS_PER_LB}]})
    store.sync_garmin(client, 3, TODAY)
    store.sync_garmin(client, 1, TODAY, stats_only=True)
    assert client.asked == [(ago(55), ago(0))]
    assert store.body_trend(TODAY)["latest"]["weight_lb"] == 185.0


def test_a_failed_weight_call_does_not_fail_the_round_but_a_rate_limit_is_raised(store):
    assert store.sync_garmin(Client(error=RuntimeError("boom")), 1, TODAY) == {"days": 0, "workouts": 0}

    class GarminConnectTooManyRequestsError(Exception):
        pass

    with pytest.raises(GarminConnectTooManyRequestsError):
        store.sync_garmin(Client(error=GarminConnectTooManyRequestsError("429")), 1, TODAY)


def test_a_weight_owner_gave_survives_the_next_garmin_pull(db) -> None:  # type: ignore[no-untyped-def]
    from basil.integrations.health import HealthStore

    health = HealthStore(db)
    health.add_weigh_in("2026-11-30", 186.0)
    health.import_body({"dateWeightList": [{"calendarDate": "2026-11-30", "weight": 90000}]})
    assert db.one("SELECT weight_lb FROM body_log WHERE date='2026-11-30'")["weight_lb"] == 186.0
