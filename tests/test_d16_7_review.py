"""D16-7 milestone 4: what the hostile self-review found, each pinned by a test."""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from basil.automations.parse import parse
from basil.events import Event
from basil.hal.simulator import SimulatedHome
from tests.test_d16_7_engine import CHI, _start, light_on, on, world  # noqa: F401  (world is a fixture)


class ReportsAsItself(SimulatedHome):
    """Home Assistant tells about every change under its own name, whoever asked for it."""

    async def _changed(self, kind: str, key: str, state: dict[str, Any], source: str) -> None:
        await super()._changed(kind, key, state, "home_assistant")


async def test_a_rules_change_reported_without_its_source_still_starts_nothing(world: dict[str, Any]) -> None:
    home = ReportsAsItself(world["bus"], world["clock"])
    eng = world["eng"]
    eng.home = home
    await _start(world)
    a = await on(eng, "When the kitchen light turns on, turn on the bedroom light")
    b = await on(eng, "When the bedroom light turns on, turn off the kitchen light")
    await home.set_light("kitchen", on=True, source="user")
    await eng.settle()
    assert [r["outcome"] for r in eng.history(a)] == ["ran"]
    assert eng.history(b) == []
    sources = [e["source"] for e in eng.events_since(0) if e.get("event") == "device" and e["id"] == "bedroom"]
    assert sources == ["rule:echo"]
    await home.set_light("bedroom", on=False, source="user")
    await home.set_light("bedroom", on=True, source="user")  # a person's own change still counts
    await eng.settle()
    assert [r["outcome"] for r in eng.history(b)] == ["ran"]


async def test_triggers_during_a_delay_do_not_pile_up(world: dict[str, Any]) -> None:
    eng, home, where = world["eng"], world["home"], world["where"]
    await _start(world)
    rid = await on(eng, "When there's motion in the kitchen, turn on the kitchen light after 5 minutes")

    async def more_motion() -> None:
        where["during_sleep"] = None
        for _ in range(3):
            await home.trigger_motion("kitchen", False)
            await home.trigger_motion("kitchen", True)

    where["during_sleep"] = more_motion
    await home.trigger_motion("kitchen", True)
    await eng.settle()
    outcomes = [r["outcome"] for r in eng.history(rid)]
    assert outcomes.count("ran") == 1 and outcomes.count("skipped") == 3
    assert all("already running" in r["why"] for r in eng.history(rid) if r["outcome"] == "skipped")


async def test_calendar_is_read_every_ten_minutes_not_every_minute(world: dict[str, Any]) -> None:
    eng, mail = world["eng"], world["mail"]
    calls: list[int] = []
    real = mail.events

    async def counted(start: datetime, end: datetime) -> list[dict[str, Any]]:
        calls.append(1)
        return await real(start, end)

    mail.events = counted
    await on(eng, "10 minutes before my dentist appointment, say time to go")
    for minute in range(5):
        await eng.tick(datetime(2026, 12, 12, 14, minute, tzinfo=CHI))
    assert len(calls) == 1


async def test_the_users_own_words_are_not_filtered_as_nagging(world: dict[str, Any]) -> None:
    eng = world["eng"]
    rid = await on(eng, "At 3 pm say drink some water")
    await eng.tick(datetime(2026, 12, 12, 15, 0, tzinfo=CHI))
    await eng.settle()
    assert ("note", "Drink some water") in world["notes"].said
    assert eng.history(rid)[0]["outcome"] == "ran"


# ---------------------------------------------------------------- found while porting it to Basil's house
async def test_shut_off_or_away_a_sensor_never_turns_a_light_on(world: dict[str, Any]) -> None:
    eng, home, where = world["eng"], world["home"], world["where"]
    await _start(world)
    rid = await on(eng, "When there's motion in the kitchen, turn on the kitchen light")
    eng.sensor_lights = lambda: where.get("sensor_lights", True)
    where["sensor_lights"] = False
    await home.trigger_motion("kitchen", True)
    await eng.settle()
    assert eng.history(rid)[0]["why"].endswith("but Sensor lights are off in Settings")
    where["sensor_lights"] = True
    await home.set_house_mode("away")
    await home.trigger_motion("kitchen", False)
    await home.trigger_motion("kitchen", True)
    await eng.settle()
    assert eng.history(rid)[0]["why"].endswith("but the house was in away mode")
    assert not await light_on(world, "kitchen")


async def test_the_light_still_goes_off_when_the_house_is_shut_off_during_the_wait(world: dict[str, Any]) -> None:
    eng, home, where = world["eng"], world["home"], world["where"]
    await _start(world)
    await on(eng, "When there's motion in the kitchen, turn on the kitchen light, wait 10 minutes then turn off the "
                  "kitchen light")
    off = [False]
    eng.sensor_lights = lambda: not off[0]

    async def shut_off() -> None:
        off[0] = True

    where["during_sleep"] = shut_off
    await home.trigger_motion("kitchen", True)
    await eng.settle()
    assert not await light_on(world, "kitchen")


async def test_sensor_rules_stay_out_of_quiet_hours_unless_told(world: dict[str, Any]) -> None:
    eng, home = world["eng"], world["home"]
    await _start(world)
    world["clock"].freeze(datetime(2026, 12, 12, 23, 0, tzinfo=CHI))
    quiet = await on(eng, "When there's motion in the kitchen, turn on the kitchen light")
    also = await on(eng, "When there's motion in the kitchen, turn on the porch light, also in quiet hours")
    await home.trigger_motion("kitchen", True)
    await eng.settle()
    assert eng.history(quiet)[0]["why"].endswith("but it was quiet hours")
    assert "also runs in quiet hours" in eng.get(also)["text"] and await light_on(world, "porch")


async def test_a_restart_is_not_coming_home(world: dict[str, Any]) -> None:
    eng = world["eng"]
    await _start(world)
    rid = await on(eng, "When I get home, turn on the kitchen light")
    await world["bus"].publish("presence.changed", {"state": "home", "previous": "unknown"})
    await eng.settle()
    assert eng.history(rid) == []


def test_what_cant_be_read_is_not_unlocked_or_closed() -> None:
    from basil.automations.logic import device_state, from_device_event
    house = {"locks": {"front": {"locked": None}}, "garage": {"open": None}}
    assert device_state("door", "front", house) is None and device_state("garage", "garage", house) is None
    assert from_device_event({"kind": "lock", "id": "front", "state": {"locked": None}}) is None
    assert from_device_event({"kind": "garage", "id": "garage", "state": {"open": None}}) is None


async def test_an_unreachable_house_meets_no_condition_and_saves_no_room(world: dict[str, Any]) -> None:
    from basil.hal.offline import NoHome
    eng = world["eng"]
    rid = await on(eng, "At 7 pm if the garage is closed, say garage is shut")
    eng.home = NoHome(world["bus"])
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    assert "couldn't be read" in eng.history(rid)[0]["why"]
    with pytest.raises(ValueError, match="can't read the house"):
        await eng.save(parse("At 7 pm turn on the moon light"))


async def test_undo_takes_back_only_what_the_rule_changed(world: dict[str, Any]) -> None:
    eng, home, where = world["eng"], world["home"], world["where"]
    rid = await on(eng, "At 7 pm turn on the porch light, wait 10 minutes then turn on the kitchen light")
    await home.set_lock("front", False, source="user")

    async def meanwhile() -> None:  # a person, while the rule waits
        await home.set_lock("front", True, source="user")
        await home.set_thermostat(target_f=61, source="user")
        await home.set_light("bedroom", on=True, source="user")

    where["during_sleep"] = meanwhile
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    assert (await eng.undo_run(eng.history(rid)[0]["id"]))["undone"]
    state = await home.get_state()
    assert not state["rooms"]["porch"]["light"]["on"] and not state["rooms"]["kitchen"]["light"]["on"]
    assert state["rooms"]["bedroom"]["light"]["on"] and state["thermostat"]["target_f"] == 61
    assert state["locks"]["front"]["locked"] is True


async def test_undoing_a_rule_starts_no_other_rule(world: dict[str, Any]) -> None:
    home = world["eng"].home = world["undo"].home = ReportsAsItself(world["bus"], world["clock"])
    eng = world["eng"]
    await _start(world)
    rid = await on(eng, "At 7 pm turn on the porch light")
    other = await on(eng, "When the porch light turns off, turn on the kitchen light")
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    await eng.undo_run(eng.history(rid)[0]["id"])
    await eng.settle()
    assert eng.history(other) == [] and not (await home.get_state())["rooms"]["kitchen"]["light"]["on"]


async def test_a_rule_never_ends_away_mode(world: dict[str, Any]) -> None:
    eng, home = world["eng"], world["home"]
    rid = await on(eng, "At 7 pm put the house in home mode")
    await home.set_house_mode("away")
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    assert eng.history(rid)[0]["outcome"] == "failed" and (await home.get_state())["mode"] == "away"


async def test_two_triggers_at_once_run_it_once_and_failures_count(world: dict[str, Any]) -> None:
    import asyncio
    eng = world["eng"]
    rid = await on(eng, "At 7 pm say hello")
    rule = eng.get(rid)["rule"]
    runs = await asyncio.gather(eng.run(rid, rule, "a"), eng.run(rid, rule, "b"))
    assert sorted(r["outcome"] for r in runs) == ["ran", "skipped"]
    broken = await on(eng, "At 7 pm turn on the porch light")

    async def dead(*_: Any, **__: Any) -> None:
        raise RuntimeError("no answer")

    eng.home.set_light = dead
    first = await eng.run(broken, eng.get(broken)["rule"], "a")
    again = await eng.run(broken, eng.get(broken)["rule"], "b")
    assert (first["outcome"], again["outcome"]) == ("failed", "skipped")  # a rule that fails can't hammer the house


async def test_mail_calendar_and_questions_are_never_said_aloud(world: dict[str, Any]) -> None:
    eng, notes = world["eng"], world["notes"]
    await on(eng, "At 7 pm say dinner, tell me what came in the mail and tell me what's next on my calendar")
    await on(eng, "At 7 pm text Sam \"leaving now\"")
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    assert len(notes.said) == 4 and notes.aloud == ["Dinner"]


async def test_mail_is_not_read_without_a_mail_rule(world: dict[str, Any]) -> None:
    eng, mail, looks = world["eng"], world["mail"], []
    real = mail.emails

    async def counted(**kw: Any) -> list[dict[str, Any]]:
        looks.append(1)
        return await real(**kw)

    mail.emails = counted
    await on(eng, "At 7 pm say hello")
    await eng.check_mail()
    assert looks == []
    await on(eng, "When I get an email from the school, say school mail")
    await eng.check_mail()
    assert looks == [1]


async def test_all_the_lights_skips_a_dead_bulb_and_rooms_without_one(world: dict[str, Any]) -> None:
    from basil.hal.offline import NotResponding
    eng, home = world["eng"], world["home"]
    real, state = home.set_light, home.get_state
    asked: list[str] = []

    async def some(room: str, **kw: Any) -> Any:
        asked.append(room)
        if room == "porch":
            raise NotResponding("silent")
        return await real(room, **kw)

    async def no_bulb() -> Any:  # what Home Assistant says about a room with only a motion sensor
        s = await state()
        s["rooms"]["gym"]["no_light"] = True
        return s

    async def ids() -> list[str]:
        return [r for r in (await state())["rooms"] if r != "gym"]

    home.set_light, home.get_state, home.light_ids = some, no_bulb, ids
    rid = await on(eng, "At 7 pm turn on all the lights")
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    run = eng.history(rid)[0]
    assert run["outcome"] == "ran" and "porch light isn't responding" in run["did"][0] and "gym" not in asked
    with pytest.raises(ValueError, match="no bulb in the Home gym"):
        await eng.save(parse("At 7 pm turn on the gym light"))


async def test_a_change_told_back_twice_is_still_the_rules(world: dict[str, Any]) -> None:
    home = world["eng"].home = ReportsAsItself(world["bus"], world["clock"])
    eng = world["eng"]
    await _start(world)
    b = await on(eng, "When the bedroom light turns on, turn off the kitchen light")
    await on(eng, "At 7 pm turn on the bedroom light")
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    await eng.settle()
    eng._states[("light", "bedroom")] = "off"  # a bulb that dropped off the Wi-Fi for a moment
    await home._changed("light", "bedroom", {"on": True}, "home_assistant")
    await eng.settle()
    assert eng.history(b) == []


async def test_what_changed_while_the_house_was_out_of_reach_starts_nothing(world: dict[str, Any]) -> None:
    eng, home, bus = world["eng"], world["home"], world["bus"]
    rid = await on(eng, "When the kitchen light turns on, turn on the porch light")
    eng._states[("light", "kitchen")] = "off"
    await home.set_light("kitchen", on=True)  # not heard: the engine isn't listening yet
    await eng.on_link(Event("device.link", {"connected": True}))
    await _start(world)
    await bus.publish("device.changed", {"kind": "light", "id": "kitchen", "state": {"on": True}})
    await eng.settle()
    assert eng.history(rid) == []


async def test_a_row_that_cant_be_read_breaks_nothing(world: dict[str, Any]) -> None:
    eng = world["eng"]
    rid = await on(eng, "At 7 pm say hello")
    world["db"].execute("UPDATE automations SET data='{oops' WHERE id=?", (rid,))
    await eng.tick(datetime(2026, 12, 12, 19, 0, tzinfo=CHI))
    assert "can't be read" in eng.all()[0]["text"] and eng.active() == []
