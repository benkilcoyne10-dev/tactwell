"""Senses: what is kept, what is found, the one offer a week, undone rules, the room and the sleeping house."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.automations.engine import Automations, NotFound
from basil.cos.checkins import Notifier
from basil.hal.simulator import SimulatedHome
from basil.senses import finder, homes, sample
from basil.senses.history import KEEP_DAYS, History, read
from basil.senses.service import Senses, adjusted, mine

TZ = ZoneInfo("America/Chicago")
NOON = datetime(2026, 12, 2, 12, 0, tzinfo=TZ)  # a Wednesday


class Auto(Automations):
    """The real engine over the simulated home."""


@pytest.fixture
def house(db, bus, clock):
    clock.freeze(NOON)
    home = SimulatedHome(bus, clock)
    notifier = Notifier(db, bus, clock)
    where = {"presence": "home", "guests": False, "idle": None, "voice": None}
    auto = Auto(db, bus, clock, home, notifier, None, presence=lambda: where["presence"], lat=40.0, lon=-90.0)
    senses = Senses(db, bus, clock, home, notifier, auto, presence=lambda: where["presence"],
                    guests=lambda: where["guests"], station=lambda: where["voice"], idle=lambda: where["idle"])
    notifier.senses = senses
    return SimpleNamespace(home=home, notifier=notifier, auto=auto, senses=senses, where=where, clock=clock, db=db, bus=bus)


async def on(house: Any) -> Senses:
    await house.senses.turn(True)
    house.senses._task.cancel()  # the tests tick it themselves
    return house.senses


def mornings(end: datetime, days: int = 30) -> list[tuple[float, str, str, str, str]]:
    """Someone walks into the kitchen at 6:40 on weekdays and turns the light on, all but twice."""
    rows = []
    for n in range(days, 0, -1):
        day = (end - timedelta(days=n)).replace(hour=6, minute=40)
        if day.weekday() > 4:
            continue
        at = (day + timedelta(minutes=n % 7)).timestamp()
        rows += [(at - 3600, "light", "kitchen", "off", "person"), (at, "motion", "kitchen", "on", ""),
                 (at + 300, "motion", "kitchen", "off", "")]
        if day.day not in (9, 20):  # two mornings without
            rows += [(at + 20, "light", "kitchen", "on", "person"), (at + 2400 + n * 97, "light", "kitchen", "off", "person")]
    return rows


def keep(house: Any, rows: list[tuple[float, str, str, str, str]]) -> None:
    house.db.execute("DELETE FROM sense_events")
    for row in sorted(rows):
        house.db.execute("INSERT INTO sense_events(at, kind, key, state, by) VALUES(?,?,?,?,?)", row)


# ------------------------------------------------------------------ the proof number, small enough for every run
def test_known_habits_are_found_in_every_simulated_home():
    """Two fresh runs of each home. The full numbers: python -m basil.senses.homes"""
    rows = homes.report(range(200, 202))
    assert len(rows) >= 6
    assert sum(r["recall"] * r["true"] for r in rows) / sum(r["true"] for r in rows) >= 0.8
    assert all(r["false_week"] < 1 for r in rows), rows
    assert next(r for r in rows if r["home"] == "quiet")["offers"] == 0  # a home with no habits hears nothing


# ------------------------------------------------------------------ the history
def test_nothing_about_locks_garage_alarm_or_cameras_is_read():
    assert read({"kind": "lock", "id": "front", "state": {"locked": True}}) is None
    assert read({"kind": "garage", "id": "garage", "state": {"open": True}}) is None
    assert read({"kind": "camera", "id": "porch", "state": {"on": True}}) is None
    for key in ("garage_side", "alarm_panel", "back_door_lock", "camera_plug"):
        assert read({"kind": "door", "id": key, "state": {"open": True}}) is None, key
        assert read({"kind": "switch", "id": key, "state": {"on": True}}) is None, key
    assert read({"kind": "door", "id": "side", "state": {"open": True, "name": "Garage side door"}}) is None
    assert read({"kind": "door", "id": "front", "state": {"open": True}}) == ("door", "front", "open")
    assert read({"kind": "door", "id": "front", "state": {"open": None}}) == ("door", "front", "lost")


async def test_off_keeps_nothing_and_on_keeps_only_changes(house):
    await house.home.set_light("kitchen", on=True, source="hud")
    assert house.senses.history.kept()["events"] == 0
    senses = await on(house)
    start = senses.history.kept()["events"]
    await house.home.set_light("kitchen", on=False, source="hud")
    await house.home.set_light("kitchen", on=False, source="hud")
    await house.home.set_light("bedroom", on=True, source="rule:r1")
    await house.home.set_light("porch", on=True, source="scenario")
    await house.home.set_lock("front", False, source="hud")
    rows = senses.history.since(0)[start:]
    assert [(r["key"], r["state"], r["by"]) for r in rows] == [("kitchen", "off", "person"), ("bedroom", "on", "app")]
    await senses.turn(False)
    await house.home.set_light("kitchen", on=True, source="hud")
    assert senses.history.kept()["events"] == start + 2


async def test_home_assistant_echo_of_the_apps_own_change_is_not_a_persons(house):
    import time
    senses = await on(house)
    house.home.asked_by = {("light", "kitchen"): ("presence", time.monotonic())}
    await house.bus.publish("device.changed", {"kind": "light", "id": "kitchen", "state": {"on": True}, "source": "home_assistant"})
    await house.bus.publish("device.changed", {"kind": "light", "id": "bedroom", "state": {"on": True}, "source": "home_assistant"})
    assert [(r["key"], r["by"]) for r in senses.history.since(0)[-2:]] == [("kitchen", "app"), ("bedroom", "person")]


def test_events_older_than_the_limit_go(db):
    h, now = History(db), NOON.timestamp()
    h.add(now - (KEEP_DAYS + 1) * 86400, "light", "kitchen", "on")
    h.add(now, "light", "kitchen", "off")
    h.prune(now)
    assert [r["state"] for r in h.since(0)] == ["off"]


async def test_delete_removes_every_event_and_the_open_offer(house):
    senses = await on(house)
    keep(house, mornings(NOON))
    assert await senses.look()
    senses.wipe()
    assert senses.history.kept()["events"] == 0 and senses.page()["offer"] is None


async def test_guests_are_not_watched(house):
    senses = await on(house)
    house.where["guests"] = True
    before = senses.history.kept()["events"]
    await house.home.trigger_motion("kitchen", True)
    assert senses.history.kept()["events"] == before
    house.where["guests"] = False
    await senses.tick()
    assert {r["state"] for r in senses.history.since(0) if r["kind"] == "gap"} == {"start", "end"}


# ------------------------------------------------------------------ the finder
def found(rows: list[Any], now: datetime = NOON) -> list[finder.Habit]:
    events = [dict(zip(("at", "kind", "key", "state", "by"), r)) for r in sorted(rows)]
    return finder.find(events, now, lat=40.0, lon=-90.0, rooms={"kitchen": "Kitchen"})


def ev(rows: list[Any]) -> list[dict[str, Any]]:
    return [dict(zip(("at", "kind", "key", "state", "by"), r)) for r in sorted(rows)]


def moved_mornings(end: datetime = NOON) -> list[Any]:
    """The 6:40 kitchen habit until 16 days ago, then the same an hour later for good."""
    cut = (end - timedelta(days=16)).timestamp()
    return [r for r in mornings(end, 45) if r[0] < cut] + [(r[0] + 3600, *r[1:]) for r in mornings(end, 16)]


def test_a_habit_that_moved_for_good_is_told_from_one_that_still_holds():
    old = found(mornings(NOON - timedelta(days=16)), NOON - timedelta(days=16))[0].out()
    new = found(moved_mornings())[0].out()
    assert finder.same(new, old) and abs(new["center"] - old["center"] - 60) <= 10
    assert finder.moved(new, old, ev(moved_mornings()), NOON, lat=40.0, lon=-90.0)
    still = moved_mornings() + [r for r in mornings(NOON, 16) if r[3] == "on"]  # the old time goes on as well
    assert not finder.moved(new, old, ev(still), NOON, lat=40.0, lon=-90.0)
    arrive = {**new, "rule": {**new["rule"], "trigger": {"type": "presence", "to": "home"}}}
    assert not finder.moved(arrive, old, ev(moved_mornings()), NOON, lat=40.0, lon=-90.0)  # arrivals just wander


def test_a_habit_that_moved_and_came_back_is_asked_again_but_a_no_stands():
    first = {"rule": {"actions": [{"type": "light", "room": "bedroom", "on": True}]}, "center": 360, "answer": "later"}
    later, back = {**first, "center": 435}, {**first, "center": 365}
    assert finder.standing([first, later], back) == [later]  # the 6:00 wake-up was moved away from: 6:05 may be asked
    assert finder.standing([{**first, "answer": "no"}, later], back) == [{**first, "answer": "no"}, later]
    assert finder.standing([first, later, back], later) == [back]  # back to 7:15: once is a move
    again = [first, later, back, {**later, "center": 440}]
    assert finder.standing(again, {**first, "center": 362}) == again  # 6:00 a third time: two habits taking turns


def test_a_light_that_follows_a_late_phone_is_offered_as_coming_home():
    """The phone joins the Wi-Fi up to ten minutes after the door; the clock moves by a quarter of an hour."""
    rows = []
    for n in range(30, 0, -1):
        door = (NOON - timedelta(days=n)).replace(hour=17, minute=45).timestamp() + (n * 613) % 900
        rows += [(door - 30000, "presence", "house", "away", ""), (door + (n * 97) % 600, "presence", "house", "home", ""),
                 (door - 3600 * 6, "light", "porch", "off", "person"), (door + 20, "light", "porch", "on", "person")]
    habit = next(h for h in found(rows) if h.parts == [("porch", True)])
    assert habit.rule["trigger"] == {"type": "presence", "to": "home"} and habit.hits >= 25  # every evening, not 12


def test_the_evidence_is_one_plain_sentence():
    habit = found(mornings(NOON))[0]
    assert habit.rule["trigger"] == {"type": "device", "kind": "motion", "id": "kitchen", "to": "on"}
    assert habit.says == f"The kitchen light goes on within a minute of someone walking in, {habit.hits} weekday mornings of {habit.chances}."
    assert habit.hits < habit.chances and habit.ask == "Want me to take that?"


def test_what_an_automation_did_is_not_a_habit():
    assert found([(*r[:4], "app") for r in mornings(NOON)]) == []


def test_a_habit_that_stopped_is_not_offered():
    assert found([r for r in mornings(NOON) if r[0] < (NOON - timedelta(days=12)).timestamp()]
                 + [(NOON.timestamp() - 60, "light", "kitchen", "lost", "")]) == []


def test_a_clock_change_does_not_split_a_habit():
    now = datetime(2026, 11, 14, 12, 0, tzinfo=TZ)  # two weeks after the clocks went back
    habit = found(mornings(now), now)[0]
    assert habit.center in range(390, 420)


# ------------------------------------------------------------------ the offer
async def test_one_offer_a_week_never_at_night_and_never_after_a_no(house):
    senses = await on(house)
    keep(house, mornings(NOON))
    house.clock.freeze(NOON.replace(hour=23))
    assert await senses.look() is None
    house.clock.freeze(NOON)
    offer = await senses.look()
    assert offer["dry"]["ran"] >= 4 and offer["dry"]["days"] == 7
    assert house.auto.all() == []  # nothing is made before a yes
    assert await senses.look() is None
    assert await senses.answer("no") is None
    house.clock.freeze(NOON + timedelta(days=8))
    keep(house, mornings(NOON + timedelta(days=8)))
    assert await senses.look() is None
    with pytest.raises(NotFound):
        await senses.answer("yes")


async def test_a_habit_that_moved_is_offered_again_at_its_new_time_unless_it_was_a_no(house):
    senses = await on(house)
    house.clock.freeze(NOON - timedelta(days=16))
    keep(house, mornings(NOON - timedelta(days=16)))
    first = await senses.look()
    house.clock.freeze(NOON)
    keep(house, moved_mornings())
    offer = await senses.look()  # the first went a week unanswered
    assert offer and abs(offer["center"] - first["center"] - 60) <= 10
    await senses.answer("no")
    house.clock.freeze(NOON + timedelta(days=8))
    keep(house, [(r[0] + 3600, *r[1:]) for r in mornings(NOON + timedelta(days=8), 40)])
    keep(house, [(r[0] + 7200, *r[1:]) for r in mornings(NOON + timedelta(days=8), 40)])
    assert await senses.look() is None  # after a no, not again, even when it moves once more


async def test_a_yes_turns_on_exactly_the_rule_that_was_shown(house):
    senses = await on(house)
    keep(house, mornings(NOON))
    offer = await senses.look()
    item = await senses.answer("yes")
    assert item["on"] and item["rule"] == offer["rule"]
    assert senses.page()["rules"] == [{"id": item["id"], "text": item["text"], "on": True}]


async def test_keep_it_as_mine_stops_every_offer_for_that_light(house):
    senses = await on(house)
    keep(house, mornings(NOON))
    offer = await senses.look()
    assert await senses.answer("mine") is None
    with pytest.raises(ValueError):
        await senses.answer("maybe")
    later = {"rule": {**offer["rule"], "trigger": {"type": "time", "at": "06:40"}}}
    assert mine(later, senses._get("past", [])[-1])
    assert not mine({"rule": {**offer["rule"], "actions": [{"type": "light", "room": "kitchen", "on": False}]}},
                    senses._get("past", [])[-1])
    house.clock.freeze(NOON + timedelta(days=8))
    keep(house, mornings(NOON + timedelta(days=8)))
    assert await senses.look() is None and house.auto.all() == []


async def test_coming_and_going_is_shown_as_a_count_only(house):
    senses = await on(house)
    rows = []
    for n in range(30, 0, -1):
        at = (NOON - timedelta(days=n)).replace(hour=18, minute=n % 25).timestamp()
        rows += [(at - 30000, "presence", "house", "away", ""), (at, "presence", "house", "home", ""),
                 (at - 3600 * 6, "light", "porch", "off", "person"), (at + 60, "light", "porch", "on", "person")]
    keep(house, rows)
    offer = await senses.look()
    assert offer["private"] and offer["rule"]["trigger"] == {"type": "presence", "to": "home"}
    assert offer["dry"]["rows"] == [] and offer["marks"] == [] and offer["dry"]["ran"] > 0


# ------------------------------------------------------------------ undone rules
async def ran(house: Any, rule: dict[str, Any], undone: list[bool], step: int = 1) -> str:
    item = await house.auto.save(rule)
    house.auto.mark_checked(item["id"], item["rule"])
    house.auto.switch(item["id"], True)
    for n, back in enumerate(undone):
        at = (NOON - timedelta(days=(len(undone) - n) * step)).timestamp()
        house.db.execute("INSERT INTO automation_runs(rule_id, at, outcome) VALUES(?,?,'ran')", (item["id"], at))
        if back:
            house.db.execute("INSERT INTO sense_events(at, kind, key, state, by) VALUES(?,'light','kitchen','off','person')",
                             (at + 60,))
    return str(item["id"])


RULE = {"trigger": {"type": "device", "kind": "motion", "id": "kitchen", "to": "on"}, "conditions": [],
        "actions": [{"type": "light", "room": "kitchen", "on": True}]}


async def test_a_rule_undone_three_times_of_five_can_be_stopped(house):
    senses = await on(house)
    rule_id = await ran(house, RULE, [True, False, True, False, False])
    assert senses.undone() == []
    house.auto.delete(rule_id)
    house.db.execute("DELETE FROM sense_events")
    rule_id = await ran(house, RULE, [True, False, True, False, True])
    assert [(u["id"], u["undone"], u["of"]) for u in senses.undone()] == [(rule_id, 3, 5)]
    assert not (await senses.settle(rule_id, "stop"))["on"]
    assert senses.undone() == []


async def test_leave_it_is_not_asked_again_until_it_runs_again(house):
    senses = await on(house)
    rule_id = await ran(house, RULE, [True] * 5)
    assert (await senses.settle(rule_id, "leave"))["on"]
    assert senses.undone() == []


def test_adjust_keeps_the_days_or_hours_that_were_fine():
    def at(day: int, hour: int) -> datetime:
        return datetime(2026, 11, day, hour, 0, tzinfo=TZ)
    rule, words = adjusted({**RULE, "conditions": []}, [(at(28, 7), True), (at(29, 7), True), (at(30, 7), False)])
    assert words == "Only on weekdays" and rule["conditions"] == [{"type": "days", "days": [0, 1, 2, 3, 4]}]
    rule, words = adjusted({**RULE, "conditions": []}, [(at(23, 22), True), (at(24, 23), True), (at(25, 7), False)])
    assert words == "Only between 6:50 AM and 7:10 AM"
    assert adjusted({**RULE, "conditions": []}, [(at(23, 7), True), (at(24, 7), False), (at(25, 7), True)]) is None


# ------------------------------------------------------------------ the room, and sleep
async def test_motion_is_probably_and_a_voice_is_sure(house):
    senses = await on(house)
    assert senses.room_now()["sure"] == "unknown"
    await house.home.trigger_motion("kitchen", True)
    assert (senses.room_now()["room"], senses.room_now()["sure"]) == ("kitchen", "probably")
    house.where["voice"] = ("bedroom", 0.0)
    await house.home.trigger_motion("kitchen", False)
    house.clock.advance(timedelta(minutes=12))
    at = senses.room_now()
    assert (at["room"], at["sure"]) == ("bedroom", "sure")
    house.where["presence"] = "away"
    await house.bus.publish("presence.changed", {"state": "away", "previous": "home"})
    house.where["voice"] = None
    assert senses.room_now()["room"] is None
    await senses.turn(False)
    assert senses.room_now()["sure"] == "unknown"


async def test_a_notice_is_said_in_the_probable_room_and_an_urgent_one_everywhere(house):
    said = []

    async def speak(text: str, room: str | None) -> dict[str, Any]:
        said.append(room)
        return {"spoken": True}
    house.notifier.speak, house.notifier.speaker_rooms = speak, lambda: ["kitchen"]
    await on(house)
    await house.home.trigger_motion("kitchen", True)
    await house.notifier.notify("test", "The wash is done.")
    await house.notifier.notify("test", "Water under the sink.", urgent=True)
    assert said == ["kitchen", None]


async def test_the_house_sleeps_outside_quiet_hours_until_someone_stirs(house):
    senses = await on(house)
    house.clock.freeze(NOON.replace(hour=20, minute=30))
    for room in ("kitchen", "living_room", "bedroom", "porch", "gym"):
        await house.home.set_light(room, on=True, source="hud")
        await house.home.set_light(room, on=False, source="hud")
    assert not senses.asleep()  # only just dark
    house.clock.advance(timedelta(minutes=20))
    assert senses.asleep() and house.notifier.quiet()
    await house.home.trigger_motion("kitchen", True)  # the cat
    assert senses.asleep()
    house.clock.freeze(NOON.replace(hour=9) + timedelta(days=1))
    assert senses.asleep()  # a late morning
    await house.home.set_light("kitchen", on=True, source="hud")
    assert not senses.asleep() and not house.notifier.quiet()
    await house.home.set_light("kitchen", on=False, source="hud")
    house.clock.freeze(NOON + timedelta(days=1))
    assert not senses.asleep()  # a dark house at noon is only a dark house


# ------------------------------------------------------------------ the demo house and the card
@pytest.mark.parametrize("month", range(1, 13))
def test_the_sample_home_has_three_habits_all_year(house, month):
    out = sample.offers(house.senses, datetime(2026, month, 16, 10, 0, tzinfo=TZ))
    assert len(out) == 3 and all(o["dry"]["ran"] for o in out)
    assert "kitchen light goes on within" in out[0]["says"] and "living room light goes off" in out[1]["says"]


async def test_the_card_in_the_demo_house(settings):
    from basil.app import BasilApp
    from basil.server import create_app
    app = BasilApp(settings, background=False)
    async with TestClient(TestServer(create_app(app))) as client:
        assert "senses" in (await (await client.get("/api/flags")).json())["cards"]
        page = await (await client.get("/api/senses")).json()
        assert page["on"] is False and page["demo"] and page["events"] == 0 and "Never locks" in page["keeps"]
        offers = (await (await client.get("/api/senses/sample")).json())["offers"]
        assert len(offers) == 3
        n = next(i for i, o in enumerate(offers) if o["rule"]["trigger"].get("kind") == "motion")
        for _ in range(2):  # pressed twice: one rule
            assert (await client.post("/api/senses/sample/take", json={"n": n})).status == 200
        assert len((await (await client.get("/api/senses")).json())["rules"]) == 1
        assert (await app.hardware.home.get_state())["rooms"]["kitchen"]["light"]["on"]
        assert (await client.post("/api/senses/sample/take", json={"n": 9})).status == 404
        assert (await client.post("/api/senses/answer", json={"answer": "yes"})).status == 404
        assert (await client.post("/api/senses/answer", json={"answer": True})).status == 400
        assert (await (await client.post("/api/senses/on")).json())["on"]
        assert (await (await client.post("/api/senses/off")).json())["on"] is False
        assert (await client.delete("/api/senses/events")).status == 200


async def test_asked_aloud_it_reads_the_offer_and_never_names_a_room(house):
    from basil.senses.web import instant
    say = instant(house.senses)
    assert await say("what have you noticed?", True) is None  # off: on to the model
    senses = await on(house)
    keep(house, mornings(NOON))
    offer = await senses.look()
    assert (await say("What have you noticed?", True))[0].startswith(offer["says"])
    assert (await say("is the house asleep?", True))[0] == "Probably not asleep."
    assert await say("what room is everyone in?", True) is None
    assert house.auto.all() == []
