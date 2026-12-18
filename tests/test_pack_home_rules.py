"""Home by voice core (Tactwell 0.2.0): a house rule said in plain words shows a preview (what starts it, what the house
says right now, what it would do) and stays a draft. Nothing is armed and nothing in the house changes until the owner
switches it on, and a rule about a lock, the garage, the alarm or a camera can only notify."""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from basil.automations.parse import NotUnderstood, parse
from basil.automations.rule import Refused, readable, validate
from basil.automations.web import instant
from tests.test_d16_7_engine import CHI, world  # noqa: F401  (world is a fixture)
from tests.test_d16_7_web import HEAD, serve

SAID = "If the garage door is open past 10 PM, notify me"
WRITES = ("set_light", "set_lock", "set_garage", "set_thermostat", "set_house_mode", "set_scene")


def watch(home: Any, monkeypatch: Any) -> list[str]:
    """Every call that would change the house, by name. Reading it (get_state) isn't one."""
    calls: list[str] = []
    for name in WRITES:
        if hasattr(home, name):
            async def spy(*a: Any, _n: str = name, **k: Any) -> None:
                calls.append(_n)
            monkeypatch.setattr(home, name, spy)
    return calls


def test_the_sentence_reads_as_a_time_a_state_and_a_notice() -> None:
    rule = parse(SAID)
    assert rule["trigger"] == {"type": "time", "at": "22:00", "days": [0, 1, 2, 3, 4, 5, 6]}
    assert rule["conditions"] == [{"type": "device", "kind": "garage", "id": "garage", "is": "open"}]
    assert rule["actions"] == [{"type": "notify", "text": "The garage is open."}]
    assert readable(rule) == 'Every day at 10:00 PM, if the garage is open: notify you: "The garage is open."'
    door = parse("if the front door is still unlocked after 11pm, let me know")
    assert door["trigger"]["at"] == "23:00" and door["conditions"][0] == {
        "type": "device", "kind": "door", "id": "front", "is": "unlocked"}
    assert door["actions"] == [{"type": "notify", "text": "The front door is unlocked."}]
    assert parse("when the garage opens, tell me that someone opened the garage")["actions"][0]["type"] == "notify"


@pytest.mark.parametrize("sentence", [
    "If the front door is unlocked past 11 PM, lock it",
    "If the garage door is open past 10 PM, close the garage",
    "at 10 pm arm the alarm",
    "when I leave turn on the cameras",
    "at 9 pm unlock the back door and notify me",
])
def test_a_rule_never_acts_on_a_lock_the_garage_the_alarm_or_a_camera(sentence: str) -> None:
    with pytest.raises(Refused, match="notify me"):
        parse(sentence)


@pytest.mark.parametrize("kind", ["lock", "unlock", "garage", "alarm", "camera", "door"])
def test_no_written_rule_gets_past_the_check_either(kind: str) -> None:
    with pytest.raises(Refused):  # a model's answer, an edit from the card or a row changed on disk
        validate({"trigger": {"type": "time", "at": "22:00"}, "actions": [{"type": kind, "door": "front"}]})


async def test_typed_it_shows_a_preview_and_nothing_is_armed_or_changed(settings, fake_client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, app = await serve(settings, fake_client, monkeypatch)
    try:
        calls = watch(app.hardware.home, monkeypatch)
        before = await app.hardware.home.get_state()
        made = await client.post("/api/automations", headers=HEAD, json={"sentence": SAID})
        assert made.status == 201
        item = await made.json()
        view = item["preview"]
        assert view["trigger"] == "Every day at 10:00 PM, if the garage is open"  # what starts it
        assert view["now"] == ["The garage is closed right now."]  # the state it read
        assert view["would"] == ['Notify you: "The garage is open."'] and view["changes_house"] is False
        assert view["if_now"] == "It would not run right now: the garage is closed."
        assert item["on"] is False and item["checked"] is False and app.automations.active() == []
        early = await client.post(f"/api/automations/{item['id']}/on", headers=HEAD)
        assert early.status == 409  # switching on comes only after the dry run of this rule
        listed = await (await client.get("/api/automations", headers=HEAD)).json()
        assert listed["rules"][0]["preview"]["now"] == ["The garage is closed right now."]
        dry = await client.post(f"/api/automations/{item['id']}/dry-run", headers=HEAD)
        assert dry.status == 200 and app.automations.active() == []  # looking still arms nothing
        after = await app.hardware.home.get_state()
        assert calls == [] and {**after, 'time': 0} == {**before, 'time': 0}  # the clock field ticks; nothing else may change
        assert not app.db.query("SELECT 1 FROM automation_runs")
        on = await (await client.post(f"/api/automations/{item['id']}/on", headers=HEAD)).json()
        assert on["on"] is True and [i for i, _ in app.automations.active()] == [item["id"]]  # the owner's own press
        assert calls == []
        refused = await client.post("/api/automations", headers=HEAD,
                                    json={"sentence": "If the front door is unlocked past 11 PM, lock it"})
        assert refused.status == 422 and "notify me" in (await refused.json())["error"]
        edit = await client.put(f"/api/automations/{item['id']}", headers=HEAD,
                                json={"rule": {**item["rule"], "actions": [{"type": "garage", "open": False}]}})
        assert edit.status == 422
    finally:
        await client.close()
        app.db.close()


async def test_the_preview_reads_the_house_as_it_is(world: dict[str, Any]) -> None:  # noqa: F811
    eng, home = world["eng"], world["home"]
    item = await eng.draft(SAID)
    await home.set_garage(True, source="user")
    view = await eng.preview(item["id"])
    assert view["now"] == ["The garage is open right now."] and view["if_now"] == "It would run if it were checked right now."
    assert eng.get(item["id"])["on"] is False


async def test_said_aloud_it_is_a_draft_with_the_preview_and_no_model(world: dict[str, Any], monkeypatch: Any) -> None:  # noqa: F811
    eng = world["eng"]
    calls = watch(world["home"], monkeypatch)
    seen: list[Any] = []
    world["bus"].subscribe("automations.changed", lambda e: seen.append(e))
    answer = instant(eng)
    said, tool = await answer(SAID, True)
    assert tool == "automation" and "The garage is closed right now." in said and "draft" in said and "Nothing changed" in said
    [rule] = eng.all()
    assert rule["on"] is False and rule["sentence"] == SAID and calls == [] and len(seen) == 1
    assert await answer(SAID, False) is None  # not the owner's own words: no rule
    assert await answer("when is my next meeting, let me know", True) is None  # not a rule: the model answers
    assert await answer("what time is it", True) is None
    said, _ = await answer("make a rule: at sunset turn on the porch light", True)
    assert said.startswith("Here's the rule: At sunset: turn on the Front step light.")
    said, _ = await answer("new rule: at 9 pm unlock the front door", True)
    assert "never change locks" in said and len(eng.all()) == 2
    said, _ = await answer("make a rule: make it cozy", True)
    assert "Try it like" in said and len(eng.all()) == 2


async def test_switched_on_it_only_notifies_and_the_garage_stays_as_it_is(world: dict[str, Any], monkeypatch: Any) -> None:  # noqa: F811
    eng, home, notes = world["eng"], world["home"], world["notes"]
    item = await eng.draft(SAID)
    await eng.dry_run(item["id"])
    eng.switch(item["id"], True)
    await home.set_garage(True, source="user")
    calls = watch(home, monkeypatch)
    await eng.tick(datetime(2026, 12, 12, 22, 0, tzinfo=CHI))
    await eng.settle()
    assert notes.said == [("automation", "The garage is open.")] and notes.aloud == []  # the screen and phone only
    assert calls == [] and (await home.get_state())["garage"]["open"] is True
    run = eng.history(item["id"])[0]
    assert run["outcome"] == "ran" and run["undo_id"] is None  # nothing in the house to take back
    await home.__class__.set_garage(home, False, source="user")  # closed: the next night it stays quiet
    world["clock"].freeze(datetime(2026, 12, 13, 22, 0, tzinfo=CHI))
    await eng.tick(datetime(2026, 12, 13, 22, 0, tzinfo=CHI))
    await eng.settle()
    assert len(notes.said) == 1 and "the garage was closed" in eng.history(item["id"])[0]["why"]


def test_a_plain_question_is_not_a_rule() -> None:
    with pytest.raises(NotUnderstood):
        parse("notify me")
