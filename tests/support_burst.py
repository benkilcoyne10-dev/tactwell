"""A notifier on a frozen afternoon clock that records what it would say."""
from __future__ import annotations

from datetime import datetime

from basil.clock import Clock
from basil.cos.checkins import Notifier
from tests.conftest import CHICAGO


def make(db, bus, window=5.0):
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 12, 2, 14, 0, tzinfo=CHICAGO))  # outside quiet hours
    said: list[str] = []

    async def speak(text, room):
        said.append(text)

    n = Notifier(db, bus, c, speak)
    n.fold_window_s = window
    return n, said
