"""Snooze one area's alerts: quiet but recorded, never while away, and it ends on its own."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from basil.autonomy.escalate import Escalator
from basil.autonomy.reactor import Reactor
from basil.autonomy.rules import AnomalyRules
from basil.autonomy.snooze import MAX_MINUTES, AlertSnoozes, register_snooze_tools
from basil.events import EventBus
from basil.skills.registry import ToolRegistry

GARAGE = {"key": "garage_open_night", "kind": "garage_open", "severity": "alert", "text": "Garage open.",
          "action": {"tool": "set_garage", "args": {"open": False}}, "time": "23:00"}
UNLOCKED = {"key": "unlocked_night:front", "kind": "door_unlocked", "severity": "alert", "text": "Unlocked.",
            "action": {"tool": "set_lock", "args": {"door": "front", "locked": True}}, "time": "23:00"}


class Notes:
    def __init__(self):
        self.sent = []

    async def notify(self, kind, text, **kw):
        self.sent.append((text, kw))
        return {}


class Home:
    async def get_state(self):
        return {"garage": {"open": True}}


@pytest.fixture
def now():
    return [1000.0]


@pytest.fixture
def snoozes(db, now):
    return AlertSnoozes(db, time_fn=lambda: now[0])


def test_covers_only_the_snoozed_area_until_it_ends(snoozes, now):
    snoozes.set("the garage alerts", 60)
    assert snoozes.covers(GARAGE)
    assert not snoozes.covers(UNLOCKED)
    now[0] += 3601
    assert not snoozes.covers(GARAGE)


def test_door_and_camera_names_match(snoozes):
    snoozes.set("front door", 30)
    assert snoozes.covers(UNLOCKED)
    snoozes.set("porch", 30)
    assert snoozes.covers({"key": "frigate:front_porch:person", "kind": "detection", "camera": "front_porch"})
    # the camera summary is a model's words: it can't make an alert match
    assert not snoozes.covers({"key": "vision:yard:person", "kind": "vision", "camera": "yard", "text": "porch"})


def test_away_alerts_are_never_snoozed(snoozes):
    snoozes.set("garage", 60)
    assert not snoozes.covers({"key": "motion_away:garage", "kind": "motion_while_away", "room": "garage"})
    assert not snoozes.covers({"key": "door_away:garage", "kind": "door_while_away"})


@pytest.mark.parametrize("mode, quieted", [("home", True), ("away", False), (None, False)])
async def test_a_camera_alert_while_away_gets_through(snoozes, mode, quieted):
    class House:
        async def get_state(self):
            if mode is None:
                raise ConnectionError("house unreachable")
            return {"mode": mode}

    rules = AnomalyRules(EventBus(), SimpleNamespace(now=datetime.now, is_night=lambda: True), House())
    # on_vision, because it fires without reading the house first
    fired = await rules.on_vision(SimpleNamespace(data={"camera": "front_porch",
                                                        "analysis": {"should_alert": True, "summary": "Someone."}}))
    snoozes.set("porch", 60)
    assert snoozes.covers(fired) is quieted


def test_cap_cancel_and_vague_area(snoozes, now):
    snoozes.set("garage", 99999)
    assert snoozes.active()["garage"] == now[0] + MAX_MINUTES * 60
    snoozes.set("garage", 0)
    assert snoozes.active() == {}
    with pytest.raises(ValueError):
        snoozes.set("all alerts", 60)


async def test_snoozed_alert_is_recorded_but_not_spoken_or_pushed(snoozes):
    notes = Notes()
    reactor = Reactor(EventBus(), Home(), notes)
    reactor.snoozes = snoozes
    snoozes.set("garage", 60)
    await reactor.handle(GARAGE)
    await reactor.handle(UNLOCKED)
    assert notes.sent[0][1] == {"speak": False, "push": False}
    assert notes.sent[1][1] == {"urgent": True}


async def test_follow_ups_wait_then_resume(snoozes, now):
    notes = Notes()
    esc = Escalator(EventBus(), Home(), notes, time_fn=lambda: now[0])
    esc.snoozes = snoozes
    await esc._on_anomaly(SimpleNamespace(data=GARAGE))
    snoozes.set("garage", 10)
    now[0] += 6 * 60
    assert await esc.tick() == []
    now[0] += 5 * 60
    assert await esc.tick() == [GARAGE["key"]]


async def test_only_the_user_can_snooze(snoozes):
    registry = ToolRegistry()
    register_snooze_tools(registry, snoozes)
    fn = registry.get("snooze_alerts").handler
    assert "error" in await fn({"area": "garage"}, SimpleNamespace(source="autonomous"))
    assert snoozes.active() == {}
    assert (await fn({"area": "garage"}, SimpleNamespace(source="chat")))["minutes"] == 60


async def test_ask_what_is_snoozed_and_turn_everything_back_on(snoozes, now):
    registry = ToolRegistry()
    register_snooze_tools(registry, snoozes)
    fn = registry.get("snooze_alerts").handler
    chat = SimpleNamespace(source="chat")
    assert await fn({}, chat) == {"snoozed_now": {}}
    snoozes.set("garage", 60)
    snoozes.set("porch", 30)
    now[0] += 600
    assert await fn({}, chat) == {"snoozed_now": {"garage": 50, "porch": 20}}
    assert await fn({"area": "all alerts", "minutes": 0}, chat) == {"alerts_back_on": ["garage", "porch"]}
    assert snoozes.active() == {}
    # a vague area still can't silence everything
    assert "error" in await fn({"area": "all alerts", "minutes": 60}, chat)
