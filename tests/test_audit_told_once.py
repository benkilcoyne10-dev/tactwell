"""Audit of Nov 30, second pass leftovers: a price hit told once, and a long flight history that forgets the oldest."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from basil.clock import Clock
from basil.cos import pricewatch as pw
from basil.cos.flying import LANDED_KEY, FlightQuiet
from tests.conftest import CHICAGO


async def test_two_price_checks_at_once_run_one_after_the_other(db, clock) -> None:  # type: ignore[no-untyped-def]
    watch = pw.PriceWatch(db, clock)
    running, peak = [0], [0]

    async def slow_pass() -> dict:
        running[0] += 1
        peak[0] = max(peak[0], running[0])
        await asyncio.sleep(0.02)
        running[0] -= 1
        return {}

    watch._check = slow_pass  # type: ignore[method-assign]
    await asyncio.gather(watch.check(), watch.check())
    assert peak[0] == 1


async def test_the_flight_just_summed_up_is_never_trimmed_away(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 4, 18, 0, tzinfo=CHICAGO))
    db.set_setting(LANDED_KEY, "\n".join(f"ZZ {i:03d}|old" for i in range(40)))  # all sort after "AA ..."
    flight = FlightQuiet(db, clock)
    arr = clock.now() - timedelta(hours=1)
    leg = {"key": "AA 1|new", "dep": arr - timedelta(hours=2), "arr": arr, "code": "AA 1"}

    async def refresh() -> None:
        flight.legs = [leg]

    flight.refresh = refresh  # type: ignore[method-assign]
    await flight.tick()
    kept = db.get_setting(LANDED_KEY).split("\n")
    assert len(kept) == 40 and kept[-1] == "AA 1|new" and "ZZ 000|old" not in kept
    assert "AA 1|new" in flight._done()
