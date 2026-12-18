import asyncio

from basil.autonomy.motion_lights import MotionLights
from basil.events import EventBus


class Home:
    def __init__(self, sun: str, lit: bool = False, mode: str = "home") -> None:
        self.map = {"lights_on_motion": {"kitchen": "living_room"}, "lights_on_door": {"front": "living_room"}}
        self.states = {"sun.sun": {"state": sun}}
        self.lit, self.mode, self.asked = lit, mode, []

    async def get_state(self):
        return {"mode": self.mode, "rooms": {"living_room": {"light": {"on": self.lit}}}}

    async def set_light(self, room, on=None, source="user"):
        self.asked.append((room, on, source))


def fire(home, topic, data):
    async def run():
        bus = EventBus()
        MotionLights(bus, home).attach()
        await bus.publish(topic, data)
    asyncio.run(run())
    return home.asked


def test_motion_after_dark_turns_the_mapped_light_on():
    assert fire(Home("below_horizon"), "sensor.motion", {"room": "kitchen", "active": True}) == [("living_room", True, "motion")]
    assert fire(Home("below_horizon"), "device.changed", {"kind": "door", "id": "front", "state": {"open": True}}) \
        == [("living_room", True, "motion")]


def test_no_light_by_day_when_lit_when_away_or_unmapped():
    motion = {"room": "kitchen", "active": True}
    assert fire(Home("above_horizon"), "sensor.motion", motion) == []
    assert fire(Home("below_horizon", lit=True), "sensor.motion", motion) == []
    assert fire(Home("below_horizon", mode="away"), "sensor.motion", motion) == []
    assert fire(Home("below_horizon"), "sensor.motion", {"room": "bedroom", "active": True}) == []
    assert fire(Home("below_horizon"), "sensor.motion", {"room": "kitchen", "active": False}) == []
