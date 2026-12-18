"""D16-7 m2: the automations engine runs rules, says why it skipped, protects against loops and keeps undo."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.automations.engine import ALL_HOUR, PER_RULE_HOUR, Automations
from basil.automations.parse import parse
from basil.clock import Clock
from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from basil.undo import UndoJournal

CHI = ZoneInfo("America/Chicago")
LAT, LON = 40.0, -90.0


class Notes:
    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []
        self.aloud: list[str] = []
        self.quiet_start, self.quiet_end = "21:00", "07:30"

    async def notify(self, kind: str, text: str, speak: bool = True, **_: Any) -> dict[str, Any]:
        self.said.append((kind, text))
        if speak:
            self.aloud.append(text)
        return {}


class Mail:
    def __init__(self) -> None:
        self.mails: list[dict[str, Any]] = []
        self.cal: list[dict[str, Any]] = []
        self.sent: list[Any] = []

    async def emails(self, hours: float = 24, limit: int = 10, query: str = "") -> list[dict[str, Any]]:
        return list(self.mails)

    async def events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return list(self.cal)

    async def send(self, *a: Any, **k: Any) -> None:  # a rule must never reach this
        self.sent.append((a, k))


class Usps:
    def today(self) -> dict[str, Any]:
        return {"date": "x", "pieces": 3, "packages": 1, "senders": ["Water Co"]}


@pytest.fixture
def world(db: Any) -> dict[str, Any]:
    bus = EventBus()
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 12, 18, 30, tzinfo=CHI))  # after sunset
    home = SimulatedHome(bus, clock)
    notes = Notes()
    mail = Mail()
    undo = UndoJournal(db, bus, home, time_fn=lambda: clock.now().timestamp())
    where = {"presence": "away"}
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        hook = where.get("during_sleep")
        if callable(hook):
            await hook()

    eng = Automations(db, bus, clock, home, notes, undo, presence=lambda: where["presence"], lat=LAT, lon=LON,
                      google=mail, usps=Usps(), time_fn=lambda: clock.now().timestamp(), sleep=sleep)
    return {"eng": eng, "bus": bus, "clock": clock, "home": home, "notes": notes, "mail": mail, "undo": undo,
            "where": where, "slept": slept, "db": db}


async def on(eng: Automations, sentence: str) -> str:
    item = await eng.save(parse(sentence), sentence)
    eng.mark_checked(item["id"], item["rule"])
    return str(eng.switch(item["id"], True)["id"])


async def motion(w: dict[str, Any], room: str, active: bool = True) -> None:
    await w["home"].set_motion(room, active) if hasattr(w["home"], "set_motion") else \
        await w["home"].trigger_motion(room)
    await w["eng"].settle()


async def light_on(w: dict[str, Any], room: str) -> bool:
    return bool((await w["home"].get_state())["rooms"][room]["light"]["on"])


async def test_a_draft_is_off_until_its_dry_run_was_seen(world: dict[str, Any]) -> None:
    eng = world["eng"]
    item = await eng.save(parse("When there's motion in the kitchen, turn on the kitchen light"), "s")
    assert item["on"] is False and item["checked"] is False
    with pytest.raises(PermissionError):
        eng.switch(item["id"], True)
    eng.mark_checked(item["id"], item["rule"])
    assert eng.switch(item["id"], True)["on"] is True
    edited = await eng.save(parse("When there's motion in the kitchen, turn off the kitchen light"), "", item["id"])
    assert edited["on"] is False and edited["checked"] is False  # an edit needs a new dry run


async def _start(world: dict[str, Any]) -> None:
    world["bus"].subscribe("device.changed", world["eng"].on_device)
    world["bus"].subscribe("presence.changed", world["eng"].on_presence)


async def test_device_rule_runs_says_why_and_can_be_undone(world: dict[str, Any]) -> None:
    eng = world["eng"]
    await _start(world)
    rid = await on(eng, "When there's motion in the kitchen, turn on the kitchen light")
    await world["home"].trigger_motion("kitchen", True)
    await eng.settle()
    assert await light_on(world, "kitchen")
    run = eng.history(rid)[0]
    assert run["outcome"] == "ran" and "motion kitchen went on" in run["why"] and run["undo_id"]
    assert run["did"] == ["turn on the Kitchen light"]
    await eng.undo_run(run["id"])
    assert not await light_on(world, "kitchen")


async def test_a_rules_own_change_never_starts_another_rule(world: dict[str, Any]) -> None:
    eng = world["eng"]
    await _start(world)
    a = await on(eng, "When the kitchen light turns on, turn on the bedroom light")
    b = await on(eng, "When the bedroom light turns on, turn off the kitchen light")
    await world["home"].set_light("kitchen", on=True, source="user")
    await eng.settle()
    assert [r["outcome"] for r in eng.history(a)] == ["ran"]
    assert eng.history(b) == []  # the bedroom light came on from rule a, not from a person
    assert await light_on(world, "kitchen") and await light_on(world, "bedroom")


async def test_cooldown_then_hourly_limit_switches_the_rule_off(world: dict[str, Any]) -> None:
    eng, clock, home = world["eng"], world["clock"], world["home"]
    await _start(world)
    rid = await on(eng, "When there's motion in the kitchen, say hello")
    for i in range(PER_RULE_HOUR + 1):
        await home.trigger_motion("kitchen", True)
        await eng.settle()
        await home.trigger_motion("kitchen", False)
        await eng.settle()
        if i == 0:
            await home.trigger_motion("kitchen", True)  # again within the cooldown
            await eng.settle()
            await home.trigger_motion("kitchen", False)
            assert eng.history(rid)[0]["outcome"] == "skipped" and "ran 1 min ago" in eng.history(rid)[0]["why"]
        clock.freeze(clock.now() + timedelta(minutes=6))
    outcomes = [r["outcome"] for r in eng.history(rid)]
    assert outcomes.count("ran") == PER_RULE_HOUR and outcomes[0] == "paused"
    assert eng.get(rid)["on"] is False and "looks like a loop" in eng.get(rid)["note"]
    assert any("switched off a rule" in t for _, t in world["notes"].said)
    assert ALL_HOUR >= PER_RULE_HOUR


async def test_dark_condition_says_why_it_skipped(world: dict[str, Any]) -> None:
    eng, clock = world["eng"], world["clock"]
    await _start(world)
    clock.freeze(datetime(2026, 12, 12, 11, 0, tzinfo=CHI))
    rid = await on(eng, "When there's motion on the porch after dark, turn on the porch light")
    await world["home"].trigger_motion("porch", True)
    await eng.settle()
    run = eng.history(rid)[0]
    assert run["outcome"] == "skipped" and "still light out (sunset" in run["why"]
    assert not await light_on(world, "porch")


async def test_time_rule_fires_once_and_catches_up_a_late_minute(world: dict[str, Any]) -> None:
    eng, clock = world["eng"], world["clock"]
    rid = await on(eng, "every evening at 7 say time for dinner")
    await eng.tick(datetime(2026, 12, 12, 18, 59, tzinfo=CHI))
    await eng.tick(datetime(2026, 12, 12, 19, 2, tzinfo=CHI))  # the loop woke late: 19:00 still runs
    await eng.tick(datetime(2026, 12, 12, 19, 3, tzinfo=CHI))
    await eng.settle()
    assert [r["outcome"] for r in eng.history(rid)] == ["ran"]
    assert ("note", "Time for dinner") in world["notes"].said
    assert clock is not None


async def test_get_home_after_dark_light_and_mail(world: dict[str, Any]) -> None:
    eng, where = world["eng"], world["where"]
    await _start(world)
    rid = await on(eng, "When I get home after dark, turn on the living room light and tell me what came in the mail")
    where["presence"] = "home"
    await world["bus"].publish("presence.changed", {"state": "home", "previous": "away"})
    await eng.settle()
    run = eng.history(rid)[0]
    assert run["outcome"] == "ran" and run["why"] == "you got home"
    assert await light_on(world, "living_room")
    assert any(t.startswith("Mail today: 3 pieces") for _, t in world["notes"].said)


async def test_conditions_are_checked_again_after_the_delay(world: dict[str, Any]) -> None:
    eng, where = world["eng"], world["where"]
    await _start(world)
    rid = await on(eng, "When there's motion in the kitchen and someone is home, turn on the kitchen light "
                        "after 5 minutes")
    where["presence"] = "home"

    async def leave() -> None:
        where["presence"] = "away"

    where["during_sleep"] = leave
    await world["home"].trigger_motion("kitchen", True)
    await eng.settle()
    run = eng.history(rid)[0]
    assert world["slept"] == [300] and run["outcome"] == "skipped" and "after the wait no one was home" in run["why"]
    assert not await light_on(world, "kitchen")


async def test_money_and_messages_only_ask(world: dict[str, Any]) -> None:
    eng = world["eng"]
    rid = await on(eng, "At 7 pm text Sam \"leaving now\"")
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    kind, text = world["notes"].said[-1]
    assert kind == "automation_ask" and "hasn't done it" in text
    assert world["mail"].sent == []
    assert eng.history(rid)[0]["did"][0].startswith("asked you to send a message")


async def test_a_row_changed_on_disk_cannot_unlock(world: dict[str, Any]) -> None:
    eng = world["eng"]
    rid = await on(eng, "At 7 pm turn on the porch light")
    data = json.loads(world["db"].one("SELECT data FROM automations WHERE id=?", (rid,))["data"])
    data["actions"].append({"type": "unlock", "door": "front"})
    world["db"].execute("UPDATE automations SET data=? WHERE id=?", (json.dumps(data), rid))
    world["db"].execute("UPDATE automations SET checked='x'")
    await eng.run(rid, data, "it was 7:00 PM")
    run = eng.history(rid)[0]
    assert run["outcome"] == "refused" and "never change locks" in run["why"]
    assert eng.get(rid)["on"] is False
    assert all(v["locked"] for v in (await world["home"].get_state())["locks"].values())
    away = {**data, "actions": [{"type": "house_mode", "mode": "away"}]}
    assert (await eng.run(rid, away, "x"))["outcome"] == "refused"


async def test_quiet_hours_skip_when_asked(world: dict[str, Any]) -> None:
    eng = world["eng"]
    rid = await on(eng, "At 9:30 pm say hi, not during quiet hours")
    world["clock"].freeze(datetime(2026, 12, 12, 21, 30, tzinfo=CHI))
    await eng.tick(datetime(2026, 12, 12, 21, 30, tzinfo=CHI))
    await eng.settle()
    assert eng.history(rid)[0]["why"].endswith("but it was quiet hours")


async def test_mail_trigger_only_on_new_mail(world: dict[str, Any]) -> None:
    eng, mail = world["eng"], world["mail"]
    rid = await on(eng, "When I get an email from the school, say school mail")
    mail.mails = [{"id": "1", "from": "Lincoln School", "from_addr": "office@school.example", "subject": "Old"}]
    await eng.check_mail()  # already there when the app started: not new
    mail.mails.append({"id": "2", "from": "Lincoln School", "from_addr": "office@school.example", "subject": "Trip"})
    mail.mails.append({"id": "3", "from": "Shop", "from_addr": "deals@shop.example", "subject": "Sale"})
    await eng.check_mail()
    await eng.settle()
    runs = eng.history(rid)
    assert [r["outcome"] for r in runs] == ["ran"] and "Lincoln School" in runs[0]["why"]
    assert [e["event"] for e in eng.events_since(0)].count("mail") == 2


async def test_calendar_trigger_minutes_before(world: dict[str, Any]) -> None:
    eng, mail = world["eng"], world["mail"]
    rid = await on(eng, "10 minutes before my dentist appointment, say time to go")
    mail.cal = [{"title": "Dentist appointment", "start": "2026-12-12T15:00:00-06:00", "end": "2026-12-12T16:00:00-06:00"}]
    await eng.tick(datetime(2026, 12, 12, 14, 49, tzinfo=CHI))
    await eng.settle()
    assert eng.history(rid) == []
    await eng.tick(datetime(2026, 12, 12, 14, 50, tzinfo=CHI))
    await eng.settle()
    assert "starts at 3:00 PM" in eng.history(rid)[0]["why"]


async def test_event_log_and_daily_snapshot(world: dict[str, Any]) -> None:
    eng = world["eng"]
    await _start(world)
    await eng.tick(datetime(2026, 12, 12, 18, 30, tzinfo=CHI))
    await world["home"].set_light("kitchen", on=True, source="user")
    kinds = [e["event"] for e in eng.events_since(0)]
    assert kinds[:2] == ["snapshot", "device"]
    old = eng.events_since(0)[0]["at"] - 16 * 86400
    eng.log_event("device", {"kind": "light", "id": "x", "state": "on"}, at=old)
    eng.prune()
    assert all(e["at"] > old for e in eng.events_since(0))


async def test_all_lights(world: dict[str, Any]) -> None:
    eng = world["eng"]
    rid = await on(eng, "At 7 pm turn on all the lights")
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    state = await world["home"].get_state()
    assert all(r["light"]["on"] for r in state["rooms"].values())
    assert eng.history(rid)[0]["undo_id"]


async def test_all_rules_together_have_an_hourly_limit(world: dict[str, Any], monkeypatch: Any) -> None:
    from basil.automations import engine as mod
    monkeypatch.setattr(mod, "ALL_HOUR", 2)
    eng = world["eng"]
    ids = [await on(eng, f"At 7 pm say rule {n}") for n in range(3)]
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    outcomes = sorted(eng.history(i)[0]["outcome"] for i in ids)
    assert outcomes == ["paused", "ran", "ran"]
    assert "rules ran more than 2 times" in next(eng.get(i)["note"] for i in ids if not eng.get(i)["on"])


def test_condition_reasons_in_plain_words() -> None:
    from basil.automations.logic import World, check_condition
    w = World(datetime(2026, 12, 12, 21, 15, tzinfo=CHI), {"rooms": {"porch": {"name": "Front step", "light":
              {"on": False}}}}, "home", LAT, LON, {"porch": "Front step"})
    assert check_condition({"type": "between", "start": "22:00", "end": "06:00"}, w) == \
        (False, "it was 9:15 PM, not between 10:00 PM and 6:00 AM")
    assert check_condition({"type": "device", "kind": "light", "id": "porch", "is": "on"}, w) == \
        (False, "the Front step light was off")
    assert check_condition({"type": "presence", "is": "away"}, w) == (False, "someone was home")
    assert check_condition({"type": "days", "days": [0, 1, 2, 3, 4]}, w) == (False, "it was Sat")
    assert check_condition({"type": "dark"}, w) == (True, "")
