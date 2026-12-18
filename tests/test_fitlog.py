"""Workouts in the user's own words: the line reader, where each kind is saved, undo, and the training report."""
from __future__ import annotations

import itertools
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.cos import lifts as lifts_module
from basil.cos.lifts import LiftLog
from basil.integrations import fitlog
from basil.integrations.fitlog import (CANT_READ, NO_CALL, WorkoutLog, clock as clock_text, day_call, describe,
                                       due_now, lifts_text, pace, parse_workout, register_fitness_tools,
                                       spell_to_digits, spoken)
from basil.integrations.health import HealthStore, seed_demo_health
from basil.keep import Keep
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.briefing import BriefingService

TODAY, YESTERDAY = "2026-11-26", "2026-11-25"  # the clock fixture is frozen on Nov 26, 10:00


@pytest.fixture
def log(db, clock, monkeypatch):  # type: ignore[no-untyped-def]
    """A workout log on an empty database. Each save gets a later timestamp, so "the newest" is never a tie."""
    ticks = itertools.count(1_800_000_000)
    stamp = SimpleNamespace(time=lambda: float(next(ticks)))
    monkeypatch.setattr(lifts_module, "time", stamp)
    monkeypatch.setattr(fitlog, "time", stamp)
    return WorkoutLog(db, clock, LiftLog(db, clock), HealthStore(db))


def sets(db: Any) -> list[tuple[Any, ...]]:
    return [(r["exercise"], r["weight"], r["reps"]) for r in db.query("SELECT * FROM lift_sets ORDER BY id")]


# ------------------------------------------------------------------ the line reader
@pytest.mark.parametrize("text, want", [
    ("three sets of ten", "3 sets of 10"),
    ("twenty five push-ups", "25 push-ups"),
    ("twenty-five", "25"),
    ("ninety seconds", "90 seconds"),
    ("one-arm row", "one-arm row"),  # a name, not a count
    ("two hand swing", "two hand swing"),
    ("nobody is done", "nobody is done"),  # "one" inside a word stays
])
def test_spelled_numbers_become_digits(text: str, want: str) -> None:
    assert spell_to_digits(text) == want


@pytest.mark.parametrize("text, exercise, n, reps, weight", [
    ("three sets of ten bench at 185", "bench", 3, 10, 185.0),
    ("Bench 3x10 @ 185", "bench", 3, 10, 185.0),
    ("bench 3x10 at 185 lbs.", "bench", 3, 10, 185.0),
    ("squat 225 for 5", "squat", 1, 5, 225.0),
    ("bench 185 for 3 sets of 5", "bench", 3, 5, 185.0),
    ("Bench press 185 lbs for 3 sets of 5", "bench press", 3, 5, 185.0),
    ("deadlift 315x5x3", "deadlift", 3, 5, 315.0),
    ("5 reps of deadlift at 225", "deadlift", 1, 5, 225.0),
    ("bench 5 reps 3 sets at 135", "bench", 3, 5, 135.0),
    ("3 sets of 10 reps of squats at 135", "squats", 3, 10, 135.0),
    ("did 3 sets of 12 curls with 30 pounds", "curls", 3, 12, 30.0),
    ("bench press 3 sets of 8 reps with 100 kg", "bench press", 3, 8, 220.5),
    ("curls 3x12 with 15 kg", "curls", 3, 12, 33.1),
    ("one arm row three sets of eight at fifty", "one arm row", 3, 8, 50.0),
    ("barbell row 3x8 at 135", "barbell row", 3, 8, 135.0),  # "row" is a lift here, not a rowing session
    ("push-ups 3x15", "push-ups", 3, 15, 0.0),
    ("12 pull-ups at bodyweight", "pull-ups", 1, 12, 0.0),
    ("I did twenty push-ups", "push-ups", 1, 20, 0.0),
    ("Basil, log twenty five push-ups", "push-ups", 1, 25, 0.0),
    ("pull-ups, 10", "pull-ups", 1, 10, 0.0),
    ("ten burpees", "burpees", 1, 10, 0.0),
])
def test_lifting_lines(text: str, exercise: str, n: int, reps: int, weight: float) -> None:
    entry = parse_workout(text)
    assert entry is not None and entry["kind"] == "strength"
    assert (entry["exercise"], entry["sets"], entry["reps"], entry["weight_lb"]) == (exercise, n, reps, weight)
    assert entry["distance_m"] is None and entry["duration_s"] is None and entry["raw"] == text


@pytest.mark.parametrize("text, exercise, metres, seconds", [
    ("ran 5k in 28 minutes", "run", 5000.0, 1680.0),
    ("ran 5k in 28 minutes and 30 seconds", "run", 5000.0, 1710.0),
    ("ran 5k in 28m", "run", 5000.0, 1680.0),  # after "in", m is minutes
    ("I ran 3.1 miles in 27:45 this morning", "run", 4989.0, 1665.0),
    ("ran three miles", "run", 4828.0, None),
    ("ran a mile in 7:30", "run", 1609.3, 450.0),
    ("ran half a mile", "run", 804.7, None),
    ("jogged 10k", "run", 10000.0, None),
    ("ran 5 kilometers", "run", 5000.0, None),
    ("ran 28 minutes", "run", None, 1680.0),
    ("ran an hour", "run", None, 3600.0),
    ("walked for 45 minutes", "walk", None, 2700.0),
    ("hiked 6 miles", "hike", 9656.1, None),
    ("cycled 20 km in 1 hour 5 minutes", "ride", 20000.0, 3900.0),
    ("rowed 2000 m in 7:45", "row", 2000.0, 465.0),
    ("swam 400 yards in 8 minutes", "swim", 365.8, 480.0),
    ("ran 13.1 miles in 1:52:30", "run", 21082.4, 6750.0),
])
def test_cardio_lines(text: str, exercise: str, metres: float | None, seconds: float | None) -> None:
    entry = parse_workout(text)
    assert entry is not None and (entry["kind"], entry["exercise"]) == ("cardio", exercise)
    assert entry["distance_m"] == metres and entry["duration_s"] == seconds
    assert entry["reps"] is None and entry["weight_lb"] is None


@pytest.mark.parametrize("text, exercise, seconds", [
    ("plank 90 seconds", "plank", 90.0),
    ("90 second plank", "plank", 90.0),
    ("plank for a minute", "plank", 60.0),
    ("wall sit for 2 minutes", "wall sit", 120.0),
    ("dead hang 45s", "dead hang", 45.0),
    ("side plank 45 seconds each side", "side plank", 45.0),
    ("held a plank for one minute and thirty seconds", "plank", 90.0),
])
def test_timed_holds(text: str, exercise: str, seconds: float) -> None:
    entry = parse_workout(text)
    assert entry is not None and (entry["kind"], entry["exercise"], entry["duration_s"]) == ("hold", exercise, seconds)
    assert entry["distance_m"] is None


@pytest.mark.parametrize("text", [
    "", "   ", "hello there", "remind me later",
    "bench 185",  # a weight with no reps
    "ran 5",  # no unit
    "ran 5k 28",  # a number left over
    "plank 3x60 seconds",  # sets of a hold: asked, not guessed
    "bench 3x10 at 185 for 2 minutes",
    "200 curls",  # a bare count is only read for moves counted that way
    "90 seconds",  # a time with no exercise
    "5 reps at 225",  # no exercise
])
def test_lines_it_will_not_guess(text: str) -> None:
    assert parse_workout(text) is None


# ------------------------------------------------------------------ the words back
def test_describe_each_kind() -> None:
    assert describe(parse_workout("three sets of ten bench at 185")) == "bench 3x10 @ 185 lb"  # type: ignore[arg-type]
    assert describe(parse_workout("squat 225 for 5")) == "squat 5 reps @ 225 lb"  # type: ignore[arg-type]
    assert describe(parse_workout("12 pull-ups at bodyweight")) == "pull-ups 12 reps"  # type: ignore[arg-type]
    assert describe(parse_workout("ran 5k in 28 minutes")) == "run 5 km in 28:00 (5:36/km)"  # type: ignore[arg-type]
    assert describe(parse_workout("ran three miles")) == "run 3 mi"  # type: ignore[arg-type]
    assert describe(parse_workout("walked for 45 minutes")) == "walk 45:00"  # type: ignore[arg-type]
    assert describe(parse_workout("swam 400 yards in 8 minutes")) == "swim 400 yd in 8:00"  # type: ignore[arg-type]
    assert describe(parse_workout("plank 90 seconds")) == "plank 90 s"  # type: ignore[arg-type]
    # a stored row has metres and no "said": kilometres from 1 km up
    assert describe({"kind": "cardio", "exercise": "run", "distance_m": 4828.0, "duration_s": None}) == "run 4.828 km"
    assert describe({"kind": "cardio", "exercise": "row", "distance_m": 500.0, "duration_s": 100.0}) == "row 500 m in 100 s"


def test_clock_and_pace() -> None:
    assert [clock_text(s) for s in (45, 119, 120, 1680, 5400)] == ["45 s", "119 s", "2:00", "28:00", "1:30:00"]
    assert pace(5000, 1680) == "5:36/km" and pace(50, 10) == "" and pace(5000, 0) == ""


def test_spoken_form() -> None:
    assert spoken("bench 3x10 @ 185 lb; run 5 km in 28:00 (5:36/km); plank 90 s") == \
        "bench 3 sets of 10 at 185 pounds; run 5 km in 28:00 (5:36 per kilometer); plank 90 seconds"
    assert spoken("squat 4 sets, top 225×5") == "squat 4 sets, top 225 pounds for 5"


def test_lifts_text_groups_by_exercise() -> None:
    same = [{"exercise": "bench", "weight": 185.0, "reps": 10}] * 3
    mixed = [{"exercise": "squat", "weight": 205.0, "reps": 5}, {"exercise": "squat", "weight": 225.0, "reps": 5}]
    assert lifts_text(same + mixed) == ["bench 3x10 @ 185 lb", "squat 2 sets, top 225×5"]
    assert lifts_text([{"exercise": "pull-ups", "weight": 0, "reps": 12}]) == ["pull-ups 12 reps"]


# ------------------------------------------------------------------ saving
def test_a_lifting_line_goes_into_the_lift_log(log: WorkoutLog, db: Any) -> None:
    out = log.log("three sets of ten bench at 185")
    assert out["logged"] is True and out["say"] == "Logged: bench 3x10 @ 185 lb." and out["date"] == TODAY
    assert sets(db) == [("bench", 185.0, 10)] * 3
    assert db.query("SELECT * FROM logged_workouts") == [] and db.query("SELECT * FROM workouts") == []
    assert log.lifts.glance()["exercise"] == "bench"  # the gym glance and progression see it


def test_a_run_is_saved_and_shows_on_the_health_card(log: WorkoutLog, db: Any) -> None:
    out = log.log("ran 5k in 28 minutes")
    assert out["say"] == "Logged: run 5 km in 28:00 (5:36/km)." and out["distance_m"] == 5000.0
    row = db.one("SELECT * FROM logged_workouts")
    assert (row["date"], row["start"], row["kind"], row["exercise"]) == (TODAY, "10:00", "cardio", "run")
    assert (row["distance_m"], row["duration_s"], row["raw"]) == (5000.0, 1680.0, "ran 5k in 28 minutes")
    card = db.one("SELECT * FROM workouts")
    assert (card["date"], card["start"], card["kind"], card["duration_min"], card["source"]) == \
        (TODAY, "10:00", "Running", 28.0, "logged")
    assert sets(db) == []
    assert [w["kind"] for w in log.health.summary(date(2026, 11, 26))["workouts_7d"]] == ["Running"]


def test_a_hold_is_saved_without_a_health_card_row(log: WorkoutLog, db: Any) -> None:
    assert log.log("plank 90 seconds")["say"] == "Logged: plank 90 s."
    row = db.one("SELECT * FROM logged_workouts")
    assert (row["kind"], row["exercise"], row["duration_s"], row["distance_m"]) == ("hold", "plank", 90.0, None)
    assert db.query("SELECT * FROM workouts") == [] and sets(db) == []


def test_a_line_it_cannot_read_saves_nothing(log: WorkoutLog, db: Any) -> None:
    out = log.log("  bench   185 ")  # said back as heard: a miss is never silent
    assert out == {"logged": False, "heard": "bench 185", "say": 'I heard "bench 185" and couldn\'t read a workout in '
                                                                 f"it, so nothing was logged. {CANT_READ}"}
    assert sets(db) == [] and db.query("SELECT * FROM logged_workouts") == []


@pytest.mark.parametrize("text, why", [
    ("bench 40 sets of 10 at 135", "sets must be"),
    ("squat 3x5 at 9999", "weight must be"),
    ("3 sets of 500 reps of squats", "reps must be"),
])
def test_a_misheard_number_is_refused_whole(log: WorkoutLog, db: Any, text: str, why: str) -> None:
    out = log.log(text)
    assert out["logged"] is False and why in out["say"] and sets(db) == []
    assert out["heard"] == text and out["say"].startswith(f'I heard "{text}". Not logged: ')


def test_a_watch_row_for_that_minute_is_left_alone(log: WorkoutLog, db: Any) -> None:
    db.execute("INSERT INTO workouts(date, start, kind, duration_min, avg_hr, source) VALUES(?,?,?,?,?,?)",
               (TODAY, "10:00", "Running", 31.0, 150, "garmin"))
    assert log.log("ran 5k in 28 minutes")["logged"] is True
    rows = db.query("SELECT * FROM workouts")
    assert len(rows) == 1 and (rows[0]["source"], rows[0]["duration_min"], rows[0]["avg_hr"]) == ("garmin", 31.0, 150)


def test_without_a_lift_log_a_set_says_so(db: Any, clock: Any) -> None:
    alone = WorkoutLog(db, clock)
    out = alone.log("bench 3x10 at 185")
    assert out["logged"] is False and "lift log" in out["say"]
    assert alone.log("ran 5k")["logged"] is True  # a run doesn't need it
    assert alone.day_lines(TODAY) == ["run 5 km"] and alone.undo_last()["say"] == "Removed: run 5 km."
    # no health store, calendar or deadlines either
    assert alone.training_summary()["missing"] == ["training", "sleep", "HRV", "resting HR", "calendar", "deadlines"]


# ------------------------------------------------------------------ undo
def test_undo_takes_back_the_newest_line(log: WorkoutLog, db: Any) -> None:
    assert log.undo_last() == {"removed": False, "say": "Nothing logged today to take back."}
    log.log("ran 5k in 28 minutes")
    log.log("bench 2x5 at 185")
    assert log.undo_last()["say"] == "Removed one set: bench 185×5."
    assert sets(db) == [("bench", 185.0, 5)]
    assert log.undo_last()["say"] == "Removed one set: bench 185×5."
    out = log.undo_last()  # the run is the newest left
    assert out == {"removed": True, "say": "Removed: run 5 km in 28:00 (5:36/km)."}
    assert db.query("SELECT * FROM logged_workouts") == [] and db.query("SELECT * FROM workouts") == []
    assert log.undo_last()["removed"] is False


def test_undo_of_a_run_logged_after_a_set(log: WorkoutLog, db: Any) -> None:
    log.log("bench 3x10 at 185")
    log.log("plank 90 seconds")
    assert log.undo_last()["say"] == "Removed: plank 90 s." and len(sets(db)) == 3


def test_undo_leaves_other_days_the_watch_and_a_shared_row(log: WorkoutLog, db: Any, clock: Any) -> None:
    log.log("ran 5k")
    log.log("ran 3 miles")  # the same minute: one Health card row for both
    assert len(db.query("SELECT * FROM workouts")) == 1
    log.undo_last()
    assert len(db.query("SELECT * FROM workouts")) == 1 and len(db.query("SELECT * FROM logged_workouts")) == 1
    clock.freeze(datetime(2026, 11, 27, 9, 0, tzinfo=ZoneInfo("America/Chicago")))
    assert log.undo_last()["removed"] is False  # yesterday's run stays
    db.execute("INSERT INTO lift_sets(day, exercise, weight, reps, created_at, garmin_activity_id, set_order) "
               "VALUES('2026-11-27', 'bench', 185, 5, 1900000000, 77, 1)")
    assert log.undo_last()["removed"] is False  # a set the watch recorded isn't his typo


# ------------------------------------------------------------------ one day, and the report
def test_day_lines_say_each_workout_once(log: WorkoutLog, db: Any) -> None:
    log.log("bench 3x10 at 185")
    log.log("ran 5k in 28 minutes")
    log.log("plank 90 seconds")
    db.execute("INSERT INTO lift_sets(day, exercise, weight, reps, created_at) VALUES(?, 'unlabeled', 0, 8, 1)", (TODAY,))
    for start, kind, minutes, source in (("06:15", "Strength Training", 55, "garmin"), ("17:30", "Running", 29, "garmin"),
                                         ("12:00", "Yoga", 20.4, "garmin"), ("13:00", "Walking", None, "garmin"),
                                         ("14:00", "Cycling", 40, "demo")):
        db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
                   (TODAY, start, kind, minutes, source))
    # the watch's strength session and run are the sets and the run he logged; the sample ride is nobody's
    assert log.day_lines(TODAY) == ["bench 3x10 @ 185 lb", "run 5 km in 28:00 (5:36/km)", "plank 90 s",
                                    "Yoga 20 min", "Walking"]
    assert log.day_lines(YESTERDAY) == []


def recovery(db: Any, **today: Any) -> None:
    store = HealthStore(db)
    for offset in range(1, 8):
        store.upsert_daily(f"2026-11-{26 - offset:02d}", source="garmin", sleep_hours=7.0, hrv=60, resting_hr=52)
    if today:
        store.upsert_daily(TODAY, source="garmin", **today)


def test_training_summary_with_everything_on_file(log: WorkoutLog, db: Any, clock: Any) -> None:
    recovery(db, sleep_hours=7.4, sleep_score=80, hrv=63, resting_hr=51)
    clock.freeze(datetime(2026, 11, 25, 18, 0, tzinfo=ZoneInfo("America/Chicago")))
    log.log("bench 3x10 at 185")
    log.log("ran 5k in 28 minutes")
    clock.freeze(datetime(2026, 11, 26, 7, 30, tzinfo=ZoneInfo("America/Chicago")))
    out = log.training_summary(events=[], due=[])
    assert out["date"] == TODAY and out["missing"] == []
    assert out["yesterday"] == ["bench 3x10 @ 185 lb", "run 5 km in 28:00 (5:36/km)"] and out["today"] == []
    assert out["week"] == {"training_days": 1, "strength_volume_lb": 5550, "logged_km": 5.0}
    assert out["recovery"] == {"sleep_hours": 7.4, "hrv": 63, "resting_hr": 51, "from": TODAY,
                               "readiness": out["recovery"]["readiness"]}
    assert isinstance(out["recovery"]["readiness"], int)
    assert out["numbers"] == (
        "Yesterday: bench 3x10 @ 185 lb; run 5 km in 28:00 (5:36/km). "
        "Last 7 days: 1 training day, 5,550 lb lifted, 5 km logged. "
        f"Recovery: 7.4 h sleep, HRV 63 (7-day average 60), resting HR 51 (7-day average 52), "
        f"readiness {out['recovery']['readiness']}.")
    assert "medical advice" in out["note"]
    # the call leads, one sentence, and the numbers stay out of it
    assert out["say"] == out["call"] == (f"Readiness {out['recovery']['readiness']} after yesterday's session: room "
                                         "to train again if you want it.")
    assert out["plan"] == {"session": None, "meetings": 0, "due": []}
    for word in ("should", "recommend", "doctor", "injur", "HRV", "sleep"):  # a scheduling call, not health advice
        assert word not in out["say"]


def test_training_summary_with_nothing_on_file(log: WorkoutLog) -> None:
    out = log.training_summary()
    assert out["missing"] == ["training", "sleep", "HRV", "resting HR", "calendar", "deadlines"]
    assert out["numbers"] == "No workout logged or recorded yesterday or today. No recovery numbers from your watch yet."
    assert out["call"] is None  # nothing to go on is said, not guessed
    assert out["say"] == NO_CALL + " Not read: calendar and deadlines, so that call leaves them out."
    assert out["week"] == {"training_days": 0, "strength_volume_lb": 0, "logged_km": 0.0}
    assert out["recovery"]["readiness"] is None and out["yesterday"] == out["today"] == []


def test_training_summary_names_what_has_not_synced(log: WorkoutLog, db: Any) -> None:
    HealthStore(db).upsert_daily(TODAY, source="garmin", steps=900, resting_hr=55)  # a steps-and-HR sync, no night yet
    db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?,?,?,?,?)",
               (TODAY, "06:15", "Strength Training", 55, "garmin"))
    out = log.training_summary(events=[], due=None)
    assert out["missing"] == ["sleep", "HRV", "deadlines"] and out["today"] == ["Strength Training 55 min"]
    assert out["numbers"] == ("Today: Strength Training 55 min. Last 7 days: 1 training day. "
                              "Recovery: resting HR 55. Not synced yet: sleep, HRV.")
    assert out["say"] == "Training is done for today. Not read: deadlines, so that call leaves it out."


def test_training_summary_says_which_night_the_sleep_is_from(log: WorkoutLog, db: Any) -> None:
    recovery(db)  # the watch hasn't synced today: the newest night is yesterday's row
    out = log.training_summary()
    assert out["recovery"]["from"] == YESTERDAY and "7.0 h sleep the night before last" in out["numbers"]
    assert out["missing"] == ["training", "calendar", "deadlines"]
    assert out["recovery"]["readiness"] is not None and out["call"] is None  # yesterday's score makes no call today


def test_training_summary_never_reports_sample_data(log: WorkoutLog, db: Any) -> None:
    seed_demo_health(HealthStore(db), date(2026, 11, 26))
    out = log.training_summary()
    assert out["missing"][:4] == ["training", "sleep", "HRV", "resting HR"] and out["week"]["training_days"] == 0
    assert out["recovery"]["sleep_hours"] is None and "Strength" not in out["numbers"] and out["call"] is None


def test_training_summary_for_another_day(log: WorkoutLog) -> None:
    log.log("plank 90 seconds")
    other = log.training_summary(date(2026, 11, 27))
    assert other["yesterday"] == ["plank 90 s"] and other["call"] is None and other["say"] == other["numbers"]
    assert "calendar" not in other["missing"]  # only today has a call to make
    assert log.training_summary(date(2026, 12, 20))["week"]["training_days"] == 0


# ------------------------------------------------------------------ the call for the day
LEGS = {"title": "Legs", "when": "5 PM", "intensity": "heavy"}
YOGA = {"title": "Yoga", "when": "7 AM", "intensity": "light"}


@pytest.mark.parametrize("score, today, yesterday, since, session, meetings, due, want", [
    (None, False, False, None, None, 0, [], ""),
    (None, False, False, None, LEGS, 2, [], "No recovery numbers from the watch this morning, so Legs at 5 PM stands "
                                            "as planned."),
    (80, True, False, None, None, 3, ["Tax form"], "Training is done for today. What's left: 3 meetings and Tax form "
                                                   "due."),
    (80, True, False, None, LEGS, 0, [], "Training is done for today."),
    (48, False, False, None, LEGS, 5, ["A", "B"], "Readiness 48 with 5 meetings and 2 things due: make Legs at 5 PM "
                                                  "the lighter version and spend the effort on the work."),
    (48, False, False, None, LEGS, 0, [], "Readiness 48: make Legs at 5 PM the lighter version."),
    (48, False, False, None, YOGA, 1, [], "Readiness 48: Yoga at 7 AM is light enough to keep."),
    (48, False, False, None, None, 4, [], "Readiness 48 with 4 meetings: leave the hard session for another day and "
                                          "spend today on the work."),
    (48, False, False, None, None, 0, [], "Readiness 48 and a clear calendar: an easy session at most."),
    (48, False, False, None, None, 2, [], "Readiness 48 and 2 meetings: an easy session at most."),
    (48, False, False, None, None, None, None, "Readiness 48: an easy session at most."),
    (82, False, False, None, LEGS, 1, [], "Readiness 82: Legs at 5 PM goes ahead as planned."),
    (82, False, False, None, LEGS, 6, [], "Readiness 82: Legs at 5 PM goes ahead as planned. Guard the slot: "
                                          "6 meetings around it."),
    (82, False, False, None, None, 1, ["Tax form"], "Readiness 82, but 1 meeting and Tax form due: a short session is "
                                                    "what fits today."),
    (82, False, False, 4, None, 0, [], "Readiness 82 and 4 days since the last session: today is the day."),
    (82, False, True, 1, None, 0, [], "Readiness 82 after yesterday's session: room to train again if you want it."),
    (82, False, False, None, None, 0, [], "Readiness 82 and a clear calendar: a good day for the full session."),
    (82, False, False, None, None, None, None, "Readiness 82: a good day for the full session."),
])
def test_day_call(score: Any, today: bool, yesterday: bool, since: Any, session: Any, meetings: Any, due: Any,
                  want: str) -> None:
    assert day_call(score, today, yesterday, since, session, meetings, due) == want


def test_due_now_is_what_he_owes_today_or_earlier() -> None:
    board = SimpleNamespace(list=lambda: [{"title": "Tax form", "due": TODAY}, {"title": "Later", "due": "2026-12-01"},
                                          {"title": "No date", "due": ""}, {"title": "Odd", "due": "soon"}])
    loops = SimpleNamespace(list=lambda: [
        {"what": "Send the invoice", "direction": "i_owe", "due": "2026-11-20T17:00"},
        {"what": "Their reply", "direction": "owed_to_me", "due": "2026-11-20"}])
    today = date(2026, 11, 26)
    assert due_now(board, loops, today) == ["Tax form", "Send the invoice"]
    assert due_now(board, None, today) == ["Tax form"] and due_now(None, loops, today) == ["Send the invoice"]
    assert due_now(None, None, today) is None  # not read is not the same as nothing due


def at(hour: int, title: str, **more: Any) -> dict[str, Any]:
    return {"id": title, "title": title, "start": f"{TODAY}T{hour:02d}:00:00-06:00",
            "end": f"{TODAY}T{hour + 1:02d}:00:00-06:00", **more}


DAY = [at(8, "Early call"), at(11, "Standup"), at(14, "Training with Alex"), at(17, "Legs"),
       {"title": "Rent due", "start": TODAY, "end": "2026-11-27", "all_day": True}]


def test_the_call_weighs_a_low_night_against_the_calendar_and_what_is_due(log: WorkoutLog, db: Any) -> None:
    recovery(db, sleep_hours=4.5, sleep_score=40, hrv=40, resting_hr=62)
    log.is_client = lambda e: "Alex" in e["title"]  # a client's session is work
    out = log.training_summary(events=DAY, due=["Tax form"])
    score = out["recovery"]["readiness"]
    assert score < 60 and out["missing"] == ["training"]
    # 8 AM is over, the all-day note isn't a meeting, Alex's session is one
    assert out["plan"] == {"session": LEGS, "meetings": 2, "due": ["Tax form"]}
    assert out["say"] == out["call"] == (f"Readiness {score} with 2 meetings and Tax form due: make Legs at 5 PM the "
                                         "lighter version and spend the effort on the work.")
    log.is_client = None  # nobody to say whose session it is: the next one on the calendar is taken as his
    assert log.training_summary(events=DAY, due=[])["plan"]["session"]["title"] == "Training with Alex"


def test_the_call_on_a_good_night_with_days_off(log: WorkoutLog, db: Any, clock: Any) -> None:
    recovery(db, sleep_hours=8.0, sleep_score=88, hrv=66, resting_hr=50)
    clock.freeze(datetime(2026, 11, 22, 18, 0, tzinfo=ZoneInfo("America/Chicago")))
    log.log("ran 5k in 28 minutes")
    clock.freeze(datetime(2026, 11, 26, 7, 30, tzinfo=ZoneInfo("America/Chicago")))
    out = log.training_summary(events=[], due=[])
    assert out["say"] == f"Readiness {out['recovery']['readiness']} and 4 days since the last session: today is the day."


# ------------------------------------------------------------------ the tools
async def test_tools_log_undo_and_report(log: WorkoutLog, db: Any) -> None:
    registry = ToolRegistry()
    register_fitness_tools(registry, log)
    assert {"log_workout", "undo_workout", "training_summary"} <= set(registry.names())
    voice = ToolContext(source="voice")
    out = (await registry.execute("log_workout", {"text": "three sets of ten bench at 185"}, voice)).data
    assert out["say"] == "Logged: bench 3x10 @ 185 lb." and len(sets(db)) == 3
    assert out["heard"] == "three sets of ten bench at 185"
    assert (await registry.execute("log_workout", {"text": "bench 185"}, voice)).data["logged"] is False
    report = (await registry.execute("training_summary", {}, ToolContext(source="scheduler"))).data
    assert report["today"] == ["bench 3x10 @ 185 lb"]
    assert (await registry.execute("training_summary", {"date": YESTERDAY}, voice)).data["today"] == []
    assert (await registry.execute("undo_workout", {}, voice)).data["removed"] is True and len(sets(db)) == 2


class Calendar:
    def __init__(self, events: Any, name: str = "google") -> None:
        self.payload, self.name = events, name

    async def events(self, start: Any, end: Any) -> Any:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload

    async def emails(self, **kw: Any) -> Any:
        return []


async def test_the_summary_tool_reads_the_calendar_and_what_is_due(log: WorkoutLog, db: Any) -> None:
    recovery(db, sleep_hours=4.5, sleep_score=40, hrv=40, resting_hr=62)
    board = SimpleNamespace(list=lambda: [{"title": "Tax form", "due": TODAY}])

    async def ask(google: Any, args: dict[str, Any] | None = None) -> dict[str, Any]:
        registry = ToolRegistry()
        register_fitness_tools(registry, log, google, board, None)
        return (await registry.execute("training_summary", args or {}, ToolContext(source="voice"))).data

    out = await ask(Calendar([at(17, "Legs")]))
    assert out["plan"] == {"session": LEGS, "meetings": 0, "due": ["Tax form"]} and out["missing"] == ["training"]
    assert out["say"].endswith("Tax form due: make Legs at 5 PM the lighter version and spend the effort on the work.")
    for google in (Calendar(RuntimeError("offline")), Calendar([at(17, "Legs")], name="fixture"), None):
        out = await ask(google)  # a calendar that fails, the simulator's, or none: said, never guessed
        assert out["plan"]["session"] is None and "calendar" in out["missing"]
        assert out["say"].endswith(" Not read: calendar, so that call leaves it out.")
    assert (await ask(Calendar([at(17, "Legs")]), {"date": YESTERDAY}))["call"] is None


@pytest.mark.parametrize("source", ["autonomous", "scheduler", "skill", "email"])
async def test_only_the_user_logs_or_takes_back_their_training(log: WorkoutLog, db: Any, source: str) -> None:
    registry = ToolRegistry()
    register_fitness_tools(registry, log)
    log.log("ran 5k")
    ctx = ToolContext(source=source)
    assert "error" in (await registry.execute("log_workout", {"text": "bench 3x10 at 185"}, ctx)).data
    assert "error" in (await registry.execute("undo_workout", {}, ctx)).data
    assert sets(db) == [] and len(db.query("SELECT * FROM logged_workouts")) == 1


# ------------------------------------------------------------------ the morning brief, and what Basil keeps
async def test_the_brief_says_yesterdays_training(log: WorkoutLog, db: Any, bus: Any, clock: Any) -> None:
    clock.freeze(datetime(2026, 11, 25, 18, 0, tzinfo=ZoneInfo("America/Chicago")))
    log.log("bench 3x10 at 185")
    log.log("ran 5k in 28 minutes")
    clock.freeze(datetime(2026, 11, 26, 7, 30, tzinfo=ZoneInfo("America/Chicago")))
    brief = BriefingService(clock, bus, db)
    assert "training_yesterday" not in await brief.gather()  # not wired: no line
    brief.training = log
    data = await brief.gather()
    assert data["training_yesterday"] == ["bench 3x10 @ 185 lb", "run 5 km in 28:00 (5:36/km)"]
    assert ("Training yesterday: bench 3 sets of 10 at 185 pounds; run 5 km in 28:00 (5:36 per kilometer)."
            in brief.plain_text(data))


async def test_the_brief_leads_training_with_the_call(log: WorkoutLog, db: Any, bus: Any, clock: Any) -> None:
    recovery(db, sleep_hours=4.5, sleep_score=40, hrv=40, resting_hr=62)
    brief = BriefingService(clock, bus, db)
    brief.training, brief.google = log, Calendar([at(11, "Standup"), at(17, "Legs")])
    data = await brief.gather()
    assert data["training_call"].endswith(": make Legs at 5 PM the lighter version.")
    assert "Training: Readiness " in brief.plain_text(data)
    log.training_summary = None  # type: ignore[method-assign]  # a broken summary costs the line, not the brief
    assert "training_call" not in await brief.gather()


async def test_the_brief_has_no_training_line_after_a_rest_day(log: WorkoutLog, db: Any, bus: Any, clock: Any) -> None:
    log.log("plank 90 seconds")  # today, not yesterday
    brief = BriefingService(clock, bus, db)
    brief.training = log
    data = await brief.gather()
    text = brief.plain_text(data)
    assert data["training_yesterday"] == [] and "Training yesterday" not in text
    assert data["training_call"] == "Training is done for today." and "Training: Training is done for today." in text


def test_deleting_workouts_takes_the_logged_ones_too(log: WorkoutLog, db: Any, tmp_path: Any) -> None:
    log.log("ran 5k in 28 minutes")
    log.log("plank 90 seconds")
    keep = Keep(db, tmp_path / "ws", tmp_path / "test.db", now=lambda: 1_800_000_000.0)
    keep.delete("workouts", keep.arm("workouts")["token"])
    assert db.query("SELECT * FROM workouts") == [] and db.query("SELECT * FROM logged_workouts") == []
