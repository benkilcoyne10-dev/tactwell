"""Energy map: best hours for deep work and training from real history only."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.cos.energymap import EnergyMap

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=ZoneInfo("America/Chicago"))


class Clock:
    def now(self) -> datetime:
        return NOW


class Window:
    def __init__(self, weights: dict[int, float]) -> None:
        self.w = weights

    def weights(self, now: datetime) -> dict[int, float]:
        return self.w


def _workout(db, day: str, start: str, source: str = "garmin") -> None:
    db.execute("INSERT INTO workouts(date, start, kind, source) VALUES(?,?,?,?)", (day, start, "Run", source))


def test_names_the_stretch_each_kind_of_work_actually_happens(db) -> None:
    for i, start in enumerate(["16:12", "15:00", "17:30", "16:45", "15:20", "07:00"]):
        _workout(db, f"2026-12-0{i + 1}", start)
    got = EnergyMap(db, Clock(), Window({9: 4.0, 10: 3.0, 20: 1.0})).map()
    assert got["training"]["hours"] == "3 PM–6 PM"
    assert got["training"]["why"] == "5 of 6 workouts started then, last 90 days"
    assert got["deep_work"]["hours"] == "8 AM–11 AM" and got["deep_work"]["why"].startswith("88% of")
    assert got["people"]["hours"] is None
    assert got["say"].startswith("Deep work: 8 AM–11 AM, ")
    planner = EnergyMap(db, Clock(), Window({}))
    assert planner.stretch("training") == (15, "3 PM–6 PM") and planner.stretch("deep") is None


def test_thin_demo_and_old_history_name_nothing(db) -> None:
    for i in range(6):
        _workout(db, f"2026-12-0{i + 1}", "16:00", source="simulator")  # never counts
    _workout(db, "2026-05-01", "16:00")                                  # older than 90 days
    _workout(db, "2026-12-09", "16:00")
    got = EnergyMap(db, Clock(), Window({9: 2.0})).map()
    assert got["deep_work"]["hours"] is None and got["training"]["hours"] is None
    assert got["training"]["why"] == "1 timed workout in 90 days; 5 are needed"


def test_answers_only_when_asked(db) -> None:
    e = EnergyMap(db, Clock(), Window({}))
    for q in ("Basil, energy map", "when am I at my best?", "What are my best hours?"):
        assert str(e.answer(q)).startswith("Deep work:")
    assert e.answer("when is my best focus window") is None
    assert e.answer("what's the weather") is None
