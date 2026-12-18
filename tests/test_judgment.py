"""The morning judgment: the top three things worth saying, ranked by consequence and time; nothing routine,
nothing in quiet hours, spoken only while he's home alone. All mornings here are made up."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

import pytest

from basil.cos.closeness import DROPPED
from basil.cos.judgment import BANNED, CARD_KEY, DAY_KEY, MorningJudgment, candidates, one, pick, spoken
from basil.cos.pushes import STATE_KEY, Pushes

NOW = datetime.fromisoformat("2026-11-26T08:30:00-06:00")  # a Thursday
SENTENCE_END = re.compile(r"[.!?](?:\s|$)")


def at(hour: int, minute: int = 0) -> str:
    return NOW.replace(hour=hour, minute=minute).isoformat()


def routine(**over: Any) -> dict[str, Any]:
    """A morning with nothing to say: a normal night, a calendar he can read, mild weather, a locked house."""
    data: dict[str, Any] = {
        "now": NOW.isoformat(timespec="minutes"), "weekday": "Thursday",
        "health": {"latest": {"date": "2026-11-26", "sleep_hours": 7.4, "body_battery": 80},
                   "baseline_7d": {"sleep_hours": 7.3}, "readiness": {"score": 78, "label": "good", "reasons": []}},
        "calendar": [{"title": "Lunch with Dana", "start": at(12), "end": at(13)},
                     {"title": "Thanksgiving", "start": at(0), "end": at(23, 59), "all_day": True}],
        "weather": {"now": {"temp": 41}, "today": {"high": 48, "low": 33}},
        "email": [{"from": "A store", "subject": "Sale ends tonight", "important": False}],
        "tasks": {"waiting_on_you": [], "counts": {}, "blocked": []},
        "inbox_steps": {"emails_waiting": 0},
        "open_loops": {"overdue": [], "due_soon": [], "stale": []},
        "house": {"locks": {"front": "locked", "back": "locked"}, "garage": "closed", "doors": {"patio": "closed"}},
        "heads_up": [],
        "system": {"warnings": []},
    }
    data.update(over)
    return data


LOW = {"latest": {"date": "2026-11-26", "sleep_hours": 5.4}, "baseline_7d": {"sleep_hours": 7.3},
       "readiness": {"score": 41, "label": "low", "reasons": ["short sleep"]}}
VERY_LOW = {**LOW, "readiness": {"score": 32, "label": "low", "reasons": []}}
SHORT = {"latest": {"date": "2026-11-25", "sleep_hours": 5.9}, "baseline_7d": {"sleep_hours": 7.4},
         "readiness": {"score": 66, "label": "ok", "reasons": []}}
OLD = {"latest": {"date": "2026-11-22", "sleep_hours": 4.0}, "baseline_7d": {"sleep_hours": 7.4},
       "readiness": {"score": 30, "label": "low", "reasons": []}}
SOON = [{"title": "Dentist", "start": at(9, 10), "end": at(10)}]
LATER = [{"title": "Dentist", "start": at(14), "end": at(15)}]
ICE = {"key": "weather:ice", "kind": "weather", "text": "Freezing rain from 3 PM · your 4 PM drive to Madison",
       "short": "Freezing rain from 3 PM, on your 4 PM drive to Madison", "urgent": True}
RAIN = {"key": "weather:rain", "kind": "weather", "text": "Rain from 5 PM · practice is outdoors at 5:30",
        "urgent": False}
CLASH = {"key": "conflict:1", "kind": "conflict", "text": "Clash today: Dentist and the plumber both at 2 PM",
         "short": "Dentist and the plumber both at 2 PM", "urgent": False}
FLIGHT = {"key": "flight:1", "kind": "flight", "text": "Your 1:15 PM flight to Denver now leaves at 2:40 PM",
          "urgent": True}
MAIL = [{"from": "Riley at the bank", "subject": "Signature needed by Friday", "important": True}]
TWO_MAILS = [*MAIL, {"from": "The landlord", "subject": "Lease renewal", "important": True}]
WAITING = {"waiting_on_you": [{"title": "Renew the car registration", "question": "Online or by mail?",
                               "default_answer": "online"}], "counts": {}, "blocked": []}
GARAGE = {"locks": {"front": "locked"}, "garage": "OPEN"}
UNLOCKED = {"locks": {"front": "UNLOCKED", "back": "locked"}, "garage": "closed"}
UNREAD = {"locks": {"front": "unknown"}, "garage": "closed"}
BATTERY = {"sensor.front_door_battery": {"state": "8", "attributes": {"device_class": "battery",
                                                                      "friendly_name": "Front door sensor battery"}},
           "sensor.phone_battery": {"state": "64", "attributes": {"device_class": "battery"}}}
DEAD = {"sensor.smoke_battery": {"state": "3", "attributes": {"device_class": "battery",
                                                              "friendly_name": "Hall smoke alarm battery"}}}
OFFLINE = {"camera.driveway": {"state": "unavailable", "attributes": {"friendly_name": "Driveway camera"}},
           "light.lamp": {"state": "unavailable", "attributes": {"friendly_name": "Lamp"}}}
PUSH = {"goal": "weekly:lifts", "kind": "push", "facts": "He said 4 lifts a week.", "slot": True,
        "say": "You said 4 lifts this week: you're at 2 with 3 days left after today.",
        "next": "Today 5 PM to 9 PM is open."}
WIN = {"goal": "habit:read", "kind": "raise", "facts": "Read, 7 days running.", "next": "14 is the next mark.",
       "say": "Read is at 7 days running; 14 is the next mark."}
NOT_CHECKED = [{"key": "garmin", "checks": "recovery", "why": "Garmin sync failed, last worked Tuesday", "error": ""}]

# name, briefing data, push, Home Assistant states, the domains expected in order, a phrase the top line carries
MORNINGS: list[tuple[str, dict[str, Any], Any, Any, list[str], str]] = [
    ("nothing but routine", routine(), None, None, [], ""),
    ("a normal night says nothing", routine(calendar=LATER), None, None, [], ""),
    ("the garage open comes first", routine(house=GARAGE, health=LOW), None, None, ["home", "recovery"],
     "garage is open"),
    ("a door unlocked beats mail", routine(house=UNLOCKED, email=MAIL), None, None, ["home", "inbox"],
     "front door is unlocked"),
    ("a first event 40 minutes out leads", routine(calendar=SOON, email=MAIL), None, None, ["calendar", "inbox"],
     "Dentist starts at 9:10 AM, 40 minutes from now"),
    ("an afternoon event he can read is left out", routine(calendar=LATER, email=MAIL), None, None, ["inbox"],
     "Riley at the bank"),
    ("ice on today's drive beats a low battery", routine(heads_up=[ICE]), None, BATTERY, ["weather", "home"],
     "Freezing rain from 3 PM"),
    ("a moved flight and ice, both urgent", routine(heads_up=[FLIGHT, ICE]), None, None, ["calendar", "weather"],
     "flight to Denver"),
    ("rain on practice, not urgent, still said", routine(heads_up=[RAIN]), None, None, ["weather"], "Rain from 5 PM"),
    ("a clash later today", routine(heads_up=[CLASH], calendar=LATER), None, None, ["calendar"],
     "Dentist and the plumber both at 2 PM"),
    ("a very low readiness outranks mail", routine(health=VERY_LOW, email=MAIL), None, None, ["recovery", "inbox"],
     "Readiness is 32"),
    ("a short night with a fine readiness", routine(health=SHORT), None, None, ["recovery"],
     "As of yesterday, you slept 5.9 hours, 1.5 under your week's average"),
    ("a four-day-old row is not last night", routine(health=OLD), None, None, [], ""),
    ("the simulator's sample health never shows", routine(health=None), None, None, [], ""),
    ("a decision waiting on him", routine(tasks=WAITING), None, None, ["inbox"], "1 decision waits on you"),
    ("two emails that need him", routine(email=TWO_MAILS), None, None, ["inbox"], "2 emails look like they need you"),
    ("suggested steps waiting", routine(inbox_steps={"emails_waiting": 3}), None, None, ["inbox"],
     "3 emails have suggested steps"),
    ("a lock that can't be read", routine(house=UNREAD), None, None, ["home"], "I can't read the front door"),
    ("the house link down", routine(house={"connected": False}), None, None, ["home"], "house isn't connected"),
    ("a camera offline, a lamp is not worth a word", routine(), None, OFFLINE, ["home"], "Driveway camera went offline"),
    ("a smoke alarm battery nearly flat", routine(), None, DEAD, ["home"], "Hall smoke alarm battery is at 3%"),
    ("his own goal, with the open slot", routine(), PUSH, None, ["goals"], "you're at 2 with 3 days left"),
    ("a win on his own habit", routine(), WIN, None, ["goals"], "Read is at 7 days running"),
    ("a push ranks over a win's weight but under an open door", routine(house=GARAGE), PUSH, None,
     ["home", "goals"], "garage is open"),
    ("a source that stopped answering", routine(not_checked=NOT_CHECKED), None, None, ["home"],
     "Not checked: recovery (Garmin sync failed, last worked Tuesday)"),
    ("the simulated house is left out", {k: v for k, v in routine(email=MAIL).items() if k != "house"}, None, None,
     ["inbox"], "Riley at the bank"),
    ("everything at once keeps three", routine(house=GARAGE, calendar=SOON, heads_up=[ICE, CLASH], health=LOW,
                                             email=MAIL, tasks=WAITING), PUSH, BATTERY,
     ["home", "calendar", "weather"], "garage is open"),
    ("a full day without the urgent ones", routine(health=LOW, email=MAIL, tasks=WAITING, heads_up=[RAIN]), WIN,
     BATTERY, ["recovery", "inbox", "weather"], "Readiness is 41"),
]


@pytest.mark.parametrize("name,data,push,states,domains,phrase", MORNINGS, ids=[m[0] for m in MORNINGS])
def test_ranking_on_synthetic_mornings(name: str, data: dict[str, Any], push: Any, states: Any, domains: list[str],
                                       phrase: str) -> None:
    found = candidates(data, NOW, push, states)
    top = pick(found)
    assert len(MORNINGS) >= 20 and len(top) <= 3
    assert len({i["domain"] for i in top}) == len(top)  # three things are three parts of his day
    assert [i["domain"] for i in top] == domains
    assert [i["score"] for i in top] == sorted((i["score"] for i in top), reverse=True)
    if phrase:
        assert phrase in top[0]["text"]
    said = spoken(top)
    assert len(SENTENCE_END.findall(said)) == len(top) <= 3  # one sentence each, three at most
    for item in found:  # every candidate, not just the three that made it
        assert not BANNED.search(item["text"]) and not DROPPED.search(item["text"]), item["text"]
        assert not item["text"][0].islower() and item["text"].endswith(".")


def test_sooner_outranks_later_at_the_same_consequence_and_consequence_leads() -> None:
    soon, later = candidates(routine(calendar=SOON), NOW), candidates(routine(heads_up=[CLASH], calendar=LATER), NOW)
    assert soon[0]["score"] > later[0]["score"]  # both calendar, both consequence 4
    house, battery = candidates(routine(house=GARAGE), NOW)[0], candidates(routine(), NOW, None, BATTERY)[0]
    assert house["score"] > battery["score"]
    fifty = candidates(routine(calendar=[{"title": "Dentist", "start": at(9, 20), "end": at(10)}]), NOW)[0]
    ten = candidates(routine(calendar=[{"title": "Dentist", "start": at(8, 40), "end": at(10)}]), NOW)[0]
    assert ten["score"] > fifty["score"]


# ------------------------------------------------------------------ wording
@pytest.mark.parametrize("words", [
    "Your plan is stale", "The garage door is broken", "Reading has been neglected", "You're behind on lifts",
    "You should rest today", "Don't forget your badge", "Remember to stretch", "Make sure you eat",
    "Grab your ID", "A bad night", "You failed the target"])
def test_judging_words_stock_reminders_and_the_dropped_run_are_left_out(words: str) -> None:
    assert one(words) == ""
    assert candidates(routine(heads_up=[{"kind": "weather", "text": words, "urgent": True}]), NOW) == []
    # an event about to start still gets its time said, never its title; a dropped subject gets nothing
    soon = candidates(routine(calendar=[{"title": words, "start": at(9), "end": at(10)}]), NOW)
    assert [c["text"] for c in soon] == ([] if DROPPED.search(words) else
                                         ["Your first event starts at 9 AM, 30 minutes from now."])
    assert candidates(routine(), NOW, {**PUSH, "say": words}) == []


@pytest.mark.parametrize("key,words", [("front", "The front door is open."),
                                       ("garage_entry", "The garage entry door is open."),
                                       ("sliding_door", "The sliding door is open.")])
def test_an_open_door_sensor_is_named_in_words(key: str, words: str) -> None:
    found = candidates(routine(house={"locks": {}, "doors": {key: "OPEN"}}), NOW)
    assert [c["text"] for c in found] == [words]


@pytest.mark.parametrize("slot,words", [("Today 5 PM to 9 PM is open.", "; today 5 PM to 9 PM is open."),
                                        ("Friday 2 PM to 4 PM is open.", "; Friday 2 PM to 4 PM is open.")])
def test_the_open_slot_keeps_a_weekdays_capital(slot: str, words: str) -> None:
    found = candidates(routine(), NOW, {**PUSH, "next": slot})
    assert found[0]["text"].endswith(words)


def test_one_minute_is_singular() -> None:
    event = [{"title": "Dentist", "start": (NOW + timedelta(minutes=1)).isoformat(), "end": at(10)}]
    assert candidates(routine(calendar=event), NOW)[0]["text"].endswith("1 minute from now.")


@pytest.mark.parametrize("extra, words", [(1, "and 1 more is low."), (2, "and 2 more are low.")])
def test_other_low_batteries_agree_in_number(extra: int, words: str) -> None:
    states = {f"sensor.b{n}": {"state": str(5 + n), "attributes": {"device_class": "battery"}}
              for n in range(extra + 1)}
    assert candidates(routine(), NOW, states=states)[0]["text"].endswith(words)


def test_a_line_is_always_one_sentence() -> None:
    assert one("Rain from 5 PM. Practice is outdoors! Bring nothing?") == "Rain from 5 PM; Practice is outdoors; " \
        "Bring nothing."
    assert one("you slept 5.4 hours · late") == "You slept 5.4 hours, late."
    assert one("") == "" and one("   ") == ""


def test_the_push_lines_talk_to_him_in_one_sentence(db, clock) -> None:  # type: ignore[no-untyped-def]
    class Targets:
        def board(self) -> Any:
            return {"targets": [
                {"exercise": "bench press", "target": 225, "by": "2027-01-15", "days_left": 50, "current": 228,
                 "per_week": 2.5, "need_per_week": 0, "projected": 240, "status": "done"},
                {"exercise": "squat", "target": 315, "by": "2027-01-15", "days_left": 50, "current": 290,
                 "per_week": 5, "need_per_week": 3.5, "projected": 325.5, "status": "on_track"},
                {"exercise": "deadlift", "target": 405, "by": "2027-01-15", "days_left": 50, "current": 365,
                 "per_week": 2.5, "need_per_week": 5.6, "projected": 383, "status": "behind"}]}

    class Habits:
        def list(self) -> Any:
            return [{"key": "read", "name": "Read"}]

        def stats(self, key: str) -> Any:
            return {"streak": 7, "done_today": True}

    class Loops:
        def due_soon(self, today: Any, days: int = 1) -> Any:
            return [{"id": 4, "what": "send Dana the lease notes", "who": "Dana", "direction": "i_owe",
                     "due": today.isoformat()}]

    import asyncio

    found = asyncio.run(Pushes(db, clock, targets=Targets(), habits=Habits(), loops=Loops()).candidates())
    assert len(found) == 5
    for c in found:
        line = one(c["say"])
        assert line, c  # no banned word in any of them (the target's own status word is never said)
        assert len(SENTENCE_END.findall(line)) == 1 and not re.search(r"\b(he|his|him|he's)\b", line, re.I), line


# ------------------------------------------------------------------ once a day, never in quiet hours, alone to speak
class Briefing:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data, self.gathered = data, 0

    async def gather(self) -> dict[str, Any]:
        self.gathered += 1
        return self.data


class Alone:
    def __init__(self, alone: Any = True, fail: bool = False) -> None:
        self.alone, self.fail, self.rooms = alone, fail, []

    async def read(self, room: Any = None) -> dict[str, Any]:
        self.rooms.append(room)
        if self.fail:
            raise OSError("presence unreachable")
        return {"alone": self.alone, "reason": "personal: all say alone" if self.alone else "discreet: bluetooth"}


def judge(db: Any, clock: Any, data: dict[str, Any] | None = None, alone: Any = None, **kw: Any) -> Any:
    said: list[tuple[str, Any]] = []

    async def speak(text: str, room: Any = None) -> None:
        said.append((text, room))

    j = MorningJudgment(db, clock, Briefing(routine(house=GARAGE, health=LOW) if data is None else data),
                        alone=Alone() if alone is None else alone, speak=speak, **kw)
    j.said = said
    return j


@pytest.mark.parametrize("hour,minute", [(21, 0), (23, 30), (0, 15), (5, 0), (7, 59)])
async def test_nothing_in_quiet_hours(db, clock, hour: int, minute: int) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW.replace(hour=hour, minute=minute))
    j = judge(db, clock)
    assert not j.due()
    assert await j.fire("kitchen") is None and await j.fire(speak=False) is None
    assert j.said == [] and j.briefing.gathered == 0 and db.get_setting(DAY_KEY, "") == ""


async def test_it_is_said_at_the_first_motion_after_eight_when_he_is_alone(db, clock, caplog) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW.replace(hour=8, minute=0))
    j = judge(db, clock)
    with caplog.at_level("DEBUG", logger="basil.cos.judgment"):
        card = await j.fire("kitchen")
    assert card["said"] is True and [i["domain"] for i in card["items"]] == ["home", "recovery"]
    assert j.said == [("The garage is open. Readiness is 41 and you slept 5.4 hours, 1.9 under your week's "
                       "average.", "kitchen")]
    assert j.alone.rooms == ["kitchen"]
    assert "morning judgment: said (personal: all say alone)" in caplog.text  # the reason is logged, never spoken
    assert "alone" not in j.said[0][0]
    # once a day: more motion says nothing more, and the HUD gets the same card
    assert not j.due() and await j.fire("hall") == card and len(j.said) == 1 and j.briefing.gathered == 1
    assert j.card() == card
    clock.freeze(NOW.replace(hour=8, minute=5) + timedelta(days=1))
    assert j.due() and j.card() is None  # tomorrow is a new morning


async def test_the_card_never_counts_down_and_drops_an_event_that_has_started(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    soon = routine(calendar=[{"title": "Dentist", "start": at(9), "end": at(10)}], house=GARAGE)
    j = judge(db, clock, data=soon)
    card = await j.fire("kitchen")
    assert "Dentist starts at 9 AM, 30 minutes from now." in j.said[0][0]  # out loud, the countdown is true
    assert "Dentist starts at 9 AM." in [i["text"] for i in card["items"]]
    assert "As of 8:30 AM: The garage is open." in [i["text"] for i in card["items"]]  # the card says when
    assert "As of" not in j.said[0][0]
    clock.freeze(NOW.replace(hour=9, minute=1))
    assert [i["domain"] for i in j.card()["items"]] == ["home"]


@pytest.mark.parametrize("alone", [Alone(False), Alone(None), Alone(fail=True)],
                         ids=["someone else home", "can't tell", "signal error"])
async def test_any_doubt_about_being_alone_means_the_card_only(db, clock, alone: Alone) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    j = judge(db, clock, alone=alone)
    card = await j.fire("kitchen")
    assert j.said == [] and card["said"] is False and len(card["items"]) == 2
    assert j.card() == card  # still on the HUD


async def test_the_hud_open_makes_the_card_and_is_never_spoken(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    j = judge(db, clock)
    card = await j.fire(speak=False)
    assert card["items"] and card["said"] is False and j.said == [] and j.alone.rooms == []
    assert await j.fire("kitchen") == card and j.said == []  # he's seen it: motion afterwards doesn't repeat it


async def test_after_noon_it_shows_and_is_not_said_and_a_quiet_morning_says_nothing(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW.replace(hour=13))
    late = judge(db, clock)
    assert (await late.fire("kitchen"))["items"] and late.said == []
    db.set_setting(DAY_KEY, "")
    clock.freeze(NOW)
    calm = judge(db, clock, routine())
    card = await calm.fire("kitchen")
    assert card["items"] == [] and card["spoken"] == "" and calm.said == [] and calm.alone.rooms == []


async def test_without_a_voice_or_an_alone_signal_nothing_is_said(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    j = MorningJudgment(db, clock, Briefing(routine(house=GARAGE)))
    assert (await j.fire("kitchen"))["said"] is False


async def test_a_morning_that_cant_be_read_leaves_no_card(db, clock) -> None:  # type: ignore[no-untyped-def]
    class Down:
        async def gather(self) -> Any:
            raise OSError("db locked")

    clock.freeze(NOW)
    j = MorningJudgment(db, clock, Down(), alone=Alone())
    assert await j.fire("kitchen") is None and j.card() is None and json.loads(db.get_setting(CARD_KEY)) is None


# ------------------------------------------------------------------ his goals follow the push rules
class Memory:
    def list(self, limit: int = 400) -> Any:
        return [{"content": "I want to get four lifts a week in", "provenance": "stated"}]


def lifts(db: Any, clock: Any) -> Pushes:
    from basil.cos.lifts import LiftLog

    for day in (23, 24):
        clock.freeze(NOW.replace(day=day, hour=18))
        LiftLog(db, clock).add("bench press", 5, 185)
    clock.freeze(NOW)
    return Pushes(db, clock, memory=Memory())


async def test_a_goal_that_makes_the_three_counts_as_todays_push(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = lifts(db, clock)
    j = judge(db, clock, routine(), pushes=pushes)
    card = await j.fire("kitchen")
    assert [i["domain"] for i in card["items"]] == ["goals"]
    assert card["items"][0]["text"] == "You said 4 lifts this week: you're at 2 with 3 days left after today."
    assert await pushes.next() is None  # one push per goal per day: chat won't repeat it


async def test_a_goal_crowded_out_is_not_marked_as_made(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = lifts(db, clock)
    busy = routine(house=GARAGE, calendar=SOON, heads_up=[ICE], health=LOW)
    card = await judge(db, clock, busy, pushes=pushes).fire("kitchen")
    assert "goals" not in [i["domain"] for i in card["items"]]
    assert db.get_setting(STATE_KEY, "") == ""  # looking didn't count against the goal
    assert (await pushes.next())["goal"] == "weekly:lifts"  # so it can still be offered in private later


async def test_a_goal_he_declined_twice_stays_out_of_the_morning(db, clock) -> None:  # type: ignore[no-untyped-def]
    pushes = lifts(db, clock)
    week = "%d-W%02d" % NOW.isocalendar()[:2]
    db.set_setting(STATE_KEY, json.dumps({"weekly:lifts": {"week": week, "misses": 2}}))
    assert (await judge(db, clock, routine(), pushes=pushes).fire("kitchen"))["items"] == []


# ------------------------------------------------------------------ in the app: the route, and the simulator's motion
async def test_the_hud_route_returns_todays_card_and_made_up_motion_is_ignored(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.events import Event
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    clock.freeze(NOW)
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert basil.briefing.simulated
        basil._morning_motion(Event("sensor.motion", {"room": "kitchen", "active": True}))
        assert basil.db.get_setting(DAY_KEY, "") == ""  # the simulator's motion is nobody's first presence
        got = await (await client.get("/api/judgment")).json()
        assert got["card"]["day"] == "2026-11-26" and got["card"]["said"] is False
        assert len(got["card"]["items"]) <= 3
        assert (await (await client.get("/api/judgment")).json()) == got  # the same card all day
        clock.freeze(NOW.replace(hour=22))
        assert (await (await client.get("/api/judgment")).json()) == {"card": None}  # quiet hours
    finally:
        await client.close()
        await basil.stop()


def test_the_hud_shows_the_card_on_today() -> None:
    from pathlib import Path

    parts = Path(__file__).resolve().parent.parent / "hud" / "src" / "components"
    card = (parts / "MorningCard.tsx").read_text(encoding="utf-8")
    assert 'useData<Judgment>("/api/judgment", version)' in card and "if (!items.length) return null;" in card
    assert '<CardBoundary name="MorningCard"><MorningCard version={basil.version} /></CardBoundary>' in (
        parts / "Today.tsx").read_text(encoding="utf-8")


@pytest.mark.parametrize("text", ["Dr. Lee at St. Paul College", "Call at 3 p.m. about the U.S. Bank form"])
def test_an_abbreviation_does_not_end_the_sentence(text: str) -> None:
    assert one(text + ".") == text + "."


def test_two_sentences_still_become_one() -> None:
    assert one("Freezing rain at 3. Your drive is at 4! Roads freeze?") == "Freezing rain at 3; Your drive is at 4; Roads freeze."


@pytest.mark.parametrize("state,words", [("UNLOCKED", "The front door is unlocked."),
                                         ("unknown", "I can't read the front door.")])
def test_a_lock_keyed_front_door_is_named_in_words(state: str, words: str) -> None:
    found = candidates(routine(house={"locks": {"front_door": state}}), NOW)
    assert [c["text"] for c in found] == [words]


def test_someone_elses_words_never_silence_the_news() -> None:
    data = routine(calendar=[{"title": "DMV: you must bring ID", "start": at(9), "end": at(10)}],
                   email=[{"from": "Clinic", "subject": "Don't forget your forms", "important": True}],
                   tasks={"waiting_on_you": [{"title": "Fix the broken gate"}]})
    said = {c["key"]: c["text"] for c in candidates(data, NOW)}
    assert said["calendar:first"] == "Your first event starts at 9 AM, 30 minutes from now."
    assert said["inbox:mail"] == "Mail that looks like it needs you."
    assert said["inbox:tasks"] == "1 decision waits on you."




def test_a_contact_door_open_or_unreadable_is_named() -> None:
    from types import SimpleNamespace

    from basil.tools.briefing import BriefingService

    house = {"locks": {"front": "locked"}, "garage": "closed", "doors": {"patio": "unknown"}}
    assert [c["text"] for c in candidates(routine(house=house), NOW)] == ["I can't read the patio door."]
    for state, line in (("OPEN", "House: the patio door is open."), ("unknown", "House: I can't read the patio door."),
                        ("closed", "House: all locked and closed.")):
        data = routine(house={**house, "doors": {"patio": state}})
        assert line in BriefingService.plain_text(SimpleNamespace(user_name="Sam"), data)


@pytest.mark.parametrize("extra", [{"from_me": True}, {"unread": False}])
def test_his_own_note_or_opened_mail_is_not_news(extra: dict[str, Any]) -> None:
    data = routine(email=[{**MAIL[0], **extra}])
    assert not [c for c in candidates(data, NOW) if c["domain"] == "inbox"]
    from types import SimpleNamespace

    from basil.tools.briefing import BriefingService

    assert "Signature needed" not in BriefingService.plain_text(SimpleNamespace(user_name="Sam"), data)


@pytest.mark.parametrize("subject,said", [("Re: RE: Fwd: Lease", "Dana about Lease."), ("FW:Lease", "Dana about Lease."),
                                          ("Re: ", "Dana about no subject."), ("Reunion plans", "Dana about Reunion plans.")])
def test_reply_prefixes_are_not_read_out(subject: str, said: str) -> None:
    found = candidates({"email": [{"important": True, "from": "Dana", "subject": subject}]}, NOW)
    assert found[0]["text"].endswith(said)


def test_the_plain_brief_drops_reply_prefixes_too() -> None:
    from basil.tools.briefing import BriefingService

    brief = BriefingService.__new__(BriefingService)
    brief.user_name = "Sam"
    said = brief.plain_text({"now": NOW.isoformat(), "email": [{"important": True, "from": "Dana", "subject": "Re: Lease"}]})
    assert "Dana about Lease." in said


def test_one_waiting_decision_is_not_called_the_first() -> None:
    found = candidates({"tasks": {"waiting_on_you": [{"title": "Pick paint"}]}}, NOW)
    assert found[0]["text"] == "1 decision waits on you: Pick paint."


def test_a_starting_soon_chip_never_reaches_the_card() -> None:
    chip = {"key": "cal:soon:1", "kind": "event", "text": "Dentist in 20 min", "urgent": True}
    assert candidates(routine(heads_up=[chip]), NOW) == []


async def test_a_flight_that_has_left_comes_off_the_card(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    j = judge(db, clock, data=routine(heads_up=[{**FLIGHT, "ends": at(14, 40)}]))
    assert [i["domain"] for i in (await j.fire("kitchen"))["items"]] == ["calendar"]
    clock.freeze(NOW.replace(hour=14, minute=41))
    assert j.card()["items"] == []


async def test_weather_for_a_plan_that_has_passed_comes_off_the_card(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    rain = {"key": "wx:plan:lax", "kind": "weather", "short": "light rain at 1 PM during practice", "ends": at(14)}
    j = judge(db, clock, data=routine(heads_up=[rain]))
    assert [i["domain"] for i in (await j.fire("kitchen"))["items"]] == ["weather"]
    clock.freeze(NOW.replace(hour=14, minute=1))
    assert j.card()["items"] == []


# ---- hard dates vs soft dates ------------------------------------------------------------------------------------
def _hard(what: str, due: str, hard: bool = True) -> dict[str, Any]:
    return {"what": what, "due": due, "hard": int(hard)}


def test_hard_date_inside_three_days_leads() -> None:
    data = routine(open_loops={"overdue": [], "due_soon": [], "stale": [],
                               "hard_soon": [_hard("Application papers", "2026-11-28")]})
    texts = [c["text"] for c in candidates(data, NOW) if c["domain"] == "deadlines"]
    assert texts == ["Application papers is due in 2 days."]


def test_hard_date_wording_today_tomorrow_and_extras() -> None:
    one_day = routine(open_loops={"hard_soon": [_hard("Tax form", "2026-11-27"), _hard("Flight check-in", "2026-11-26")]})
    [item] = [c for c in candidates(one_day, NOW) if c["domain"] == "deadlines"]
    assert item["text"] == "Flight check-in is due today, plus 1 more fixed date this week."


def test_soft_dates_and_empty_say_nothing() -> None:
    soft = routine(open_loops={"hard_soon": [_hard("Finish the plan", "2026-11-27", hard=False)]})
    assert not [c for c in candidates(soft, NOW) if c["domain"] == "deadlines"]
    assert not [c for c in candidates(routine(), NOW) if c["domain"] == "deadlines"]


def test_hard_date_beats_an_ordinary_morning_item() -> None:
    data = routine(open_loops={"hard_soon": [_hard("Application papers", "2026-11-26")]}, tasks=WAITING)
    assert pick(candidates(data, NOW))[0]["domain"] == "deadlines"


@pytest.mark.asyncio
async def test_loops_store_and_filter_hard_dates() -> None:
    from basil.cos.board import OpenLoops
    from basil.db import Database

    ol = OpenLoops(Database(":memory:"))
    await ol.add("File the form", due="2026-11-28", hard=True)
    await ol.add("Finish the plan", due="2026-11-27")
    await ol.add("No date", hard=True)  # a hard flag without a date means nothing
    assert [x["what"] for x in ol.hard_soon(NOW.date())] == ["File the form"]
    assert [x["what"] for x in ol.due_soon(NOW.date())] == ["Finish the plan", "File the form"]


# --- does it fit today -------------------------------------------------------------------------------------
def due(title: str, minutes: int, day: str = "2026-11-26") -> dict[str, Any]:
    return {"title": title, "minutes": minutes, "due": day}


def busy_day() -> list[dict[str, Any]]:
    """Free: 8:30-10, 14-21 = 8.5 h."""
    return [{"title": "Shift", "start": at(10), "end": at(14)}]


def test_a_day_that_fits_says_nothing() -> None:
    data = routine(calendar=busy_day(), due_today=[due("Essay", 240), due("Quiz", 120)])
    assert not [c for c in candidates(data, NOW) if c["domain"] == "load"]


def test_more_work_than_free_hours_says_so_once_with_the_hours_and_names_what_slides() -> None:
    data = routine(calendar=busy_day(), due_today=[due("Essay draft", 300), due("Quiz", 180), due("Lab write-up", 120)])
    (line,) = [c for c in candidates(data, NOW) if c["domain"] == "load"]
    assert line["text"] == ("Today's tasks add up to 10 hours and the calendar leaves 8 hours 30 minutes free, "
                            "so Essay draft slides.")
    assert not BANNED.search(line["text"])


def test_the_one_due_latest_slides_before_the_one_due_today() -> None:
    data = routine(calendar=busy_day(), due_today=[due("Old thing", 300, "2026-11-20"), due("Today thing", 300),
                                                   due("Small", 60)])
    (line,) = [c for c in candidates(data, NOW) if c["domain"] == "load"]
    assert "so Today thing slides" in line["text"]  # due today is later than overdue


def test_several_slides_are_counted() -> None:
    data = routine(calendar=[{"title": "All day", "start": at(8), "end": at(20)}],
                   due_today=[due("A", 90), due("B", 60), due("C", 45)])
    (line,) = [c for c in candidates(data, NOW) if c["domain"] == "load"]
    assert "A and 1 more slides" in line["text"] and "1 hour free" in line["text"]


def test_an_unread_calendar_or_no_estimates_is_silent() -> None:
    nocal = routine(due_today=[due("Essay", 900)])
    del nocal["calendar"]
    assert not [c for c in candidates(nocal, NOW) if c["domain"] == "load"]
    assert not [c for c in candidates(routine(due_today=[due("Essay", 0)]), NOW) if c["domain"] == "load"]
    assert not [c for c in candidates(routine(), NOW) if c["domain"] == "load"]


async def test_build_hands_the_sized_tasks_due_today_to_the_line(db, clock) -> None:  # type: ignore[no-untyped-def]
    from datetime import date

    class Fits:
        async def options(self) -> list[dict[str, Any]]:
            return [{"kind": "plan", "title": "Essay", "minutes": 700, "due": date(2026, 11, 26)},
                    {"kind": "plan", "title": "Later", "minutes": 900, "due": date(2026, 11, 30)},
                    {"kind": "loop", "title": "Text Dana", "minutes": 10, "due": date(2026, 11, 26)},
                    {"kind": "course", "title": "Unsized", "minutes": 0, "due": date(2026, 11, 26)}]

    clock.freeze(NOW)
    j = judge(db, clock, routine())
    j.fits = Fits()
    card = await j.build()
    assert [i["text"] for i in card["items"] if i["domain"] == "load"] == [
        "Today's tasks add up to 11 hours 40 minutes and the calendar leaves 11 hours 30 minutes free, "
        "so Essay slides."]
