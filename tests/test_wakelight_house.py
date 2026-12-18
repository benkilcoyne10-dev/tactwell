"""Wake light in a real house: every room's motion counts for "fell asleep", 90 quiet minutes, the evening kept
through a restart in senses' history, and the owner's own wake plug left alone. All made up."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import test_wakelight_month as month
from basil.cos import wakelight as wl
from basil.cos import wakelight_run
from basil.cos.wakelight_run import Device, WakeLight
from basil.senses.history import History

DAY = date(2026, 10, 20)
EVENING = wl.local_at(DAY - timedelta(days=1), wl.EVENING, month.TZ)
NOW = month.local(DAY, 6, 0)


def test_someone_up_in_another_room_has_not_fallen_asleep() -> None:
    motion = [("bedroom", month.local(DAY - timedelta(days=1), 22, 30))]
    motion += [("living_room", month.local(DAY - timedelta(days=1), 22, 40) + timedelta(minutes=30 * i)) for i in range(6)]
    motion.append(("bedroom", month.local(DAY, 1, 20)))  # bed at last
    assert wl.asleep_from_motion(motion, "bedroom", EVENING, NOW) == month.local(DAY, 1, 20)


def test_an_hour_between_movements_is_not_sleep_yet() -> None:
    """Awake in a room with no sensor leaves gaps over 45 minutes: only 90 quiet minutes count."""
    motion = [("bedroom", month.local(DAY - timedelta(days=1), 22, 0) + timedelta(minutes=60 * i)) for i in range(3)]
    assert wl.asleep_from_motion(motion, "bedroom", EVENING, NOW) == month.local(DAY, 0, 0)


class Restart(month.Base):
    async def test_a_restart_in_the_night_keeps_the_evening_from_senses(self) -> None:
        history = History(self.db)
        senses = SimpleNamespace(on=True, history=history)
        bed = month.local(DAY - timedelta(days=1), 22, 15)
        history.add(bed.timestamp(), "motion", "bedroom", "on")
        history.add(bed.timestamp() + 60, "motion", "bedroom", "off")
        history.add(bed.timestamp() + 120, "light", "bedroom", "off")
        fresh = WakeLight(self.db, self.clock, self.home, google=self.calendar, sunrise=month.no_sunrise,
                          senses=lambda: senses)  # the app came back at 3 AM: nothing in memory
        fresh.note_motion("kitchen", month.local(DAY, 2, 0))  # senses has it: no second copy here
        assert list(fresh.motion) == []
        await self.turn_on(month.me())
        self.clock.set(month.local(DAY, 5, 0))
        night = await fresh.night(fresh.profiles()[0], DAY, self.clock.now(), 1)
        assert night.motion == [("bedroom", bed.astimezone(wl.UTC))]
        plan = wl.plan_morning(fresh.profiles()[0], night, self.clock.now())
        assert plan.asleep_from == "motion" and plan.asleep == bed.astimezone(wl.UTC)

    async def test_with_senses_off_it_keeps_its_own_copy(self) -> None:
        senses = SimpleNamespace(on=False, history=History(self.db))
        wake = WakeLight(self.db, self.clock, self.home, senses=lambda: senses)
        at = month.local(DAY - timedelta(days=1), 22, 0)
        wake.note_motion("bedroom", at)
        assert wake.motion_since(EVENING) == [("bedroom", at.astimezone(wl.UTC))]


async def test_an_extra_never_device_is_no_choice_and_never_switched(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    home = month.FakeHA()
    monkeypatch.setattr(wakelight_run, "extra", lambda key, default: ("switch.placeholder_plug",)
                        if key == "wakelight.never" else default)
    wake = WakeLight(SimpleNamespace(get_setting=lambda *a: "", set_setting=lambda *a: None), None, home)
    assert "switch.placeholder_plug" not in {c["entity"] for c in await wake.choices()}
    with pytest.raises(PermissionError):
        await Device(home, "switch.placeholder_plug").on(100, False)
    assert home.calls == []
