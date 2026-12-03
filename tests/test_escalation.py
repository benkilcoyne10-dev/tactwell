"""Unanswered house alerts escalate, and stop when fixed or acknowledged."""
from __future__ import annotations

from types import SimpleNamespace

from basil.autonomy.escalate import Escalator


class Home:
    def __init__(self):
        self.state = {"garage": {"open": True}, "locks": {"back": {"locked": False}}, "mode": "home"}

    async def get_state(self):
        return self.state


class Notes:
    def __init__(self):
        self.sent = []

    async def notify(self, kind, text, urgent=False, room=None, speak=True):
        self.sent.append((text, urgent))


def ev(**data):
    return SimpleNamespace(data=data)


async def test_ladder_then_stop(bus):
    now = [1000.0]
    home, notes = Home(), Notes()
    esc = Escalator(bus, home, notes, time_fn=lambda: now[0])
    await esc._on_anomaly(ev(key="garage_open_night", kind="garage_open", text="The garage is open at 2 AM."))
    assert await esc.tick() == []  # too soon
    now[0] += 5 * 60
    assert await esc.tick() == ["garage_open_night"]
    assert notes.sent[-1][0].startswith("Still not sorted, 5 minutes on") and notes.sent[-1][1] is False
    now[0] += 10 * 60
    await esc.tick()
    assert notes.sent[-1][0].startswith("Last call.") and notes.sent[-1][1] is True  # urgent: beats quiet hours
    now[0] += 60 * 60
    await esc.tick()
    assert len(notes.sent) == 2 and not esc.open  # stops after the last step


async def test_fixing_or_acknowledging_stops_it(bus):
    now = [0.0]
    home, notes = Home(), Notes()
    esc = Escalator(bus, home, notes, time_fn=lambda: now[0])
    await esc._on_anomaly(ev(key="g", kind="garage_open", text="Garage open."))
    await esc._on_anomaly(ev(key="d", kind="door_unlocked", text="Back door unlocked.",
                             action={"tool": "set_lock", "args": {"door": "back", "locked": True}}))
    await esc._on_anomaly(ev(key="cam", kind="vision", text="Someone on the porch camera."))
    home.state["garage"]["open"] = False  # you closed it
    home.state["locks"]["back"]["locked"] = True  # and locked the door
    assert esc.acknowledge("cam") == 1  # and dismissed the camera alert
    now[0] += 6 * 60
    assert await esc.tick() == [] and notes.sent == [] and not esc.open


async def test_saying_got_it_acknowledges(settings, fake_client):
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        assert app.escalator.simulated  # the test app runs the simulator...
        await app.escalator._on_anomaly(ev(key="sim", kind="vision", text="Movement."))
        assert not app.escalator.open  # ...whose fake alerts are never chased
        app.escalator.simulated = False  # a real house from here on
        await app.escalator._on_anomaly(ev(key="x", kind="vision", text="Movement."))
        reply = await app.chat("Got it.")
        assert "stop chasing that alert" in reply["text"] and not app.escalator.open
        assert fake_client.stream_calls == []
    finally:
        app.db.close()


async def test_simulated_anomalies_are_labelled_silent_and_free(settings, fake_client):
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        app.reactor.policy = "act"
        out = await app.reactor.handle({"kind": "motion_while_away", "key": "m", "time": "11:00", "severity": "alert",
                                        "text": "Motion in the living room while away.",
                                        "action": {"tool": "set_light", "args": {"room": "living_room"}}})
        assert out["text"].startswith("Simulator: ") and fake_client.stream_calls == []  # no paid model call
        assert out["notification"]["kind"] == "simulator" and out["notification"]["spoken"] is False
    finally:
        app.db.close()
