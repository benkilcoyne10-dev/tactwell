"""One-click simulator scenarios for the HUD ("Simulate Delivery at Front Porch", ...).

A scenario only changes simulated state. Everything that follows (vision analysis,
anomaly rules, Basil speaking up, gym sessions) happens through the normal
pipelines, so a scenario is a real end-to-end test of the system.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Awaitable, Callable

from ..events import EventBus
from .simulator import SimulatedHome

ScenarioFn = Callable[["ScenarioRunner"], Awaitable[dict[str, Any]]]

SCENARIOS: dict[str, dict[str, Any]] = {}


def scenario(key: str, title: str, description: str) -> Callable[[ScenarioFn], ScenarioFn]:
    def decorator(fn: ScenarioFn) -> ScenarioFn:
        SCENARIOS[key] = {"key": key, "title": title, "description": description, "fn": fn}
        return fn

    return decorator


class ScenarioRunner:
    def __init__(self, home: SimulatedHome, bus: EventBus) -> None:
        self.home = home
        self.bus = bus
        self.clock = home.clock

    @staticmethod
    def list() -> list[dict[str, str]]:
        return [{k: v for k, v in s.items() if k != "fn"} for s in SCENARIOS.values()]

    async def run(self, key: str) -> dict[str, Any]:
        if key not in SCENARIOS:
            raise KeyError(f"unknown scenario '{key}'. Try: {', '.join(SCENARIOS)}")
        await self.bus.publish("scenario.started", {"scenario": key, "title": SCENARIOS[key]["title"]})
        result = await SCENARIOS[key]["fn"](self)
        result = {"scenario": key, "title": SCENARIOS[key]["title"], **result}
        await self.bus.publish("scenario.finished", result)
        return result


@scenario("delivery_front_porch", "Simulate Delivery at Front Porch",
          "A courier walks up, leaves a parcel on the porch and leaves.")
async def _delivery(r: ScenarioRunner) -> dict[str, Any]:
    await r.home.set_scene({"courier": True, "package": True, "visitor": False}, source="scenario")
    await r.home.trigger_motion("porch", True, source="scenario")
    await r.home.set_scene({"courier": False}, source="scenario")
    await r.home.trigger_motion("porch", False, source="scenario")
    return {"camera": "front_porch", "expect": "package detected on the porch"}


@scenario("garage_open_2am", "Simulate Garage Left Open at 2 AM",
          "Moves the clock to 2:00 AM with the garage door open and nobody around.")
async def _garage_2am(r: ScenarioRunner) -> dict[str, Any]:
    r.clock.set_time_of_day("01:40")
    await r.home.set_house_mode("night", source="scenario")
    await r.home.set_garage(True, source="scenario")
    r.clock.advance(timedelta(minutes=20))
    await r.bus.publish("clock.tick", {"now": r.clock.now().isoformat(), "source": "scenario"})
    return {"camera": "garage", "time": r.clock.now().strftime("%H:%M"),
            "expect": "Basil notices the open garage at night"}


@scenario("visitor_front_door", "Simulate Visitor at Front Door",
          "Someone walks up to the front door and waits.")
async def _visitor(r: ScenarioRunner) -> dict[str, Any]:
    await r.home.set_scene({"visitor": True, "courier": False}, source="scenario")
    await r.home.trigger_motion("porch", True, source="scenario")
    return {"camera": "front_porch", "expect": "a person waiting at the door"}


@scenario("back_door_unlocked_night", "Simulate Back Door Unlocked at Night",
          "Moves the clock to 11:30 PM with the back door unlocked.")
async def _back_door(r: ScenarioRunner) -> dict[str, Any]:
    r.clock.set_time_of_day("23:30")
    await r.home.set_lock("back", False, source="scenario")
    await r.bus.publish("clock.tick", {"now": r.clock.now().isoformat(), "source": "scenario"})
    return {"camera": "backyard", "expect": "Basil flags the unlocked back door"}


@scenario("motion_while_away", "Simulate Motion While Away",
          "Sets the house to away, then motion in the living room.")
async def _away_motion(r: ScenarioRunner) -> dict[str, Any]:
    await r.home.set_house_mode("away", source="scenario")
    await r.home.trigger_motion("living_room", True, source="scenario")
    return {"expect": "Basil raises motion while nobody should be home"}


@scenario("gym_client_arrives", "Simulate Client Arriving at the Home Gym",
          "Motion in the home gym (during a booked slot this starts a session).")
async def _gym(r: ScenarioRunner) -> dict[str, Any]:
    await r.home.set_scene({"gym_people": True}, source="scenario")
    await r.home.trigger_motion("gym", True, source="scenario")
    return {"camera": "gym", "expect": "a gym session starts if a client slot is booked now"}


@scenario("reset", "Reset the House",
          "Everything back to normal: real time, doors locked, garage shut, lights off.")
async def _reset(r: ScenarioRunner) -> dict[str, Any]:
    r.clock.reset()
    r.home.reset()
    await r.bus.publish("scene.changed", {"scene": {}, "source": "scenario"})
    await r.bus.publish("device.changed", {"kind": "reset", "id": "house",
                                           "state": await r.home.get_state(), "source": "scenario"})
    return {"expect": "house back to defaults"}
