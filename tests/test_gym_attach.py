"""Gym mode listens to motion once, however it is wired."""
from basil.integrations.gym import GymMode


async def test_start_after_attach_listens_once(db, bus, clock) -> None:
    mode = GymMode(db, bus, clock, None)
    mode.attach()  # what the app does
    mode.start()
    assert len(mode._unsubs) == 2
    await mode.stop()


def test_gym_presence_from_the_door():
    import asyncio
    from datetime import timedelta
    from basil.clock import Clock
    from basil.events import EventBus
    from basil.integrations.gym import GymPresence

    async def run() -> None:
        bus, clock = EventBus(), Clock("")
        p = GymPresence(bus, clock, "gym", "garage_entry")
        p.attach()
        door = {"kind": "door", "id": "garage_entry", "state": {"open": True}}
        await bus.publish("device.changed", door)
        assert not p.occupied()  # too early to say
        clock._offset += timedelta(seconds=200)
        assert p.occupied()  # the house stayed quiet: he went in
        await bus.publish("device.changed", door)
        clock._offset += timedelta(seconds=200)
        assert p.occupied()  # opened the door and stayed
        p.ignore = {"bedroom"}
        await bus.publish("device.changed", door)
        await bus.publish("sensor.motion", {"room": "bedroom", "active": True})
        assert p.occupied()  # a sensor that fires on its own doesn't count
        await bus.publish("sensor.motion", {"room": "kitchen", "active": True})
        assert not p.occupied()  # back in the house
        await bus.publish("device.changed", door)
        await bus.publish("sensor.motion", {"room": "gym", "active": True})
        assert p.occupied()  # door, then motion in the gym

    asyncio.run(run())


async def test_signed_out_calendar_never_stops_a_running_session(db, bus, clock) -> None:
    class SignedOut:
        async def events_now(self, now, grace_min=15):
            raise RuntimeError("invalid_grant")

    mode = GymMode(db, bus, clock, SignedOut())
    assert await mode.handle_motion() is None  # no session to start, and no crash
    session = await mode.start_manual("Alex")
    end = clock.now().timestamp() - 60  # the slot is over, so motion asks the calendar about the next one
    db.execute("UPDATE gym_sessions SET scheduled_end=?, last_motion=0 WHERE id=?", (end, session["id"]))
    await mode.handle_motion()
    assert mode.active()["last_motion"] > 0
