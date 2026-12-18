"""Away mode survives a failed house step and a restart: Basil does what he can, says what he couldn't,
and coming home across a restart still restores the house and fires the arrive reminders."""
from __future__ import annotations

import time

import pytest

from basil import presence as pres
from basil.presence import Presence
from tests.support_away import AWAY, HOME, LAN, WIRED, LiveHome, Notes, gone


@pytest.fixture(autouse=True)
def _lan(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pres, "_local_networks", lambda: LAN)


class Broken(LiveHome):
    """A real house where the named steps fail."""

    fails: set = set()

    async def set_light(self, room, on, *a, **k):  # type: ignore[no-untyped-def]
        if room in self.fails:
            raise RuntimeError("offline")
        return await super().set_light(room, on, *a, **k)

    async def set_thermostat(self, *a, **k):  # type: ignore[no-untyped-def]
        if "heat" in self.fails:
            raise RuntimeError("offline")
        return await super().set_thermostat(*a, **k)

    async def set_house_mode(self, *a, **k):  # type: ignore[no-untyped-def]
        if "mode" in self.fails:
            raise ValueError("house_mode isn't mapped")
        return await super().set_house_mode(*a, **k)


def restarted(bus, clock, db, home, status):  # type: ignore[no-untyped-def]
    async def runner():  # type: ignore[no-untyped-def]
        return status

    notes = Notes()
    p = Presence(bus, clock, home, notes, device="Pixel 10", autonomy="act", runner=runner, db=db,
                 wifi_fn=WIRED, welcome_after_min=0, confirm_minutes=0)
    return p, notes


async def test_one_failed_step_does_not_stop_the_rest(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = Broken(bus, clock)
    await home.set_light("kitchen", True)
    await home.set_light("porch", True)
    home.fails = {"kitchen", "mode"}
    p, notes, _ = gone(bus, clock, db, home)
    await p.check()
    assert home.rooms["porch"]["light"]["on"] is False and home.thermostat["target_f"] == 62
    assert notes.sent == ["You've been out 15 min, so I turned off the front step light and set the heat from 68 to "
                          "62, but I couldn't turn off the kitchen light or put the house in Away. Say \"undo\" to "
                          "put it back."]
    await p.check()
    assert len(notes.sent) == 1


async def test_nothing_working_is_said_with_no_undo(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = Broken(bus, clock)
    home.fails = {"heat", "mode"}
    p, notes, _ = gone(bus, clock, db, home)
    await p.check()
    assert notes.sent == ["You've been out 15 min, so I couldn't set the heat from 68 to 62 or put the house in Away."]
    assert not db.get_setting("presence.away_heat_from")


async def test_heat_comes_back_even_when_away_mode_never_took(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = Broken(bus, clock)
    home.fails = {"mode"}
    p, notes, box = gone(bus, clock, db, home)
    await p.check()
    box["status"] = HOME
    await p.check()
    await p.check()
    assert home.thermostat["target_f"] == 68
    assert notes.sent[-1] == "Welcome home. I've set the heat back to 68."


async def test_a_failed_heat_restore_is_said_and_kept(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = Broken(bus, clock)
    p, notes, box = gone(bus, clock, db, home)
    await p.check()
    home.fails = {"heat"}
    box["status"] = HOME
    await p.check()
    await p.check()
    assert home.house_mode == "home" and db.get_setting("presence.away_heat_from") == "68.0"
    assert notes.sent[-1] == "Welcome home. I've set the house back to Home. I couldn't set the heat back to 68."


async def test_coming_home_across_a_restart_restores_and_reminds(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = LiveHome(bus, clock)
    p, _, box = gone(bus, clock, db, home)
    await p.check()
    p.add_place_reminder("take the bins in", "arrive")
    assert home.house_mode == "away"

    p, notes = restarted(bus, clock, db, home, HOME)
    assert p.state == "unknown" and p.describe() == ""  # nothing claimed before a sighting
    await p.check()
    await p.check()
    assert home.house_mode == "home" and home.thermostat["target_f"] == 68
    assert notes.sent[0] == "Reminder: take the bins in"
    assert notes.sent[1].startswith("Welcome home. I've set the house back to Home and the heat back to 68.")


async def test_still_away_after_a_restart_is_not_done_twice(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = LiveHome(bus, clock)
    p, _, _ = gone(bus, clock, db, home)
    since = p.since
    await p.check()
    await home.set_house_mode("home")  # The user put it back from his phone

    p, notes = restarted(bus, clock, db, home, AWAY)
    p.add_place_reminder("lock up", "leave")
    await p.check()
    await p.check()
    await p.check()
    assert p.state == "away" and p.since == since
    assert notes.sent == [] and home.house_mode == "home" and p.place_reminders()


async def test_an_unknown_phone_after_a_restart_changes_nothing(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = LiveHome(bus, clock)
    await home.set_light("kitchen", True)
    db.set_setting("presence.last", f'{{"state": "away", "since": {time.time() - 3600}, "suggested": false}}')
    p, notes = restarted(bus, clock, db, home, None)
    await p.check()
    await p.check()
    assert p.state == "unknown" and notes.sent == [] and home.rooms["kitchen"]["light"]["on"]
