from datetime import timedelta

from basil.cos.painlog import PainLog


def _night(db, day, hrv, sleep, source="garmin") -> None:
    db.execute("INSERT OR REPLACE INTO health_daily(date, hrv, sleep_hours, source) VALUES(?,?,?,?)",
               (day.isoformat(), hrv, sleep, source))


async def test_log_by_sentence_and_untag(db, clock) -> None:
    log = PainLog(db, clock)
    assert await log.instant("Log a sauna.", True) == ("Logged: sauna, today.", "recovery_log")
    assert (await log.instant("I did a cold plunge yesterday", True))[0] == "Logged: cold plunge, yesterday."
    assert await log.instant("log a sauna", False) is None
    assert await log.instant("turn the sauna on", True) is None
    assert log.recovery_log() == {"buttons": [["sauna", "Sauna", True], ["cold", "Cold plunge", False]], "note": ""}
    log.untag("sauna")
    assert not any(on for *_, on in log.recovery_log()["buttons"])


async def test_compares_the_night_after_once_both_sides_have_three(db, clock) -> None:
    log = PainLog(db, clock)
    today = clock.now().date()
    start = today - timedelta(days=10)
    _night(db, start - timedelta(days=5), 200, 12)  # before the first log: not a "without" night
    for i in range(3):
        log.tag("sauna", (start + timedelta(days=2 * i)).isoformat())
        _night(db, start + timedelta(days=2 * i + 1), 60, 8.0)
    for i in range(2):
        _night(db, start + timedelta(days=2 * i + 2), 50, 7.0)
    assert "Not enough yet: 3 sauna days" in (await log.instant("what does sauna do for my sleep?", True))[0]
    _night(db, start + timedelta(days=8), 200, 12, "demo")
    assert log.after("sauna") is None  # demo nights never count
    _night(db, start + timedelta(days=8), 50, 7.0)
    said = log.effect("sauna")
    assert "HRV 60 ms vs 50 (3 vs 3 nights)" in said and "sleep 8.0 h vs 7.0" in said and "not a cause" in said
    assert log.recovery_log()["note"] == log.after("sauna")
