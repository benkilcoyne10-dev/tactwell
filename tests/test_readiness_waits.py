"""A steps-only sync never scores the day; sleep or HRV does."""
from basil.integrations.health import HealthStore


def test_readiness_waits_for_sleep_or_hrv() -> None:
    store = HealthStore
    out = store.readiness({"steps": 900, "resting_hr": 55, "stress_avg": 20}, {"resting_hr": 55})
    assert out["score"] is None and "synced" in out["reasons"][0]
    assert store.readiness({"hrv": 60}, {"hrv": 60})["score"] == 70


def test_a_real_meal_named_like_a_sample_one_survives_the_sync(db) -> None:  # type: ignore[no-untyped-def]
    from basil.integrations.health import HealthStore

    store = HealthStore(db)
    store.db.execute("INSERT INTO food_log(date, time, item) VALUES('2026-11-30','12:00','Chicken rice bowl')")
    store.clear_demo()
    assert db.one("SELECT COUNT(*) AS n FROM food_log")["n"] == 1
