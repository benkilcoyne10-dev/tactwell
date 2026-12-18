"""Conditional reminders: one line when the user's condition holds (with the data behind it), nothing otherwise. Tests per
condition type with mocked weather, workouts, tasks and presence; no network."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from basil.cos.conditional import ConditionalReminders, register_conditional_tools
from basil.integrations.health import HealthStore

TZ = timezone(timedelta(hours=-6))
START = datetime(2026, 12, 3, 7, 0, tzinfo=TZ)


class Clock:
    def __init__(self) -> None:
        self.t = START

    def now(self) -> datetime:
        return self.t


class Notifier:
    def __init__(self) -> None:
        self.said: list[tuple[str, str, bool]] = []

    async def notify(self, kind: str, text: str, urgent: bool = False, **kw: Any) -> dict:
        self.said.append((kind, text, urgent))
        return {}


class Bus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def publish(self, topic: str, data: dict) -> None:
        self.events.append((topic, data))


class Weather:
    def __init__(self, temp: float | None = 14, feels: float | None = 2, hours: list | None = None,
                 available: bool = True, snow_nights: list | None = None) -> None:
        self.data = {"available": available, "now": {"temp_f": temp, "feels_f": feels},
                     "hours": hours or [], "snow_nights": snow_nights or []}

    async def get(self) -> dict:
        return self.data


class Board:
    def __init__(self, tasks: list[dict]) -> None:
        self.tasks = tasks

    def list(self, state: str | None = None, include_done: bool = False) -> list[dict]:
        return self.tasks


def make(db, weather=None, health=None, board=None):  # type: ignore[no-untyped-def]
    clock, notifier, bus = Clock(), Notifier(), Bus()
    svc = ConditionalReminders(db, bus, clock, notifier, weather, health, board)
    return svc, clock, notifier, bus


def leave() -> SimpleNamespace:
    return SimpleNamespace(data={"state": "away", "previous": "home"})


def arrive() -> SimpleNamespace:
    return SimpleNamespace(data={"state": "home", "previous": "away"})


async def test_cold_when_leaving_says_the_temperature(db) -> None:  # type: ignore[no-untyped-def]
    svc, _, notifier, _ = make(db, Weather(temp=14, feels=2))
    out = svc.add("bring the snow brush", {"type": "leave"}, {"type": "below_f", "f": 20})
    assert out["summary"] == "bring the snow brush, when you leave if it's below 20°F"
    await svc.on_presence(arrive())  # arriving isn't leaving
    assert notifier.said == []
    await svc.on_presence(leave())
    assert notifier.said == [("reminder", "Reminder: bring the snow brush. It's 14°F out, feels like 2.", True)]
    assert svc.items() == []  # one-shot


async def test_warm_enough_stays_quiet_and_logs_why(db) -> None:  # type: ignore[no-untyped-def]
    svc, _, notifier, bus = make(db, Weather(temp=31, feels=29))
    svc.add("bring the snow brush", {"type": "leave"}, {"type": "below_f", "f": 20})
    await svc.on_presence(leave())
    assert notifier.said == [] and bus.events[-1][0] == "conditional.skipped"
    assert svc.history()[0]["fired"] is False and svc.history()[0]["why"] == "It's 31°F out"
    assert svc.items() == []


async def test_above_rain_and_snow(db) -> None:  # type: ignore[no-untyped-def]
    hours = [{"time": "2026-12-03T08:00", "precip_pct": 20, "label": "Cloudy"},
             {"time": "2026-12-03T09:00", "precip_pct": 70, "label": "Rain"}]
    svc, _, _, _ = make(db, Weather(temp=48, feels=48, hours=hours))
    assert await svc.evaluate({"type": "above_f", "f": 40}) == (True, "It's 48°F out")
    assert await svc.evaluate({"type": "rain"}) == (True, "70% chance of rain around 09:00")
    assert await svc.evaluate({"type": "snow"}) == (False, "no snow coming")
    snowy, _, _, _ = make(db, Weather(hours=[{"time": "2026-12-03T10:00", "label": "Snow showers"}]))
    assert await snowy.evaluate({"type": "snow"}) == (True, "snow around 10:00")
    dry, _, _, _ = make(db, Weather(hours=[{"time": "x", "precip_pct": 10}]))
    assert (await dry.evaluate({"type": "rain"}))[0] is False


async def test_no_weather_is_said_plainly_never_guessed(db) -> None:  # type: ignore[no-untyped-def]
    svc, _, notifier, _ = make(db, Weather(available=False))
    svc.add("bring the snow brush", {"type": "leave"}, {"type": "below_f", "f": 20})
    await svc.on_presence(leave())
    assert notifier.said[0][1] == ("Reminder: bring the snow brush. (I couldn't check the weather, so I'm saying "
                                   "it anyway.)")


async def test_training_counts_only_real_workouts(db) -> None:  # type: ignore[no-untyped-def]
    health = HealthStore(db)
    svc, _, notifier, _ = make(db, health=health)
    health.add_workout("2026-12-03", "strength", "06:00", 45, source="demo")  # demo never counts
    svc.add("do a short mobility session", {"type": "arrive"}, {"type": "not_trained"})
    await svc.on_presence(arrive())
    assert notifier.said[-1][1] == "Reminder: do a short mobility session. No workout logged today."
    health.add_workout("2026-12-03", "running", "06:30", 30, source="garmin")
    assert await svc.evaluate({"type": "not_trained"}) == (False, "you logged running today")
    assert await svc.evaluate({"type": "trained"}) == (True, "you logged running today")


async def test_at_a_time_if_a_task_is_still_open(db) -> None:  # type: ignore[no-untyped-def]
    board = Board([{"title": "File the LLC annual report", "state": "waiting_on_you"}])
    svc, clock, notifier, _ = make(db, board=board)
    svc.add("file the LLC report", {"type": "at", "at": "8 pm"}, {"type": "task_open", "match": "llc annual"})
    assert await svc.check_time() == 0  # not yet
    clock.t = START.replace(hour=20, minute=1)
    assert await svc.check_time() == 1
    assert notifier.said[-1][1] == "Reminder: file the LLC report. \"File the LLC annual report\" is still open."
    board.tasks[0]["state"] = "done"
    svc.add("file the LLC report", {"type": "at", "at": "9 pm"}, {"type": "task_open", "match": "llc annual"})
    clock.t = START.replace(hour=21, minute=5)
    await svc.check_time()
    assert len(notifier.said) == 1  # done: nothing said
    assert await svc.evaluate({"type": "task_open", "match": "nope"}) == (None, "I couldn't find a task called \"nope\"")


async def test_first_sighting_after_restart_is_not_an_arrival(db) -> None:  # type: ignore[no-untyped-def]
    svc, _, notifier, _ = make(db, Weather())
    svc.add("x", {"type": "arrive"}, {"type": "below_f", "f": 99})
    await svc.on_presence(SimpleNamespace(data={"state": "home", "previous": "unknown"}))
    assert notifier.said == [] and len(svc.items()) == 1


def test_bad_input_is_refused(db) -> None:  # type: ignore[no-untyped-def]
    svc, _, _, _ = make(db)
    for text, trig, cond in [("", {"type": "leave"}, {"type": "rain"}),
                             ("x", {"type": "someday"}, {"type": "rain"}),
                             ("x", {"type": "leave"}, {"type": "vibes"}),
                             ("x", {"type": "leave"}, {"type": "below_f"}),
                             ("x", {"type": "leave"}, {"type": "task_open", "match": " "}),
                             ("x", {"type": "at", "at": "yesterday at 6am"}, {"type": "rain"})]:
        try:
            svc.add(text, trig, cond)
        except ValueError:
            continue
        raise AssertionError((text, trig, cond))
    assert svc.items() == []


async def test_the_tool_adds_lists_and_cancels(db) -> None:  # type: ignore[no-untyped-def]
    from basil.brain.taint import asked_for
    from basil.skills.registry import ToolContext, ToolRegistry

    svc, _, _, _ = make(db, Weather())
    reg = ToolRegistry()
    register_conditional_tools(reg, svc)
    tool = reg.get("conditional_reminder")
    ctx = ToolContext(source="voice")
    added = await tool.handler({"text": "bring the snow brush", "when": "leave", "condition": "below_f",
                                "temp_f": 20}, ctx)
    assert added["id"] == 1 and "below 20°F" in added["summary"]
    assert "error" in await tool.handler({"text": "x", "when": "leave", "condition": "below_f"}, ctx)
    listed = await tool.handler({"action": "list"}, ctx)
    assert listed["reminders"][0]["summary"].startswith("bring the snow brush, when you leave")
    assert (await tool.handler({"action": "cancel", "id": 1}, ctx)) == {"cancelled": True}
    # held after reading outside text unless the user's own words asked for a reminder
    assert asked_for("conditional_reminder", "remind me to bring the brush if it's cold", "voice")
    assert not asked_for("conditional_reminder", "summarize my email", "voice")


async def test_a_dry_night_is_not_snow(db) -> None:  # type: ignore[no-untyped-def]
    async def dry() -> dict[str, Any]:
        return {"available": True, "now": {}, "hours": [], "snow_nights": [{"total_in": 0.0}]}

    watch = ConditionalReminders.__new__(ConditionalReminders)
    watch.weather = SimpleNamespace(get=dry)
    ok, _ = await watch.evaluate({"type": "snow"})
    assert ok is False


async def test_a_stale_forecast_decides_nothing(db) -> None:  # type: ignore[no-untyped-def]
    old = Weather(temp=31)
    old.data["stale"] = True
    svc, _, _, _ = make(db, old)
    assert await svc.evaluate({"type": "below_f", "f": 20}) == (None, "I couldn't check the weather")
