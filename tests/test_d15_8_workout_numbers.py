"""D15-8: a workout's impossible calories or heart rate are left out, not saved (an Apple export with -1 kcal was)."""
from __future__ import annotations

from basil.db import Database
from basil.integrations.health import HealthStore

APPLE = """<?xml version="1.0" encoding="UTF-8"?>
<HealthData locale="en_US">
 <Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="30" durationUnit="min"
  totalEnergyBurned="-1" totalEnergyBurnedUnit="kcal" sourceName="Sample Watch"
  startDate="2026-03-03 17:00:00 -0600" endDate="2026-03-03 17:30:00 -0600"/>
 <Workout workoutActivityType="HKWorkoutActivityTypeCycling" duration="45" durationUnit="min"
  totalEnergyBurned="999999" totalEnergyBurnedUnit="kcal" sourceName="Sample Watch"
  startDate="2026-03-05 07:00:00 -0600" endDate="2026-03-05 07:45:00 -0600"/>
 <Workout workoutActivityType="HKWorkoutActivityTypeWalking" duration="20" durationUnit="min"
  totalEnergyBurned="90" totalEnergyBurnedUnit="kcal" sourceName="Sample Watch"
  startDate="2026-03-06 12:00:00 -0600" endDate="2026-03-06 12:20:00 -0600"/>
</HealthData>
"""

WHOOP = ("Cycle start time,Cycle timezone,Workout start time,Workout end time,Duration (min),Activity name,"
         "Activity Strain,Energy burned (cal),Average HR (bpm)\n"
         "2026-03-03 04:30:00Z,UTC-06:00,2026-03-03 23:00:00Z,2026-03-03 23:30:00Z,30,Running,12.0,-5,140\n"
         "2026-03-05 04:30:00Z,UTC-06:00,2026-03-05 13:00:00Z,2026-03-05 13:45:00Z,45,Weightlifting,12.0,250,900\n")


def _import(tmp_path, name: str, text: str) -> list[dict]:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / f"{name}.db")
    store = HealthStore(db)
    path = tmp_path / name
    path.write_text(text)
    store.import_export(store.read_file_for_preview(str(path), name))
    rows = db.query("SELECT kind, calories, avg_hr FROM workouts ORDER BY date")
    db.close()
    return rows


def test_apple_workout_calories(tmp_path) -> None:  # type: ignore[no-untyped-def]
    rows = _import(tmp_path, "export.xml", APPLE)
    assert [r["calories"] for r in rows] == [None, None, 90]  # the workouts stay, the impossible numbers don't


def test_whoop_workout_calories_and_heart_rate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    rows = _import(tmp_path, "workouts.csv", WHOOP)
    assert len(rows) == 2
    assert rows[0]["calories"] is None and rows[1]["avg_hr"] is None
    assert rows[1]["calories"] == 250 and rows[0]["avg_hr"] == 140
