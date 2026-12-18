import asyncio

from basil.autonomy.rules import AnomalyRules
from basil.events import EventBus


class Home:
    def __init__(self, mode: str) -> None:
        self.mode = mode

    async def get_state(self):
        return {"mode": self.mode}


class Clock:
    def now(self):
        from datetime import datetime
        return datetime(2026, 12, 4, 14, 0)


def run(mode: str, after: str, open_: bool = True) -> list[str]:
    async def go():
        bus, home, seen = EventBus(), Home(mode), []
        rules = AnomalyRules(bus, Clock(), home)
        rules.arrive_grace_s = 0.01
        bus.subscribe("anomaly.detected", lambda e: seen.append(e.data["kind"]))
        bus.subscribe("device.changed", rules.on_door)
        await bus.publish("device.changed", {"kind": "door", "id": "front", "state": {"open": open_}})
        home.mode = after
        await asyncio.sleep(0.05)
        return seen
    return asyncio.run(go())


def test_door_opened_while_away_alerts_after_the_grace():
    assert run("away", "away") == ["door_while_away"]


def test_arriving_leaving_and_closing_stay_quiet():
    assert run("away", "home") == []
    assert run("home", "away") == []
    assert run("away", "away", open_=False) == []
