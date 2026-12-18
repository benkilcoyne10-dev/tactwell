"""Replay of the 13 times Basil said the user's phone was away (Nov 29 to Dec 10, 2026), each one with motion at home
while it said so. The phone's sightings, the motion sensors and the door sensors come from Home Assistant's history,
as minutes from the moment the phone dropped (tests/data_presence_spells.json). Five were real trips out the door;
the rest were a phone asleep on the house Wi-Fi with the user moving about. Presence now gets every one right: a trip
reads away once he's gone and home at his first step back in; the rest never read away."""
from __future__ import annotations

import ipaddress
import json
from pathlib import Path

import pytest

from basil import presence as pres
from basil.hal.simulator import SimulatedHome
from basil.presence import Presence, recent_motion

LAN = [ipaddress.ip_network("192.168.4.0/24")]
AWAY = {"Peer": {"a": {"HostName": "Pixel 10", "OS": "android", "Online": True, "CurAddr": "[2607:fb91::1]:4"}}}
HOME = {"Peer": {"a": {"HostName": "Pixel 10", "OS": "android", "Online": True, "CurAddr": "192.168.4.77:1"}}}
SPELLS = json.loads((Path(__file__).parent / "data_presence_spells.json").read_text())
# Out the door: the front or garage door 2 to 13 minutes before the phone dropped, then nobody moving for 30 to 100.
TRIPS = {"Dec 01 08:30", "Dec 05 19:57", "Dec 06 10:51", "Dec 06 12:13", "Dec 06 14:03"}
T0 = 1_800_000_000.0  # the moment the phone dropped


class Replay(SimulatedHome):
    """The simulator's house (so nothing reacts to away), with the motion and doors of one spell."""

    def __init__(self, bus, clock, spell):  # type: ignore[no-untyped-def]
        super().__init__(bus, clock)
        self.spell, self.minute = spell, -30.0

    async def get_state(self):  # type: ignore[no-untyped-def]
        seen = [(m, kind) for m, kind in self.spell["events"] if m <= self.minute]
        motion = [m for m, kind in seen if kind == "motion"]
        rooms = {"hall": {"motion": False, "last_motion": T0 + max(motion) * 60}} if motion else {"hall": {}}
        doors_from = self.spell["doors_from"]
        doors = {}
        if doors_from is None or self.minute >= doors_from:
            last = max([m for m, kind in seen if kind == "door"], default=-24 * 60.0)
            doors = {"front": {"open": False, "changed_at": T0 + last * 60}}
        return {**(await super().get_state()), "rooms": rooms, "doors": doors}


async def _replay(spell, bus, clock, db, monkeypatch) -> list[list[float]]:  # type: ignore[no-untyped-def]
    home = Replay(bus, clock, spell)
    box = {"status": HOME}

    async def runner():  # type: ignore[no-untyped-def]
        return box["status"]

    async def wired():  # type: ignore[no-untyped-def]
        return None

    async def someone_home() -> bool:  # what app.py wires in: motion in the last ten minutes
        return recent_motion(await home.get_state(), T0 + home.minute * 60)

    class Quiet:
        async def notify(self, *a, **k):  # type: ignore[no-untyped-def]
            pass

    p = Presence(bus, clock, home, Quiet(), device="Pixel 10", runner=runner, db=db, wifi_fn=wired)
    p.occupied_fn = someone_home
    monkeypatch.setattr(pres.time, "time", lambda: T0 + home.minute * 60)
    spans: list[list[float]] = []  # [first away reading, first home reading after it]
    while home.minute <= spell["back"] + 5:
        box["status"] = AWAY if 0 <= home.minute < spell["back"] else HOME
        state = await p.check()
        if state == "away" and (not spans or len(spans[-1]) == 2):
            spans.append([home.minute])
        elif state != "away" and spans and len(spans[-1]) == 1:
            spans[-1].append(home.minute)
        home.minute += 1
    return spans


@pytest.fixture(autouse=True)
def _lan(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pres, "_local_networks", lambda: LAN)


def test_the_history_holds_all_thirteen_spells() -> None:
    assert len(SPELLS) == 13 and TRIPS <= {s["label"] for s in SPELLS}


@pytest.mark.parametrize("spell", SPELLS, ids=[s["label"] for s in SPELLS])
async def test_each_logged_spell_comes_out_right(spell, bus, clock, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    spans = await _replay(spell, bus, clock, db, monkeypatch)
    motion = [m for m, kind in spell["events"] if kind == "motion"]
    doors = [m for m, kind in spell["events"] if kind == "door"]
    for went, *back in spans:
        # Away only while nobody moves, and home again within two checks of the first motion
        assert back and not [m for m in motion if went - 10 <= m < back[0] - 2], (spell["label"], went, back)
        # ...and only after a way out: a door shortly before the house went quiet (none to see before the sensors)
        doors_in = spell["doors_from"] is None or went >= spell["doors_from"]
        assert not doors_in or [d for d in doors if went - 15 - 10 - 30 <= d <= went], (spell["label"], went)
    if spell["label"] in TRIPS:
        assert spans and spans[0][0] <= 30  # out the door: away within half an hour, not missed
    elif spell["doors_from"] is None:
        # The logged alarm is gone: no away while he was home. Any later one is its own trip, a door then quiet
        # (Dec 3 at +34 min, Dec 4 at +323, Dec 6 at +917: out the door and back through it 30 to 100 min later).
        assert all([d for d in doors if 0 < d < went] for went, *_ in spans)


async def test_motion_while_away_reads_home_without_the_phone(bus, clock, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    spell = {"label": "x", "back": 300, "doors_from": None, "events": [[-5, "door"], [120, "motion"]]}
    spans = await _replay(spell, bus, clock, db, monkeypatch)
    assert len(spans) == 1 and 15 <= spans[0][0] <= 17  # fifteen minutes of missed sightings, not two
    assert len(spans[0]) == 2 and spans[0][1] <= 122  # the phone still says away; the hall says home


async def test_no_door_before_the_phone_went_never_reads_away(bus, clock, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    spell = {"label": "x", "back": 300, "doors_from": None, "events": [[-60, "door"]]}
    assert not await _replay(spell, bus, clock, db, monkeypatch)  # asleep: no way out, nothing changes


async def test_a_short_drop_never_reads_away(bus, clock, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    spell = {"label": "x", "back": 10, "doors_from": None, "events": [[-2, "door"]]}
    assert not await _replay(spell, bus, clock, db, monkeypatch)
