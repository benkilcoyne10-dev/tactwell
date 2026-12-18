"""Garage open too long: a heads-up at 10 minutes, closed on its own after an hour with nobody in it.

Only ever closing: nothing here can open the garage (that stays behind the user's yes, tests/test_unlock_gate.py)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.autonomy.reactor import Reactor
from basil.autonomy.rules import AnomalyRules, garage_activity
from tests.conftest import CHICAGO
from tests.support_autonomy import FakeHome, FakeNotifier


def at_noon(clock: Any) -> float:
    clock.freeze(datetime(2026, 12, 5, 12, 0, tzinfo=CHICAGO))
    return clock.now().timestamp()


async def test_ten_minutes_then_an_hour(bus, clock) -> None:  # type: ignore[no-untyped-def]
    now = at_noon(clock)
    home = FakeHome(clock)
    rules = AnomalyRules(bus, clock, home, cooldown_s=0)
    home.state["garage"] = {"open": True, "changed_at": now - 9 * 60}
    assert await rules.check_state() == []
    home.state["garage"]["changed_at"] = now - 11 * 60
    fired = await rules.check_state()
    assert [a["key"] for a in fired] == ["garage_open_long"] and "auto" not in fired[0]
    home.state["garage"]["changed_at"] = now - 60 * 60
    fired = await rules.check_state()
    assert fired[0]["key"] == "garage_auto_close" and fired[0]["auto"] is True
    assert fired[0]["text"] == "The garage has been open an hour with no one moving in it."
    assert fired[0]["action"] == {"tool": "set_garage", "args": {"open": False}}  # only ever closing


async def test_training_in_the_garage_gym_holds_the_clock(bus, clock) -> None:  # type: ignore[no-untyped-def]
    now = at_noon(clock)
    home = FakeHome(clock)
    rules = AnomalyRules(bus, clock, home, cooldown_s=0)
    home.state["garage"] = {"open": True, "changed_at": now - 90 * 60}
    home.state["rooms"] = {"gym": {"motion": True}}
    assert await rules.check_state() == []  # mid-session: no alert, no closing on him
    home.state["rooms"] = {"gym": {"motion": False, "last_motion": now - 5 * 60}}
    assert await rules.check_state() == []
    iso = datetime.fromtimestamp(now - 15 * 60, CHICAGO).isoformat()  # Home Assistant gives ISO times
    home.state["rooms"] = {"garage": {"motion": False, "last_motion": iso}}
    assert [a["key"] for a in await rules.check_state()] == ["garage_open_long"]
    assert garage_activity({"rooms": {}}, now) is None
    assert garage_activity({"rooms": {"garage": {"last_motion": "not a time"}}}, now) is None


async def test_auto_close_runs_under_suggest_but_not_off(bus, clock) -> None:  # type: ignore[no-untyped-def]
    at_noon(clock)
    anomaly = {"key": "garage_auto_close", "kind": "garage_open", "severity": "warning", "auto": True,
               "text": "The garage has been open an hour with no one moving in it.", "time": "12:00",
               "action": {"tool": "set_garage", "args": {"open": False}}}
    home, notifier = FakeHome(clock), FakeNotifier()
    out = await Reactor(bus, home, notifier, policy="suggest").handle(anomaly)
    assert out["acted"] and home.calls == [("garage", False, "autonomous")]
    assert notifier.sent[0]["text"] == ("The garage has been open an hour with no one moving in it. "
                                        "I went ahead and closed the garage.")
    assert notifier.sent[0]["urgent"] is False
    off_home = FakeHome(clock)
    assert not (await Reactor(bus, off_home, FakeNotifier(), policy="off").handle(anomaly))["acted"]
    assert off_home.calls == []
    # a plain warning (no auto flag) under suggest still only asks
    plain = dict(anomaly, auto=False, key="garage_open_long")
    ask_home, ask = FakeHome(clock), FakeNotifier()
    await Reactor(bus, ask_home, ask, policy="suggest").handle(plain)
    assert ask_home.calls == [] and ask.sent[0]["text"].endswith("Want me to close the garage?")
    # "auto" can never smuggle in an unsafe step
    sneaky = dict(anomaly, action={"tool": "set_garage", "args": {"open": True}})
    sneaky_home = FakeHome(clock)
    await Reactor(bus, sneaky_home, FakeNotifier(), policy="suggest").handle(sneaky)
    assert sneaky_home.calls == []


async def test_auto_close_can_be_turned_off(bus, clock) -> None:  # type: ignore[no-untyped-def]
    now = at_noon(clock)
    home = FakeHome(clock)
    rules = AnomalyRules(bus, clock, home, cooldown_s=0, garage_auto_close_minutes=0)
    home.state["garage"] = {"open": True, "changed_at": now - 120 * 60}
    assert [a["key"] for a in await rules.check_state()] == ["garage_open_long"]
