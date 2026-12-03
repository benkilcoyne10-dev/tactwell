"""Gym mode listens to motion once, however it is wired."""
from basil.integrations.gym import GymMode


async def test_start_after_attach_listens_once(db, bus, clock) -> None:
    mode = GymMode(db, bus, clock, None)
    mode.attach()  # what the app does
    mode.start()
    assert len(mode._unsubs) == 2
    await mode.stop()
