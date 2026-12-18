"""A phone that is home or away, and a house that reports as real, for the presence tests."""
from __future__ import annotations

import ipaddress
import time

from basil.hal.simulator import SimulatedHome
from basil.presence import Presence
from basil.undo import UndoJournal

LAN = [ipaddress.ip_network("192.0.2.0/24")]  # documentation addresses: the home network and the phone are made up


AWAY = {"Peer": {"a": {"HostName": "Pixel 10", "OS": "android", "Online": True, "CurAddr": "[2001:db8::1]:4"}}}


HOME = {"Peer": {"a": {"HostName": "Pixel 10", "OS": "android", "Online": True, "CurAddr": "192.0.2.77:1"}}}


class LiveHome(SimulatedHome):
    """The simulator's devices, reporting as a real house (away mode never runs on the pretend one)."""

    def __init__(self, bus, clock, hardware="home_assistant"):  # type: ignore[no-untyped-def]
        super().__init__(bus, clock)
        self.hardware = hardware
        self.lock_calls = 0

    async def get_state(self):  # type: ignore[no-untyped-def]
        return {**(await super().get_state()), "hardware": self.hardware}

    async def set_lock(self, door, locked, source="user"):  # type: ignore[no-untyped-def]
        self.lock_calls += 1
        return await super().set_lock(door, locked, source)

    async def set_garage(self, open_, source="user"):  # type: ignore[no-untyped-def]
        self.lock_calls += 1
        return await super().set_garage(open_, source)


class Notes:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def notify(self, kind, text, urgent=False, room=None, speak=True):  # type: ignore[no-untyped-def]
        self.sent.append(text)


async def WIRED():  # noqa: N802
    return None


def gone(bus, clock, db, home, autonomy="act", status=AWAY):  # type: ignore[no-untyped-def]
    box = {"status": status}

    async def runner():  # type: ignore[no-untyped-def]
        return box["status"]

    notes = Notes()
    p = Presence(bus, clock, home, notes, device="Pixel 10", autonomy=autonomy, runner=runner, db=db,
                 wifi_fn=WIRED, welcome_after_min=0)
    p.state, p.since = "away", time.time() - 15 * 60  # phone gone 15 minutes
    p.journal = UndoJournal(db, bus, home)
    return p, notes, box
