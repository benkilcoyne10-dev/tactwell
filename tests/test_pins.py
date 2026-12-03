"""Pin to Today: lapses the next morning, "pin that" pins Basil's last words, never his own "Pinned" reply."""
from __future__ import annotations

from datetime import datetime, timedelta

from basil.clock import Clock
from basil.cos.pins import Pins, pin_until
from tests.conftest import CHICAGO


def _at(h: int, m: int = 0, day: int = 27) -> datetime:
    return datetime(2026, 11, day, h, m, tzinfo=CHICAGO)


def test_expiry_is_the_next_morning() -> None:
    assert pin_until(_at(8)) == _at(5, day=28)  # morning: gone by tomorrow's start
    assert pin_until(_at(18)) == _at(5, day=28)  # evening: 11 hours, gone by morning
    assert pin_until(_at(23, 30)) == _at(5, day=29)  # late: it's for the coming day
    assert pin_until(_at(1)) == _at(5, day=28)  # after midnight: through today
    assert pin_until(_at(4, 59)) == _at(5, day=28)


async def test_pins_lapse_refresh_and_cap(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(_at(9))
    pins = Pins(db, clock)
    first = await pins.add("Airport by 3:33 PM", sub="AA 4482 at 5:33 PM", tab="Today")
    await pins.add("Airport by 3:33 PM", tab="Today")  # again: refreshed, not doubled
    assert [p["text"] for p in pins.list()] == ["Airport by 3:33 PM"]
    for n in range(8):
        await pins.add(f"note {n}")
    assert len(pins.list()) == 6 and pins.list()[-1]["text"] == "note 7"
    clock.freeze(_at(5, 1, day=28))
    assert pins.list() == []  # the next morning: all lapsed
    assert first["until"] == "2026-11-28T05:00-06:00"


async def test_pin_that(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(_at(9))
    pins = Pins(db, clock)
    assert await pins.answer("pin that") == "There's nothing I just said to pin. Long-press a card on Today to pin it."
    pins.shown("You land in Springfield around 12:16 AM: 26 and overcast. Frontier's install is 8 to noon tomorrow. "
               "Your Saturday is otherwise open, and the ENGL outline is due Monday night.")
    said = await pins.answer("Basil, pin that.")
    assert said == "Pinned to Today until tomorrow morning."
    pinned = pins.list()[0]
    assert pinned["kind"] == "said" and pinned["text"].startswith("You land in Springfield around 12:16 AM")
    pins.shown(said)  # Basil's own confirmation comes back through the bus: never the new "last thing"
    await pins.answer("pin it to today")
    assert len(pins.list()) == 1
    assert await pins.answer("pin the tail on the donkey") is None
    clock.freeze(_at(9) + timedelta(minutes=45))
    assert (await pins.answer("pin that")).startswith("There's nothing")  # half an hour on, it's gone stale


async def test_pin_that_reaches_a_spoken_instant_answer(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        said = await app.voice.protocol_runner("status")
        assert said
        assert await app.voice.protocol_runner("pin that")
        [pin] = app.pins.list()
        assert said.startswith(pin["text"].rstrip("…"))
    finally:
        await app.stop()
