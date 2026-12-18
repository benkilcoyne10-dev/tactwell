"""House alerts stay honest: a failed lock isn't "done", a dropped house settles nothing, Undo only reverses
Basil's own step, and the Settings autonomy switch reaches away mode. Fakes only."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from basil.autonomy.escalate import Escalator
from basil.autonomy.liberty import Liberty, register_liberty_tools
from basil.autonomy.reactor import Reactor
from basil.skills.registry import ToolRegistry
from basil.switchboard import Switchboard
from basil.undo import UndoJournal
from tests.test_liberty import _Bus, _Home, _ladder, _Notifier

LOCK = {"key": "u", "kind": "door_unlocked", "severity": "alert", "text": "The front door is unlocked.",
        "time": "23:30", "action": {"tool": "set_lock", "args": {"door": "front", "locked": True}}}


def _brain(*calls: dict[str, Any]) -> Any:
    async def ask(*_: Any, **__: Any) -> Any:
        return SimpleNamespace(text="I couldn't lock it.", tool_calls=list(calls))

    return SimpleNamespace(available=True, ask=ask)


@pytest.mark.parametrize("call", [
    {"name": "set_lock", "ok": False, "input": {"door": "front", "locked": True}},
    {"name": "set_lock", "ok": True, "input": {"door": "back", "locked": True}},
])
async def test_a_failed_or_other_lock_runs_the_plain_step(call) -> None:  # type: ignore[no-untyped-def]
    home, note = _Home(), _Notifier()
    out = await Reactor(_Bus(), home, note, "act", _brain(call)).handle(LOCK)  # type: ignore[arg-type]
    assert out["by"] == "rule" and home.calls == [("lock", "front", True, "autonomous")]
    assert out["text"] == "The front door is unlocked. I went ahead and locked the front door."


async def test_an_unrelated_light_is_not_the_lock() -> None:
    home = _Home()
    brain = _brain({"name": "set_light", "ok": True, "input": {"room": "porch", "on": True}})
    await Reactor(_Bus(), home, _Notifier(), "act", brain).handle(LOCK)  # type: ignore[arg-type]
    assert home.calls == [("lock", "front", True, "autonomous")]


@pytest.mark.parametrize("kind", ["garage_open", "door_unlocked", "motion_while_away"])
async def test_a_dropped_house_settles_nothing(kind) -> None:  # type: ignore[no-untyped-def]
    class Gone:
        async def get_state(self) -> dict[str, Any]:
            return {"connected": False, "mode": "home", "garage": {"open": False}, "locks": {}}

    assert await Escalator(_Bus(), Gone(), _Notifier())._resolved({"kind": kind}) is False


async def test_undo_never_attaches_to_what_owner_did(db) -> None:  # type: ignore[no-untyped-def]
    lad, note = _ladder(db), _Notifier()
    lad.set_level("reminders", "tell", "hud")
    journal = UndoJournal(db, home=_Home())
    reg = ToolRegistry()
    register_liberty_tools(reg, Liberty(lad, note), journal)
    await journal.record("reminder_cancel", "the user's own reminder", {"id": 3}, "voice")
    out = await reg.get("took_liberty").handler(
        {"category": "reminders", "past": "tidied a reminder", "because": "it passed"},
        SimpleNamespace(source="autonomous"))
    assert out["undo_id"] is None and not note.sent[-1]["text"].endswith("Undo?")


def test_the_autonomy_switch_reaches_away_mode_and_the_ladder() -> None:
    settings = SimpleNamespace(autonomy="act", effective_autonomy="suggest")
    app = SimpleNamespace(settings=settings, reactor=SimpleNamespace(policy="act"),
                          presence=SimpleNamespace(autonomy="act"), ladder=SimpleNamespace(reactor_policy="act"))
    Switchboard._apply(SimpleNamespace(app=app), "autonomy", "suggest")  # type: ignore[arg-type]
    assert app.reactor.policy == app.presence.autonomy == app.ladder.reactor_policy == "suggest"


async def test_an_answered_alert_stays_quiet_until_it_clears(bus, clock) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    from basil.autonomy.escalate import Escalator
    from basil.autonomy.rules import AnomalyRules
    from tests.conftest import CHICAGO
    from tests.support_autonomy import FakeHome

    now = [1000.0]
    clock.freeze(datetime(2026, 11, 26, 23, 30, tzinfo=CHICAGO))
    home = FakeHome(clock)
    home.state["locks"]["back"]["locked"] = False
    rules = AnomalyRules(bus, clock, home, time_fn=lambda: now[0])
    escalator = Escalator(bus, home, None, time_fn=lambda: now[0])
    escalator.on_done = rules.mute
    bus.subscribe("anomaly.detected", escalator._on_anomaly)
    assert len(await rules.check_state()) == 1
    assert escalator.acknowledge() == 1
    now[0] += 3600
    assert await rules.check_state() == []
    home.state["locks"]["back"]["locked"] = None  # offline: not proof it was locked
    assert await rules.check_state() == []
    home.state["locks"]["back"]["locked"] = False
    assert await rules.check_state() == []
    home.state["locks"]["back"]["locked"] = True
    await rules.check_state()
    home.state["locks"]["back"]["locked"] = False
    assert len(await rules.check_state()) == 1  # unlocked again: a new problem
    rules.mute("unlocked_night:back")
    now[0] += 13 * 3600
    assert len(await rules.check_state()) == 1  # never quiet for longer than half a day
    rules.mute("garage_auto_close")
    rules.mute("motion_away:kitchen")
    assert set(rules._muted) == {"unlocked_night:back"}
