"""Pushes: a coach who believes in them. Only their own goals, real numbers, one next step, and it backs off."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.cos.closeness import Closeness, channel_line
from basil.cos.lifts import LiftLog
from basil.cos.pushes import PUSH_HOW, RAISE_HOW, Pushes, quiet
from basil.memory.silent import SilentLearning

CHI = ZoneInfo("America/Chicago")
BANNED = ("stale", "broken", "neglected", "behind")


def at(clock: Any, day: int, hour: int = 10, minute: int = 0, month: int = 11) -> None:
    clock.freeze(datetime(2026, month, day, hour, minute, tzinfo=CHI))


class Memory:
    def __init__(self, *rows: tuple[str, str]) -> None:
        self.rows = [{"content": c, "provenance": p} for c, p in rows]

    def list(self, limit: int = 200) -> list[dict[str, Any]]:
        return self.rows


class Targets:
    def __init__(self, *rows: dict[str, Any]) -> None:
        self.rows = rows

    def board(self) -> dict[str, Any]:
        return {"targets": list(self.rows)}


def target(status: str, **over: Any) -> dict[str, Any]:
    return {"exercise": "bench press", "target": 225.0, "by": "2027-03-01", "days_left": 95, "current": 205.0,
            "per_week": 0.5, "need_per_week": 1.5, "projected": 211.8, "status": status, **over}


class Habits:
    def __init__(self, streak: int, done_today: bool = True) -> None:
        self.s = {"streak": streak, "done_today": done_today}

    def list(self) -> list[dict[str, Any]]:
        return [{"key": "read", "name": "Read"}]

    def stats(self, key: str) -> dict[str, Any]:
        return self.s


class Loops:
    def __init__(self, *rows: dict[str, Any]) -> None:
        self.rows = rows

    def due_soon(self, today: Any, days: int = 2) -> list[dict[str, Any]]:
        return [r for r in self.rows if 0 <= (datetime.fromisoformat(r["due"]).date() - today).days <= days]


class Google:
    name = "google"

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return []


def four_a_week(db: Any, clock: Any, lifted: tuple[int, ...] = (23, 24), **kw: Any) -> Pushes:
    """They told Basil "four lifts a week" and has lifted on those November days (Nov 23 is the Monday)."""
    for day in lifted:
        at(clock, day)
        LiftLog(db, clock).add("bench press", 5, 185)
    at(clock, 26)  # Thursday
    return Pushes(db, clock, memory=Memory(("I want to get four lifts a week in", "stated")), **kw)


# ------------------------------------------------------------------ only their own goals
async def test_a_push_fires_only_for_a_goal_he_set_himself(db, clock) -> None:  # type: ignore[no-untyped-def]
    assert await Pushes(db, clock).next() is None  # no goals: nothing, and nothing made up
    guessed = Pushes(db, clock, memory=Memory(("the user probably wants four lifts a week", "inferred"),
                                              ("the user lifts in the garage", "stated")))
    assert await guessed.next() is None  # a guess about them is not their goal
    push = await four_a_week(db, clock, google=Google()).next()
    assert push["goal"] == "weekly:lifts" and push["kind"] == "push"
    assert push["facts"] == "They said 4 lifts a week. This week they're at 2, with 3 days left after today."
    assert push["next"] == "Today 10 AM to 9 PM is open." and push["next"] in push["line"]
    assert "a goal they set themselves" in push["line"] and PUSH_HOW in push["line"]


async def test_without_a_calendar_the_next_step_is_an_offer_to_find_a_time(db, clock) -> None:  # type: ignore[no-untyped-def]
    assert "Offer to find them a time for it." in (await four_a_week(db, clock).next())["line"]


async def test_a_week_that_cant_be_reached_gets_no_push(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = four_a_week(db, clock, lifted=())
    at(clock, 28)  # Saturday: 0 of 4 with one day left is nothing useful to say
    assert await pushes.next() is None


async def test_things_he_said_he_would_do_with_a_date(db, clock) -> None:  # type: ignore[no-untyped-def]
    at(clock, 26)
    loops = Loops({"id": 7, "what": "send Ines the deck", "who": "Ines", "direction": "i_owe", "due": "2026-11-27"},
                  {"id": 8, "what": "send the invoice", "who": "Dana", "direction": "they_owe", "due": "2026-11-26"},
                  {"id": 9, "what": "renew the tags", "who": "", "direction": "i_owe", "due": "2026-12-20"})
    push = await Pushes(db, clock, loops=loops).next()
    assert push["goal"] == "owed:7" and "They told Ines they'd do this, and it's due tomorrow" in push["facts"]
    assert await Pushes(db, clock, loops=loops).next() is None  # what Dana owes them, and a far date, aren't pushes


# ------------------------------------------------------------------ raising the bar
@pytest.mark.parametrize("pushes_kw, facts, nxt", [
    ({"targets": Targets(target("done", current=226.0))}, "They're there: their estimated one-rep max is 226.",
     "235 is the next plate jump."),
    ({"targets": Targets(target("on_track", per_week=2.0, projected=232.1))}, "on pace to land at 232.1.",
     "At this pace 230 by the same date is in reach."),
    ({"habits": Habits(14)}, "Read, a habit they track: 14 days running as of today.", "21 is the next mark."),
])
async def test_a_win_is_named_and_the_next_notch_offered(db, clock, pushes_kw: Any, facts: str, nxt: str) -> None:  # type: ignore[no-untyped-def]
    win = await Pushes(db, clock, **pushes_kw).next()
    assert win["kind"] == "raise" and facts in win["facts"] and win["next"] == nxt
    assert win["line"].startswith("A win on a goal they set themselves.") and RAISE_HOW in win["line"]


async def test_a_full_week_raises_the_bar_and_an_ordinary_day_says_nothing(db, clock) -> None:  # type: ignore[no-untyped-def]
    win = await four_a_week(db, clock, lifted=(23, 24, 25, 26)).next()
    assert win["kind"] == "raise" and "This week they're at 4" in win["facts"] and "5 next week" in win["next"]
    for quiet_habit in (Habits(13), Habits(14, done_today=False), Habits(1)):
        assert await Pushes(db, clock, habits=quiet_habit).next() is None  # no "you haven't done it yet today"
    assert await Pushes(db, clock, targets=Targets(target("unknown", per_week=None))).next() is None


# ------------------------------------------------------------------ once a day, and backing off
async def test_one_push_per_goal_per_day(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = four_a_week(db, clock)
    assert (await pushes.next())["goal"] == "weekly:lifts"
    assert await pushes.next() is None
    at(clock, 26, 15)
    assert await pushes.next() is None
    at(clock, 27)
    assert "with 2 days left" in (await pushes.next())["facts"]


async def test_two_nos_drop_the_goal_for_the_rest_of_the_week(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = four_a_week(db, clock)
    assert await pushes.next() and pushes.heard("no, not this week") == "no"
    at(clock, 27)
    assert await pushes.next() and pushes.heard("Not today.") == "no"
    for day in (27, 28, 29):
        at(clock, day, 14)
        assert await pushes.next() is None  # dropped until Monday
    at(clock, 30)  # a new week: the goal is still their
    assert "This week they're at 0, with 6 days left" in (await pushes.next())["facts"]


async def test_ignoring_it_twice_drops_it_too(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = four_a_week(db, clock)
    assert await pushes.next()
    assert pushes.heard("what's the weather") == ""  # not an answer
    assert pushes.heard("no") == ""  # and a later "no" is about something else
    at(clock, 27)
    assert await pushes.next()  # said once more
    at(clock, 28)
    assert await pushes.next() is None  # no answer twice: it rests


async def test_a_push_he_answered_is_never_repeated(db, clock) -> None:  # type: ignore[no-untyped-def]
    at(clock, 26)
    pushes = Pushes(db, clock, targets=Targets(target("slow")))
    first = await pushes.next()
    assert first["kind"] == "push" and "The trend is 0.5 lb a week and the date needs 1.5." in first["facts"]
    assert pushes.heard("yeah, book it") == "yes"
    for day in (27, 28):
        at(clock, day)
        assert await pushes.next() is None  # the same facts, already answered
    pushes.targets = Targets(target("slow", current=207.5, days_left=93))  # the numbers moved: that's a new push
    assert "They're at 207.5" in (await pushes.next())["facts"]
    assert pushes.heard("my bench felt heavy") == "yes"  # talking about it is an answer too


async def test_no_more_than_two_pushes_a_day_wins_first(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = four_a_week(db, clock, targets=Targets(target("slow")), habits=Habits(7))
    assert [(await pushes.next() or {}).get("goal") for _ in range(4)] == ["habit:read", "lift:bench press", None, None]


# ------------------------------------------------------------------ quiet hours
@pytest.mark.parametrize("hour, minute, is_quiet", [(21, 0, True), (23, 30, True), (2, 0, True), (7, 59, True),
                                                    (8, 0, False), (20, 59, False)])
async def test_no_push_from_9_pm_to_8_am(db, clock, hour: int, minute: int, is_quiet: bool) -> None:  # type: ignore[no-untyped-def]
    pushes = four_a_week(db, clock)
    at(clock, 26, hour, minute)
    assert quiet(clock.now()) is is_quiet
    assert (await pushes.next() is None) is is_quiet
    assert (db.get_setting("closeness.pushes", "") in ("", "{}")) is is_quiet  # a quiet hour spends nothing


# ------------------------------------------------------------------ never these words
async def test_no_banned_words_in_any_push(db, clock) -> None:  # type: ignore[no-untyped-def]
    at(clock, 26)
    LiftLog(db, clock)  # the lift log exists, with nothing in it this week
    loops = Loops({"id": 7, "what": "send Ines the deck", "who": "Ines", "direction": "i_owe", "due": "2026-11-26"})
    lines = []
    for kw in ({"targets": Targets(target("behind"))}, {"targets": Targets(target("done"))},
               {"targets": Targets(target("on_track", projected=232.0))}, {"habits": Habits(30)}, {"loops": loops},
               {"memory": Memory(("three workouts a week is the goal", "stated"))}):
        db.set_setting("closeness.pushes", "")
        push = await Pushes(db, clock, google=Google(), **kw).next()
        assert push, kw
        lines.append(push["line"])
    assert len(lines) == 6
    for line in lines:
        for word in (*BANNED, "you should", "don't forget", "remember to", "overdue", "running late"):
            assert word not in line.lower(), (word, line)


async def test_a_record_that_cant_be_read_makes_no_push(db, clock) -> None:  # type: ignore[no-untyped-def]
    class Down:
        def board(self) -> Any:
            raise OSError("db locked")

    assert await Pushes(db, clock, targets=Down(), habits=Habits(7)).candidates() == [
        {"goal": "habit:read", "kind": "raise", "facts": "Read, a habit they track: 7 days running as of today.",
         "say": "Read is at 7 days running; 14 is the next mark.", "next": "14 is the next mark."}]


# ------------------------------------------------------------------ where a push is said
class Mood:
    def __init__(self, feeling: str = "calm") -> None:
        self.feeling = feeling

    async def now(self) -> dict[str, Any]:
        return {"feeling": self.feeling, "why": "you knocked out 3 plan steps today", "also": []}


async def test_a_push_rides_a_private_reply_and_never_a_shared_station(db, clock) -> None:  # type: ignore[no-untyped-def]
    db.set_setting("persona.closeness", "close")
    close = Closeness(db, clock, mood=Mood(), pushes=four_a_week(db, clock))
    assert await close.context("what time is it", "voice", "kitchen") == [channel_line("shared")]
    assert db.get_setting("closeness.pushes", "") == ""  # nothing spent: it waits for a private channel
    lines = await close.context("hey", "chat")
    assert len(lines) == 2 and lines[1].startswith("A push, on a goal they set themselves.")
    again = await close.context("no", "chat")  # their answer is heard, and nothing else is pushed on top of it
    assert all("A push" not in line for line in again)
    assert '"misses": 1' in db.get_setting("closeness.pushes", "")


async def test_a_check_in_goes_first_and_the_push_waits_a_reply(db, clock) -> None:  # type: ignore[no-untyped-def]
    db.set_setting("persona.closeness", "close")
    close = Closeness(db, clock, mood=Mood("proud"), pushes=four_a_week(db, clock))
    assert "you noticed today" in (await close.context("hey", "chat"))[1]
    assert (await close.context("hey", "chat"))[1].startswith("A push")





# ------------------------------------------------------------------ let them go first
async def test_a_training_push_waits_for_their_usual_time_and_drops_once_they_trained(db, clock) -> None:  # type: ignore[no-untyped-def]
    silent = SilentLearning(db, clock)
    usual = [(12 + n) for n in range(12)]  # they have been training at 5 PM
    for day in usual:
        db.execute("INSERT INTO workouts(date, start, source, kind) VALUES(?,?,?,'strength')",
                   (f"2026-11-{day:02d}", f"2026-11-{day:02d}T17:00:00", "garmin"))
    pushes = four_a_week(db, clock, learner=silent)
    at(clock, 26, 15)
    assert await pushes.next() is None and silent.training_wait() == "wait"
    at(clock, 26, 18, 5)
    assert (await pushes.next())["goal"] == "weekly:lifts"
    db.set_setting("closeness.pushes", "")
    LiftLog(db, clock).add("squat", 5, 225)
    assert silent.training_wait() == "done" and await pushes.next() is None
