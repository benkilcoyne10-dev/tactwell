"""Dec 4: the user trains in the garage gym, out of the phone's Bluetooth range, and was welcomed home without leaving.
The house's own sensors veto "away", and a welcome across a restart is kept but not said aloud."""
from __future__ import annotations

import time

import pytest

from basil import presence as pres
from basil.presence import Presence, recent_motion
from tests.support_away import AWAY, HOME, LAN, WIRED, LiveHome, gone


@pytest.fixture(autouse=True)
def _lan(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pres, "_local_networks", lambda: LAN)


def test_recent_motion_reads_any_room_inside_ten_minutes() -> None:
    now = 10_000.0
    assert not recent_motion({}, now) and not recent_motion({"rooms": {"office": {"light": {}}}}, now)
    assert recent_motion({"rooms": {"kitchen": {"motion": True}}}, now)
    assert recent_motion({"rooms": {"kitchen": {"motion": False, "last_motion": now - 300}}}, now)
    assert not recent_motion({"rooms": {"kitchen": {"motion": False, "last_motion": now - 900}}}, now)
    assert not recent_motion({"rooms": {"office": {"motion": True}}}, now, ignore={"office"})
    assert recent_motion({"rooms": {"gym": {"last_motion": "1970-01-01T02:45:00+00:00"}}}, now)  # Home Assistant's


async def test_someone_moving_in_the_house_keeps_the_phone_from_meaning_away(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    box = {"status": HOME, "occupied": True}

    async def runner():  # type: ignore[no-untyped-def]
        return box["status"]

    async def occupied() -> bool:
        return bool(box["occupied"])

    class Spoken:
        sent: list = []

        async def notify(self, kind, text, urgent=False, room=None, speak=True):  # type: ignore[no-untyped-def]
            self.sent.append((text, speak))

    notes = Spoken()
    p = Presence(bus, clock, LiveHome(bus, clock), notes, device="Pixel 10", runner=runner, db=db, wifi_fn=WIRED,
                 welcome_after_min=0, leave_minutes=0, confirm_minutes=0)
    p.occupied_fn = occupied
    await p.check(); await p.check()
    assert p.state == "home"
    box["status"] = AWAY  # the phone drops out of range, in the gym
    await p.check(); await p.check(); await p.check()
    assert p.state == "home" and notes.sent == []
    box["occupied"] = False  # the house has gone quiet: he really left
    await p.check(); await p.check()
    assert p.state == "away"


async def test_no_away_offer_while_someone_is_home(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    home = LiveHome(bus, clock)
    await home.set_light("kitchen", True)
    p, notes, _ = gone(bus, clock, db, home, autonomy="suggest")

    async def occupied() -> bool:
        return True

    p.occupied_fn = occupied
    await p.check()
    assert notes.sent == [] and home.rooms["kitchen"]["light"]["on"]


async def test_a_welcome_across_a_restart_is_kept_but_not_said(bus, clock, db) -> None:  # type: ignore[no-untyped-def]
    db.set_setting("presence.last", f'{{"state": "away", "since": {time.time() - 3600}, "suggested": true}}')
    said: list = []

    class Spoken:
        async def notify(self, kind, text, urgent=False, room=None, speak=True):  # type: ignore[no-untyped-def]
            said.append((text.split(".")[0], speak))

    async def runner():  # type: ignore[no-untyped-def]
        return HOME

    p = Presence(bus, clock, LiveHome(bus, clock), Spoken(), device="Pixel 10", runner=runner, db=db, wifi_fn=WIRED, confirm_minutes=0)
    await p.check(); await p.check()
    assert said == [("Welcome home", False)]
