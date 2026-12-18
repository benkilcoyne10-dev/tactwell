"""The alert manager (Dec 8, JARVIS research round 1): an open door is said when it starts, then again at most
on a widening schedule (cooldown, 2x, 4x, capped at an hour); "got it" stops it until it clears; "snooze that for
an hour" quiets it for that long; and closing then reopening starts a fresh episode that is said at once."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from basil import protocols
from basil.autonomy.rules import AnomalyRules
from tests.conftest import CHICAGO
from tests.support_autonomy import FakeHome

MIN = 60.0


def _door_rules(clock, now):  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 12, 4, 14, 0, tzinfo=CHICAGO))
    home = FakeHome(clock)
    home.state["doors"] = {"front": {"name": "Front door", "open": True,
                                     "changed_at": clock.now().timestamp() - 30 * MIN}}
    return home, AnomalyRules(home=home, bus=_Bus(), clock=clock, cooldown_s=15 * MIN, time_fn=lambda: now[0])


class _Bus:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def publish(self, topic, data):  # type: ignore[no-untyped-def]
        self.events.append(data)

    def subscribe(self, *a):  # type: ignore[no-untyped-def]
        return lambda: None


async def _said(rules, now, minutes) -> list[float]:  # type: ignore[no-untyped-def]
    """Re-check every minute for ``minutes``; the minutes (from the start) at which the door was said."""
    start, out = now[0], []
    for _ in range(int(minutes)):
        if [a for a in await rules.check_state() if a["key"] == "door_open:front"]:
            out.append(round((now[0] - start) / MIN))
        now[0] += MIN
    return out


async def test_an_open_door_backs_off_15_30_60_then_hourly(clock) -> None:  # type: ignore[no-untyped-def]
    now = [10_000.0]
    _, rules = _door_rules(clock, now)
    # said at once, then 15 min later, then 30 more, then every hour: never every 15 minutes for hours
    assert await _said(rules, now, 230) == [0, 15, 45, 105, 165, 225]


async def test_closing_and_reopening_is_a_new_episode(clock) -> None:  # type: ignore[no-untyped-def]
    now = [10_000.0]
    home, rules = _door_rules(clock, now)
    assert await _said(rules, now, 20) == [0, 15]
    home.state["doors"]["front"]["open"] = False
    await rules.check_state()
    home.state["doors"]["front"].update(open=True, changed_at=clock.now().timestamp() - 30 * MIN)
    assert await _said(rules, now, 2) == [0]  # said at once: the schedule starts over


async def test_snooze_quiets_it_for_that_long_then_it_comes_back(clock) -> None:  # type: ignore[no-untyped-def]
    now = [10_000.0]
    _, rules = _door_rules(clock, now)
    assert await _said(rules, now, 1) == [0]
    assert rules.snooze("door_open:front", 60 * MIN) is True
    assert "door_open:front" in rules.snoozed()
    said = await _said(rules, now, 70)
    assert said and said[0] >= 59  # nothing for the hour, then it's still open: said again
    assert "door_open:front" not in rules.snoozed()


async def test_closing_it_ends_the_snooze(clock) -> None:  # type: ignore[no-untyped-def]
    now = [10_000.0]
    home, rules = _door_rules(clock, now)
    await rules.check_state()
    rules.snooze("door_open:front", 60 * MIN)
    home.state["doors"]["front"]["open"] = False
    await rules.check_state()
    assert rules.snoozed() == {}
    home.state["doors"]["front"].update(open=True, changed_at=clock.now().timestamp() - 30 * MIN)
    assert await _said(rules, now, 1) == [0]


async def test_snoozing_everything_and_what_was_said_lately(clock) -> None:  # type: ignore[no-untyped-def]
    now = [10_000.0]
    _, rules = _door_rules(clock, now)
    await rules.check_state()
    assert rules.recent(30 * MIN) == ["door_open:front"]
    now[0] += 31 * MIN
    assert rules.recent(30 * MIN) == []


def test_snooze_phrases() -> None:
    hour = 3600
    assert protocols.snooze_request("snooze that") == hour  # an hour unless he says
    assert protocols.snooze_request("Snooze it for 30 minutes.") == 30 * 60
    assert protocols.snooze_request("snooze the alert for two hours") == 2 * hour
    assert protocols.snooze_request("snooze for an hour please") == hour
    assert protocols.snooze_request("Basil, snooze that alert for 20 min") == 20 * 60
    assert protocols.snooze_request("snooze garage alerts for an hour") is None  # an area: the snooze_alerts tool
    assert protocols.snooze_request("snooze the front door alert for 20 min") is None
    assert protocols.snooze_request("remind me later") is None
    assert protocols.snooze_request("snooze my 7 am alarm") is None  # an alarm's snooze isn't an alert's
    assert protocols.snooze_request("what does snooze do") is None


async def test_while_away_a_snooze_never_swallows_it(clock) -> None:  # type: ignore[no-untyped-def]
    now = [10_000.0]
    home, rules = _door_rules(clock, now)
    await rules.check_state()
    rules.snooze("door_open:front", 60 * MIN)
    home.state["mode"] = "away"
    now[0] += 16 * MIN
    said = [a for a in await rules.check_state() if a["key"] == "door_open:front"]
    assert said and said[0]["away"] is True


async def test_saying_snooze_leaves_an_away_alert_alone(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        app.escalator.simulated = False
        await app.escalator._on_anomaly(SimpleNamespace(data={"key": "door_away:front", "kind": "door_while_away",
                                                              "away": True, "text": "The front door opened."}))
        reply = await app.chat("snooze that alert")
        assert reply["text"] == "There's no alert to snooze right now." and "door_away:front" in app.escalator.open
    finally:
        app.db.close()


async def test_saying_snooze_quiets_the_alert_and_stops_the_chasing(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        app.escalator.simulated = False
        await app.escalator._on_anomaly(SimpleNamespace(data={"key": "door_open:front", "kind": "door_open",
                                                              "text": "The front door has been open 15 minutes."}))
        reply = await app.chat("Snooze that for an hour.")
        assert reply["text"] == "Okay, I'll leave that alert for an hour."
        assert not app.escalator.open and "door_open:front" in app.rules.snoozed()
        assert fake_client.stream_calls == []  # no model call
        nothing = await app.chat("snooze the alert")
        assert nothing["text"] == "There's no alert to snooze right now."
        assert protocols.snooze_span(1800) == "30 minutes" and protocols.snooze_span(7200) == "2 hours"
    finally:
        app.db.close()
