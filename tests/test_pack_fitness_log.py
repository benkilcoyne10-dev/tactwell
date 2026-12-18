"""Fitness core (Tactwell 0.2.0): a workout said or typed is read into exercise, weight, sets and reps and held as a
draft. Nothing is saved before the confirm; on confirm the sets are stored locally, a new best is marked and a rest
timer starts. No wearable, no account, no network (conftest's network guard is on for every test here)."""
from __future__ import annotations

import socket
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil.cos.lifts import LiftLog, register_lift_tools
from basil.integrations import voicelog
from basil.integrations.fitlog import WorkoutLog, register_fitness_tools
from basil.integrations.voicelog import WorkoutDrafts, filed_as, names_for, read
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.reminders import ReminderService

SAID = "bench 185 for 3 sets of 5"


@pytest.fixture
def gym(db, bus, clock, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv(voicelog.ENV, "on")
    lifts = LiftLog(db, clock)
    log = WorkoutLog(db, clock, lifts)
    reminders = ReminderService(db, bus, clock)
    drafts = WorkoutDrafts(log, reminders, clock, bus)
    log.drafts = lifts.drafts = drafts
    return SimpleNamespace(db=db, clock=clock, lifts=lifts, log=log, reminders=reminders, drafts=drafts, bus=bus)


def saved(db: Any) -> list[tuple[Any, ...]]:
    return [(r["exercise"], r["weight"], r["reps"]) for r in db.query(
        "SELECT exercise, weight, reps FROM lift_sets ORDER BY id")]


def timers(gym: Any) -> list[dict[str, Any]]:
    return [r for r in gym.reminders.list() if r["kind"] == "timer"]


# ---------------------------------------------------------------------- reading the line
@pytest.mark.parametrize("text,exercise,sets,reps,weight", [
    (SAID, "bench press", 3, 5, 185.0),
    ("Bench press 185 for three sets of five.", "bench press", 3, 5, 185.0),
    ("barbell bench 185 lbs 3 by 5", "bench press", 3, 5, 185.0),
    ("bench 185 for 5 reps for 3 sets", "bench press", 3, 5, 185.0),
    ("flat bench 3x5 at 185", "bench press", 3, 5, 185.0),
    ("back squat 100 kg for 3 sets of 5", "squat", 3, 5, 220.5),
    ("rdl 225 for 8", "romanian deadlift", 1, 8, 225.0),
    ("3 sets of 10 pull ups", "pull-ups", 3, 10, 0.0),
    ("zercher squat 135 for 2 sets of 6", "zercher squat", 2, 6, 135.0),  # a name it doesn't know is kept as said
])
def test_a_line_reads_into_exercise_weight_sets_and_reps(text: str, exercise: str, sets: int, reps: int,
                                                         weight: float) -> None:
    entry = read(text)
    assert entry is not None and entry["kind"] == "strength"
    assert (entry["exercise"], entry["sets"], entry["reps"], entry["weight_lb"]) == (exercise, sets, reps, weight)


def test_names_for_one_lift_are_one_lift() -> None:
    assert {filed_as(n) for n in ("bench", "Bench Press", "barbell bench", " flat  bench ")} == {"bench press"}
    assert {"bench", "bench press", "barbell bench"} <= set(names_for("barbell bench"))
    assert filed_as("farmer carry") == "farmer carry"
    assert read("what's the weather") is None and read("bench") is None


# ---------------------------------------------------------------------- nothing is saved before the confirm
async def test_a_spoken_line_is_held_and_saves_nothing(gym: Any) -> None:
    said, tool = await gym.drafts.instant(SAID, True)
    assert tool == "workout_log" and "bench press, 3 sets of 5 at 185 pounds" in said and "Nothing is saved yet" in said
    assert saved(gym.db) == [] and timers(gym) == []
    page = gym.drafts.page()
    assert page["on"] and [(d["exercise"], d["sets"], d["reps"], d["weight_lb"]) for d in page["drafts"]] == [
        ("bench press", 3, 5, 185.0)]


async def test_yes_saves_the_sets_and_starts_a_rest_timer(gym: Any) -> None:
    await gym.drafts.instant(SAID, True)
    said, _ = await gym.drafts.instant("Yes.", True)
    assert saved(gym.db) == [("bench press", 185.0, 5)] * 3
    assert said.startswith("Saved: bench press, 3 sets of 5 at 185 pounds.") and "Rest timer: 3 minutes." in said
    (rest,) = timers(gym)
    assert rest["text"] == "Rest" and round(rest["due_at"] - gym.clock.now().timestamp()) == 180
    assert gym.drafts.page()["drafts"] == []
    assert await gym.drafts.instant("yes", True) is None  # nothing is waiting: "yes" is someone else's to answer


async def test_no_drops_the_draft(gym: Any) -> None:
    await gym.drafts.instant(SAID, True)
    assert (await gym.drafts.instant("scratch that", True))[0] == "Dropped. Nothing was saved."
    assert saved(gym.db) == [] and gym.drafts.items == [] and timers(gym) == []


async def test_a_late_yes_does_not_save(gym: Any) -> None:
    await gym.drafts.instant(SAID, True)
    gym.clock.freeze(gym.clock.now() + timedelta(seconds=voicelog.VOICE_WINDOW_S + 1))
    assert await gym.drafts.instant("yes", True) is None
    assert saved(gym.db) == [] and len(gym.drafts.items) == 1  # still there to tap on the Gym page


async def test_only_the_person_and_only_plain_workout_lines(gym: Any) -> None:
    assert await gym.drafts.instant(SAID, False) is None  # a webhook or a skill can't draft or confirm
    for line in ("what's on my calendar", "meeting 3x5 at 185", "set a timer for 5 minutes", "yes"):
        assert await gym.drafts.instant(line, True) is None, line
    assert (await gym.drafts.instant("log zercher squat 135 for 2 sets of 6", True))[1] == "workout_log"
    assert (await gym.drafts.instant("ran 5k in 28 minutes", True))[1] == "workout_log"
    assert saved(gym.db) == [] and gym.db.query("SELECT * FROM logged_workouts") == []


async def test_the_model_tools_hold_the_line_too(gym: Any) -> None:
    registry = ToolRegistry()
    register_fitness_tools(registry, gym.log)
    register_lift_tools(registry, gym.lifts)
    ctx = ToolContext(source="voice")
    out = await registry.get("log_workout").handler({"text": "three sets of ten bench at 185"}, ctx)
    assert out["logged"] is False and out["draft"] and "Nothing is saved yet" in out["say"]
    out = await registry.get("log_set").handler({"exercise": "squat", "sets": 2, "reps": 5, "weight": 225}, ctx)
    assert out["logged"] is False and out["draft"]
    out = await registry.get("log_workout").handler({"text": "ran 5k in 28 minutes"}, ctx)
    assert out["logged"] is False and out["draft"]
    assert saved(gym.db) == [] and gym.db.query("SELECT * FROM logged_workouts") == []
    assert len(gym.drafts.items) == 3


# ---------------------------------------------------------------------- records and the rest timer
def test_a_new_best_weight_or_estimated_max_is_marked(gym: Any) -> None:
    gym.lifts.add_many("bench", 3, 5, 175)  # older sets filed under the short name still count
    first = gym.drafts.confirm(gym.drafts.propose(SAID)["draft"])
    assert first["record"]["new"] == ["weight", "e1rm"] and "New best: 185 pounds, estimated max 212." in first["say"]
    same = gym.drafts.confirm(gym.drafts.propose("bench press 185 for 5")["draft"])
    assert same["record"]["new"] == [] and "New best" not in same["say"]
    reps = gym.drafts.confirm(gym.drafts.propose("barbell bench 180 for 8")["draft"])  # lighter, but a higher estimate
    assert reps["record"]["new"] == ["e1rm"] and "New best estimated max: 226 pounds." in reps["say"]
    assert reps["rest_s"] == 90 and first["rest_s"] == 180
    assert len(timers(gym)) == 1  # one rest timer at a time: the earlier one is replaced
    best = {b["exercise"]: b for b in gym.drafts.page()["records"]}
    assert set(best) == {"bench press"} and best["bench press"]["weight"] == 185.0
    assert gym.drafts.page()["last"]["record"]["new"] == ["e1rm"]


def test_the_first_set_of_a_lift_sets_the_mark_without_a_badge(gym: Any) -> None:
    out = gym.drafts.confirm(gym.drafts.propose("deadlift 315 for 3")["draft"])
    assert out["record"] == {"new": [], "first": True, "weight": 315.0, "e1rm": out["record"]["e1rm"], "text": ""}
    body = gym.drafts.confirm(gym.drafts.propose("3 sets of 10 pull ups")["draft"])
    assert body["record"] is None and body["rest_s"] == 90


def test_numbers_can_be_changed_at_the_confirm_and_a_bad_one_keeps_the_draft(gym: Any) -> None:
    draft = gym.drafts.propose(SAID)["draft"]
    bad = gym.drafts.confirm(draft, {"sets": 40})
    assert bad["logged"] is False and saved(gym.db) == [] and len(gym.drafts.items) == 1
    assert gym.drafts.confirm(draft, {"weight_lb": "x"})["logged"] is False
    ok = gym.drafts.confirm(draft, {"exercise": "incline bench", "sets": 2, "reps": "6", "weight_lb": 155})
    assert ok["logged"] and saved(gym.db) == [("incline bench press", 155.0, 6)] * 2
    with pytest.raises(LookupError):
        gym.drafts.confirm(draft)


# ---------------------------------------------------------------------- the Gym page's routes
async def client_for(gym: Any) -> TestClient:
    app = web.Application()
    voicelog.install(app, SimpleNamespace(workout_drafts=gym.drafts))
    client = TestClient(TestServer(app))
    await client.start_server()
    return client


async def test_the_gym_page_drafts_then_confirms(gym: Any, recorder: Any, monkeypatch: Any) -> None:
    def no_dns(*a: Any, **k: Any) -> Any:
        raise AssertionError("a workout line looked something up on the network")
    client = await client_for(gym)
    try:
        monkeypatch.setattr(socket, "getaddrinfo", no_dns)  # the whole flow runs with no lookups at all
        r = await client.post("/api/gym/log", json={"text": SAID})
        body = await r.json()
        assert r.status == 201 and body["drafts"][0]["text"] == "bench press, 3 sets of 5 at 185 pounds"
        assert saved(gym.db) == []
        assert (await client.post("/api/gym/log", json={"text": "hello there"})).status == 422
        r = await client.post(f"/api/gym/log/{body['draft']}/confirm", json={"reps": 4})
        done = await r.json()
        assert r.status == 200 and done["drafts"] == [] and done["rest_s"] == 180
        assert saved(gym.db) == [("bench press", 185.0, 4)] * 3
        assert (await client.post(f"/api/gym/log/{body['draft']}/confirm", json={})).status == 404
        other = (await (await client.post("/api/gym/log", json={"text": "squat 225 for 5"})).json())["draft"]
        assert (await client.delete(f"/api/gym/log/{other}")).status == 200
        assert saved(gym.db) == [("bench press", 185.0, 4)] * 3
        assert {"gym.draft", "gym.set"} <= set(recorder.topics())  # the screen is told to look again
    finally:
        await client.close()


async def test_off_it_changes_nothing(gym: Any, monkeypatch: Any) -> None:
    monkeypatch.delenv(voicelog.ENV)
    assert await gym.drafts.instant(SAID, True) is None  # the line goes on to wherever it went before
    out = gym.log.log("three sets of ten bench at 185")  # and the old tool saves at once, under the name as said
    assert out["logged"] is True and saved(gym.db) == [("bench", 185.0, 10)] * 3 and timers(gym) == []
    client = await client_for(gym)
    try:
        assert await (await client.get("/api/gym/log")).json() == {"on": False}
        assert (await client.post("/api/gym/log", json={"text": SAID})).status == 404
        assert (await client.post("/api/gym/log/1/confirm", json={})).status == 404
    finally:
        await client.close()
    monkeypatch.setenv(voicelog.ENV, "on")  # switched on while running: no restart
    assert (await gym.drafts.instant(SAID, True))[1] == "workout_log"
