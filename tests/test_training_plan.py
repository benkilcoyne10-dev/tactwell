"""Training plans (basil/cos/trainplan.py): made by rules from plain words, moved on by what was really lifted, careful with
beginners, older people, breaks and pain, and kept on this PC. No model and no network (conftest's guard is on)."""
from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.cos import trainplan
from basil.cos.lifts import LiftLog
from basil.cos.trainplan import GOALS, MOVES, SPLITS, TrainingPlan, advance, lighter, register_plan_tools, understand
from basil.integrations import voicelog
from basil.integrations.fitlog import WorkoutLog, uneven_sets
from basil.integrations.voicelog import WorkoutDrafts, read
from basil.server import create_app
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.reminders import ReminderService
from tests.test_fitness_log_new_install import settings_for


@pytest.fixture
def gym(db, bus, clock, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv(voicelog.ENV, "on")
    lifts = LiftLog(db, clock)
    log = WorkoutLog(db, clock, lifts)
    drafts = WorkoutDrafts(log, ReminderService(db, bus, clock), clock, bus)
    log.drafts = lifts.drafts = drafts
    drafts.plan = TrainingPlan(db, clock, drafts.on)
    return SimpleNamespace(db=db, clock=clock, log=log, drafts=drafts, plan=drafts.plan)


async def say(gym: Any, *lines: str) -> str:
    out = ""
    for line in lines:
        got = await gym.drafts.instant(line, True) or await gym.plan.instant(line, True)
        out = got[0] if got else ""
    return out


def names(plan: dict[str, Any]) -> set[str]:
    return {r["name"] for s in plan["sessions"] for r in s["rows"]}


def later(gym: Any, days: int) -> None:
    gym.clock.advance(timedelta(days=days))


def today(gym: Any, exercise: str) -> dict[str, Any]:
    return next(r for r in gym.plan.session(gym.plan.current())["rows"] if r["exercise"] == exercise)


# ---------------------------------------------------------------------- the rule for the next session
@pytest.mark.parametrize("history,move,weight,reps", [
    ([], "start", None, 8),
    ([("2026-01-05", 100, [12, 12, 12])], "up", 105, 8),
    ([("2026-01-05", 100, [12, 11, 10])], "reps", 100, 11),
    ([("2026-01-05", 100, [8, 8, 6])], "hold", 100, 8),
    ([("2026-01-05", 100, [8, 7, 6]), ("2026-01-08", 100, [7, 7, 6])], "ease", 90, 8),
    # it went up three days ago: not again within the week
    ([("2026-01-05", 100, [12, 12, 12]), ("2026-01-08", 105, [12, 12, 12]), ("2026-01-09", 105, [12, 12, 12])], "hold", 105, 12),
    ([("2026-01-07", 100, [12, 12, 12])], "hold", 100, 12),
    ([("2026-01-05", 100, [12, 12, 12]), ("2026-01-08", 105, [12, 12, 12]), ("2026-01-15", 105, [12, 12, 12])], "up", 110, 8),
    # one good set is not a session
    ([("2026-01-05", 100, [12])], "hold", 100, 12),
    # 5 lb on 30 lb is a big step: three extra reps come first
    ([("2026-01-05", 30, [12, 12, 12])], "reps", 30, 13),
    ([("2026-01-05", 30, [15, 15, 15])], "up", 35, 8),
    # back from a break: the lighter first session, then the weight from before
    ([("2026-01-05", 100, [10, 10, 10]), ("2026-01-17", 90, [8, 8])], "back", 100, 8),
    ([("2026-01-05", 0, [8, 8, 8])], "reps", 0, 9),
    ([("2026-01-05", 0, [12, 12, 12])], "harder", 0, 12),
])
def test_the_rule(history: list[Any], move: str, weight: float | None, reps: int) -> None:
    out = advance(history, 8, 12, 3, 5.0, 0.05, "2026-01-12" if history and history[-1][0] <= "2026-01-09" else "2026-01-22")
    assert (out["move"], out["weight"], out["reps"]) == (move, weight, reps)


def test_a_lift_never_climbs_faster_than_the_limits_however_well_it_goes() -> None:
    """Every set at the top of the range (and past it), three times a week for half a year."""
    from datetime import date

    for step, cap in ((5.0, 0.05), (10.0, 0.10)):
        history, day, weight = [], date(2026, 1, 5), 45.0
        for _ in range(78):
            history.append((day.isoformat(), weight, [15, 15, 15]))
            day += timedelta(days=2 if day.weekday() < 4 else 3)
            weight = advance(history, 8, 12, 3, step, cap, day.isoformat())["weight"]
        first = {w: d for d, w, _ in reversed(history)}
        ups = [(date.fromisoformat(first[b]) - date.fromisoformat(first[a])).days for a, b in zip(sorted(first), sorted(first)[1:])]
        assert min(ups) >= trainplan.STEP_DAYS
        assert all(b - a <= step for a, b in zip(sorted(first), sorted(first)[1:]))


def test_easing_off_never_goes_up_or_to_nothing() -> None:
    for w in (2.5, 5, 10, 15, 25, 30, 47.5, 100, 315):
        assert 0 < lighter(w) <= w


# ---------------------------------------------------------------------- a request in plain words
@pytest.mark.parametrize("text,want", [
    ("make me a training plan, three days a week, with dumbbells, to get stronger", {"days": 3, "gear": "d", "goal": "strength"}),
    ("build a 4-day workout plan at the gym to build muscle for 10 weeks", {"days": 4, "gear": "bdmru", "goal": "muscle", "weeks": 10}),
    ("I need a workout routine twice a week without equipment, my knee hurts", {"days": 2, "gear": "", "limits": "knee"}),
    ("make a training plan for Sam, no barbell, just bands", {"gear": "r", "person": "Sam"}),
    ("make me a gym plan, no squats or deadlifts, I'm 67", {"no": ["deadlift", "squat"], "age": 67}),
    ("make me a strength plan, I'm a beginner", {"experienced": False}),
])
def test_what_was_asked(text: str, want: dict[str, Any]) -> None:
    got = understand(text)
    assert {k: got.get(k) for k in want} == want


def test_every_goal_day_count_and_kind_of_equipment_gives_a_real_plan(gym) -> None:  # type: ignore[no-untyped-def]
    gear_of = {m[0]: set(m[1]) for moves in MOVES.values() for m in moves}
    stress = {m[0]: set(m[2].split()) for moves in MOVES.values() for m in moves}
    for goal in GOALS:
        for days in range(1, 6):
            for gear in ("", "d", "r", "b", "m", "bdmru"):
                for limits in ("", "bad knee", "bad back and shoulder"):
                    for old in (False, True):
                        out = gym.plan.create(goal=goal, days=days, gear=gear, limits=limits, experienced=old)
                        assert "error" not in out, (goal, days, gear, limits)
                        plan = gym.plan.current()
                        for s in plan["sessions"]:
                            found = [r["name"] for r in s["rows"]]
                            assert len(found) >= 2 and len(set(found)) == len(found)
                        used = names(plan)
                        assert all(gear_of[n] <= set(gear) for n in used)
                        for part in ("knee", "back", "shoulder"):
                            if part in limits:
                                assert not any(part in stress[n] for n in used)
    assert set(SPLITS) == set(range(1, trainplan.MOST_DAYS + 1))


def test_more_days_than_five_are_not_given(gym) -> None:  # type: ignore[no-untyped-def]
    out = gym.plan.create(goal="muscle", days=7, gear="m")
    assert gym.plan.current()["days"] == 5 and "rest is part of it" in out["say"]


async def test_a_plan_shows_every_week_with_sets_reps_effort_and_rest(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan, three days a week, with dumbbells, to get stronger, 6 weeks")
    page = gym.plan.page()["plan"]
    assert [w["week"] for w in page["weeks"]] == [1, 2, 3, 4, 5, 6] and [w["easy"] for w in page["weeks"]] == [False, False, False, True, False, False]
    row = page["weeks"][1]["sessions"][0]["rows"][0]
    assert row == {"exercise": "goblet squat", "sets": 3, "reps": "8–12", "rest": "3 min"} and page["weeks"][1]["effort"] == 3
    assert page["weeks"][0]["sessions"][0]["rows"][0]["sets"] == 2  # a beginner's first week is shorter
    assert page["today"]["name"] == "Full body A"


# ---------------------------------------------------------------------- care
@pytest.mark.parametrize("text", ["I have a heart condition", "I had knee surgery", "I'm pregnant", "I get chest pain", "I had a stroke"])
async def test_a_condition_needs_a_professional_first(gym, text: str) -> None:  # type: ignore[no-untyped-def]
    out = await say(gym, f"make me a training plan, {text}")
    assert "doctor or physical therapist" in out and "haven't made a plan" in out and gym.plan.current() is None
    assert gym.plan.create(limits=f"{text}, cleared by my doctor")["made"] and gym.plan.current()["care"]


def test_older_and_new_people_get_the_careful_version(gym) -> None:  # type: ignore[no-untyped-def]
    for asked in ({"experienced": True, "age": 70}, {"experienced": False}, {}, {"experienced": True, "limits": "bad back"}, {"experienced": True, "age": 15}):
        gym.plan.create(goal="strength", days=3, gear="bdm", **asked)
        plan = gym.plan.current()
        assert plan["care"] and all(r["lo"] >= 8 and r["sets"] <= 3 for s in plan["sessions"] for r in s["rows"])
        assert "deadlift" not in names(plan) and "squat" not in names(plan)
    gym.plan.create(goal="strength", days=3, gear="b", experienced=True)
    assert not gym.plan.current()["care"] and gym.plan.current()["sessions"][0]["rows"][0]["lo"] == 4


async def test_pain_stops_the_plan_until_cleared(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells", "goblet squat 60 for 12, 12, 12", "yes")
    out = await say(gym, "I think I hurt my knee")
    assert "on hold" in out and "doctor or physical therapist" in out
    for ask in ("what's my workout today", "skip this session", "I missed my workout", "I'm done with my workout"):
        assert "on hold" in await say(gym, ask), ask
    assert gym.plan.page()["plan"]["today"] is None
    # a set logged anyway is kept, but nothing is said about going up
    assert "Next time" not in await say(gym, "goblet squat 60 for 12, 12, 12", "yes")
    out = await say(gym, "my doctor cleared me")
    assert "first session back is lighter" in out
    assert today(gym, "goblet squat")["done"]


async def test_chest_pain_is_an_emergency_call_not_a_plan(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells")
    assert "911" in await say(gym, "I have chest pain") and gym.plan.current()["hold"]


@pytest.mark.parametrize("text", ["my back pack is ready", "remind me my knee hurts", "text Sam that my shoulder hurts", "what a pain", "my knee is a 4 out of 10"])
async def test_other_talk_does_not_stop_the_plan(gym, text: str) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells", text)
    assert not gym.plan.current()["hold"]


# ---------------------------------------------------------------------- logging what was really done
@pytest.mark.parametrize("text,exercise,reps,weight", [
    ("bench 185 for 5, 5, 4", "bench press", [5, 5, 4], 185),
    ("bench 185 for 5 5 and 4", "bench press", [5, 5, 4], 185),
    ("bench 185 for five five four", "bench press", [5, 5, 4], 185),
    ("Bench 185 lbs for 5-5-4.", "bench press", [5, 5, 4], 185),
    ("bench 5, 5, 4 at 185", "bench press", [5, 5, 4], 185),
    ("I did 5, 5 and 4 on bench at 185", "bench press", [5, 5, 4], 185),
    ("bench 3 sets of 5, 5, 4 at 185 pounds", "bench press", [5, 5, 4], 185),
    ("squats 100 kg for 5, 5, 3", "squat", [5, 5, 3], 220.5),
    ("push-ups 12, 10, 9", "push-ups", [12, 10, 9], 0),
])
def test_sets_that_differ_are_read(text: str, exercise: str, reps: list[int], weight: float) -> None:
    entry = read(text)
    assert entry and (entry["exercise"], entry["reps_list"], entry["weight_lb"], entry["sets"]) == (exercise, reps, weight, len(reps))


@pytest.mark.parametrize("text", ["ran 5, 5, 4", "my blood pressure is 120 over 80", "call 555 123 4567", "bench 5, 5, 4", "add milk and 2 eggs", "meet at 5 or 6 on Friday"])
def test_other_numbers_are_not_sets(text: str) -> None:
    assert read(text) is None


def test_twenty_five_is_still_one_number() -> None:
    assert read("push-ups twenty five")["reps"] == 25 and uneven_sets("push-ups twenty five") is None  # type: ignore[index]


async def test_a_line_is_held_then_saved_and_the_next_step_is_said(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells to build muscle")
    held = await say(gym, "bench 100 for 12, 12, 12")
    assert "dumbbell bench press, 12, 12 and 12 at 100 pounds" in held and "Nothing is saved yet" in held
    assert gym.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 0
    out = await say(gym, "yes")
    assert "Next time: 105 pounds for 8" in out and "Now goblet squat" in out
    assert [r["reps"] for r in gym.db.query("SELECT reps FROM lift_sets")] == [12, 12, 12]
    # a wrong set taken back is gone from the plan too
    await say(gym, "undo that set")
    assert today(gym, "dumbbell bench press")["done"] == "12, 12 at 100 lb"


async def test_the_plan_knows_the_weight_when_none_is_said_and_asks_when_it_does_not(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells")
    assert "What weight" in await say(gym, "goblet squat 8, 8, 8") and not gym.drafts.items
    await say(gym, "goblet squat 40 for 8, 8, 8", "yes", "I'm done with my workout")
    later(gym, 7)
    await say(gym, "skip this session", "skip this session")
    held = await say(gym, "goblet squat 9, 9, 8") if "goblet squat" in names(gym.plan.current()) else ""
    assert "at 40 pounds" in held


async def test_reps_typed_on_the_page_are_saved_at_once_and_checked(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells")
    assert gym.drafts.save_now("goblet squat", "40", "8, 8, 7")["logged"]
    assert not gym.drafts.save_now("dumbbell row", "", "8")["logged"]  # nobody knows the weight yet
    assert not gym.drafts.save_now("goblet squat", "40", "900")["logged"]
    assert not gym.drafts.save_now("zebra", "40", "8")["logged"]
    with pytest.raises(ValueError):
        gym.drafts.save_now("goblet squat", "forty", "8")
    assert gym.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 3


# ---------------------------------------------------------------------- the calendar has no say
async def test_a_missed_day_moves_nothing_and_blames_nobody(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells", "goblet squat 60 for 10, 10, 10", "yes")
    later(gym, 4)
    assert await say(gym, "I missed yesterday") == await say(gym, "I missed my workout yesterday")
    out = await say(gym, "I missed my workout yesterday")
    assert "Full body B" in out and "Nothing is lost" in out
    assert not re.search(r"sorry|should have|behind|failed|broken|streak|shame", out, re.I)


async def test_a_session_done_in_part_is_over_the_next_day(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells", "goblet squat 60 for 10, 10, 10", "yes")
    assert gym.plan.current()["at"] == 0
    later(gym, 1)
    assert gym.plan.current()["at"] == 1


async def test_a_long_break_comes_back_lighter(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells, once a week", "goblet squat 100 for 10, 10, 10", "yes")
    later(gym, 7)
    assert today(gym, "goblet squat")["weight"] == 100
    later(gym, 7)
    row, usual = today(gym, "goblet squat"), 3
    assert row["weight"] == 90 and row["sets"] == usual - 1 and "14 days" in await say(gym, "what's my workout today")
    later(gym, 50)
    assert today(gym, "goblet squat")["weight"] == 80


async def test_the_fourth_week_is_easier_and_does_not_count_as_a_setback(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells, once a week")
    for _ in range(3):
        await say(gym, "goblet squat 100 for 10, 10, 10", "yes")
        later(gym, 7)
    row = today(gym, "goblet squat")
    assert (row["weight"], row["sets"], row["effort"]) == (90, 2, 4) and "easy week" in await say(gym, "what's my workout")
    assert "usual weight" in await say(gym, "goblet squat 90 for 8, 8", "yes")
    later(gym, 7)
    assert (today(gym, "goblet squat")["weight"], today(gym, "goblet squat")["reps"]) == (100, 11)


async def test_the_end_of_the_plan(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells, once a week, 4 weeks", *["skip this session"] * 4)
    assert "finished" in await say(gym, "what's my workout") and gym.plan.page()["plan"]["over"]
    assert "Full body A, week 1 of 4" in await say(gym, "start my training plan again")


# ---------------------------------------------------------------------- changing it
async def test_swaps(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells and bands, bad shoulder")
    assert "Swapped goblet squat for band squat" in await say(gym, "swap goblet squat for band squat")
    assert "Swapped dumbbell row for" in await say(gym, "give me something else for dumbbell row")
    before = names(gym.plan.current())
    row = next(n for n in before if "row" in n)
    assert "spares" in await say(gym, f"swap {row} for overhead press") and names(gym.plan.current()) == before
    # "something else" is no exercise: the plan picks one
    lift = sorted(names(gym.plan.current()))[0]
    for said in ("something else", "a different one", "another exercise"):
        out = await say(gym, f"swap {lift} for {said}")
        assert out.startswith(f"Swapped {lift} for") and "else" not in out and "different" not in out and "another" not in out
        lift = sorted(names(gym.plan.current()))[0]
    # something that isn't in the plan is not the plan's to answer
    assert await say(gym, "swap Friday for Monday") == ""


async def test_the_earlier_plan_comes_back(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "make me a training plan with dumbbells to build muscle", "make me a training plan without equipment")
    assert gym.plan.current()["gear"] == ""
    # asking for the one there is doesn't write a new one
    assert "Week 1 of 8" in await say(gym, "give me my training plan") and gym.plan.page()["old"]
    await say(gym, "go back to my old training plan")
    assert gym.plan.current()["gear"] == "d"
    await say(gym, "stop my training plan")
    assert gym.plan.current() is None and await say(gym, "what's my workout today") == ""
    await say(gym, "go back to my old training plan")
    assert gym.plan.current()["gear"] == "d"


# ---------------------------------------------------------------------- a coach and one other person
async def test_somebody_elses_sets_stay_out_of_the_users_log(gym) -> None:  # type: ignore[no-untyped-def]
    await say(gym, "bench 200 for 5, 5, 5", "yes")
    await say(gym, "make a training plan for Sam, 2 days a week, with dumbbells")
    assert "Saved for Sam" in await say(gym, "Sam did bench 30 for 8, 8, 7", "yes")
    assert today(gym, "dumbbell bench press")["done"] == "8, 8, 7 at 30 lb"
    assert [r["weight"] for r in gym.db.query("SELECT weight FROM lift_sets")] == [200, 200, 200]
    assert gym.drafts.records() == [{"exercise": "bench press", "weight": 200.0, "e1rm": pytest.approx(229.2, abs=0.1)}]
    # the newest set is Sam's: taking it back leaves the user's own log alone
    assert "Sam's plan" in await say(gym, "undo that set")
    assert gym.db.one("SELECT COUNT(*) AS n FROM lift_sets")["n"] == 3
    # the user's own set, said without a name, is not Sam's, and the user's knee doesn't stop Sam's plan
    await say(gym, "bench 205 for 3, 3", "yes", "my knee hurts")
    assert today(gym, "dumbbell bench press")["done"] == "8, 8 at 30 lb" and not gym.plan.current()["hold"]
    assert "on hold" in await say(gym, "Sam hurt a knee, Sam is in pain")
    assert "lighter" in await say(gym, "Sam is cleared to train")


# ---------------------------------------------------------------------- the switch, the tool, the page
async def test_off_means_off(gym, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv(voicelog.ENV, "off")
    assert await say(gym, "make me a training plan") == "" and gym.plan.page() == {"on": False}


async def test_the_model_tool_uses_the_rules_words_and_only_from_the_user(gym) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_plan_tools(registry, gym.plan)
    call = registry.get("training_plan").handler
    mine, else_ = ToolContext(source="chat"), ToolContext(source="email")
    assert "error" in await call({"do": "make", "text": "with dumbbells"}, else_) and gym.plan.current() is None
    out = await call({"do": "make", "text": "I want to get stronger, three days, dumbbells"}, mine)
    assert out["say"].startswith("Here's an 8-week plan to get stronger, 3 days a week with dumbbells")
    assert (await call({"do": "swap", "exercise": "goblet squat"}, mine))["say"].startswith("Swapped goblet squat")
    assert "on hold" in (await call({"do": "pain", "text": "a sharp pain in the hip"}, mine))["say"]


async def test_the_pages_routes(gym) -> None:  # type: ignore[no-untyped-def]
    app = web.Application()
    voicelog.install(app, SimpleNamespace(workout_drafts=gym.drafts))
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        assert (await (await client.get("/api/gym/plan")).json())["plan"] is None
        made = await client.post("/api/gym/plan/make", json={"goal": "muscle", "days": 3, "gear": "d", "limits": "bad knee"})
        page = await made.json()
        assert made.status == 200 and page["plan"]["avoid"] == ["knee"] and page["say"]
        lift = page["plan"]["today"]["rows"][0]["exercise"]
        logged = await client.post("/api/gym/plan/log", json={"exercise": lift, "weight": "30", "reps": "8 8 7"})
        assert (await logged.json())["plan"]["today"]["rows"][0]["done"].startswith("8, 8, 7")
        assert (await client.post("/api/gym/plan/log", json={"exercise": lift, "weight": "x", "reps": "8"})).status == 422
        assert (await client.post("/api/gym/plan/make", json={"days": "many"})).status == 422
        assert (await client.post("/api/gym/plan/make", json={"limits": "heart condition"})).status == 422
        assert (await (await client.post("/api/gym/plan/pain", json={})).json())["plan"]["hold"]
        assert (await client.post("/api/gym/plan/explode", json={})).status == 404
    finally:
        await client.close()


async def test_a_whole_new_install_makes_and_follows_a_plan(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv(voicelog.ENV, "on")
    app = BasilApp(settings_for(tmp_path), background=False, mcp_config={})
    await app.start()
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        async def ask(line: str) -> str:
            return await app.instant.answer(line, True) or ""

        assert "8-week plan" in await ask("Make me a training plan, three days a week, with dumbbells, to get stronger.")
        assert (await ask("What's my workout today?")).startswith("Full body A, week 1 of 8")
        assert "Nothing is saved yet" in await ask("bench 40 for 8, 8, 7")
        assert "Next time: 40 pounds" in await ask("yes")
        assert "Swapped" in await ask("swap goblet squat for bodyweight squat")
        assert "every set reaches the top" in await ask("How does my plan move up?")
        assert "on hold" in await ask("my shoulder hurts")
        assert (await (await client.get("/api/gym/plan")).json())["plan"]["hold"] == "your shoulder"
        assert app.registry.get("training_plan") is not None
    finally:
        await client.close()
        await app.stop()
