"""Power watch: Basil's own laptop, low on battery or unplugged before the overnight builds."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.power import PowerWatch
from basil.vitals import battery
from tests.conftest import CHICAGO


class Notes:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def notify(self, kind: str, text: str, **kw: Any) -> dict[str, Any]:
        self.sent.append((kind, text))
        return {"kind": kind, "text": text}


class Battery:
    def __init__(self, percent: int, plugged: bool, minutes_left: int | None = None) -> None:
        self.now = {"percent": percent, "plugged": plugged, "charging": plugged, "minutes_left": minutes_left}

    def __call__(self) -> dict[str, Any]:
        return dict(self.now)


def _watch(db: Any, hour: int, minute: int, bat: Battery) -> tuple[PowerWatch, Notes, Clock]:
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 27, hour, minute, tzinfo=CHICAGO))
    notes = Notes()
    return PowerWatch(db, clock, notes, read=bat), notes, clock


async def test_low_once_per_discharge(db) -> None:  # type: ignore[no-untyped-def]
    bat = Battery(23, plugged=False, minutes_left=41)
    watch, notes, _ = _watch(db, 14, 0, bat)
    said = await watch.tick()
    assert said == "My laptop is at 23% on battery, about 41 minutes left. When it sleeps, I go quiet until it's plugged in."
    assert notes.sent == [("power", said)]
    bat.now["percent"] = 18
    assert await watch.tick() == ""  # said once for this discharge
    bat.now["plugged"] = True
    assert await watch.tick() == ""  # charging: re-armed
    bat.now.update(plugged=False, percent=24, minutes_left=95)
    assert (await watch.tick()).startswith("My laptop is at 24% on battery, about 1 h 35 m left.")


async def test_unplugged_at_a_quarter_to_nine_once(db) -> None:  # type: ignore[no-untyped-def]
    bat = Battery(64, plugged=False)
    watch, notes, clock = _watch(db, 20, 40, bat)
    assert await watch.tick() == ""  # not yet 8:45
    clock.freeze(datetime(2026, 11, 27, 20, 46, tzinfo=CHICAGO))
    said = await watch.tick()
    assert said.startswith("My laptop is on battery at 64%. The overnight builds start at 9")
    assert await watch.tick() == ""  # once a night
    clock.freeze(datetime(2026, 11, 27, 21, 5, tzinfo=CHICAGO))
    assert await watch.tick() == ""  # after 9 the builds are already under way or skipped


async def test_the_evening_line_gives_the_time_left_when_windows_knows_it(db) -> None:  # type: ignore[no-untyped-def]
    watch, _, _ = _watch(db, 20, 46, Battery(64, plugged=False, minutes_left=130))
    assert (await watch.tick()).startswith("My laptop is on battery at 64%, about 2 h 10 m left. The overnight")


async def test_plugged_in_or_no_battery_is_silent(db) -> None:  # type: ignore[no-untyped-def]
    watch, notes, _ = _watch(db, 20, 50, Battery(12, plugged=True))
    assert await watch.tick() == "" and notes.sent == []
    quiet, notes2, _ = _watch(db, 20, 50, lambda: None)  # type: ignore[arg-type]
    assert await quiet.tick() == "" and notes2.sent == []


def test_reading_the_battery_never_raises() -> None:
    reading = battery()  # this PC: a dict, or None on a machine with no battery
    assert reading is None or (0 <= reading["percent"] <= 100 and isinstance(reading["plugged"], bool))


async def test_asked_about_the_laptop(db) -> None:  # type: ignore[no-untyped-def]
    watch, _, _ = _watch(db, 14, 0, Battery(62, plugged=False, minutes_left=125))
    assert await watch.instant("is your laptop plugged in?", True) == ("On battery at 62%, about 2 h 05 m left.", "power")
    watch.read = Battery(90, plugged=True)
    for said in ("what's the laptop battery", "how is your computer's battery", "are you charging", "laptop battery level",
                 "is the pc plugged in", "what's my laptop battery at", "how is the pc's battery"):
        assert await watch.instant(said, True) == ("Plugged in, battery at 90%.", "power"), said
    for other in ("what's my phone battery", "what's the battery", "what's my body battery", "is the car charging"):
        assert await watch.instant(other, True) is None, other
    watch.read = lambda: None
    assert await watch.instant("are you plugged in", True) == ("I can't read a battery on this computer.", "power")


async def test_your_battery_and_free_space(db) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    watch, _, _ = _watch(db, 14, 0, Battery(90, plugged=True))
    for said in ("what's your battery at", "how much battery do you have left"):
        assert await watch.instant(said, True) == ("Plugged in, battery at 90%.", "power"), said
    watch.disk = lambda _: SimpleNamespace(free=212 * 2**30, total=475 * 2**30)
    for said in ("how much free space is there", "how much disk space do you have left?"):
        assert await watch.instant(said, True) == ("212 GB free of 475 GB on this PC.", "disk"), said
    for other in ("how much space is left", "how much free space is on my phone"):
        assert await watch.instant(other, True) is None, other

    def broken(_: str) -> None:
        raise OSError

    watch.disk = broken
    assert await watch.instant("how much free space is there", True) == ("I can't read the disk right now.", "disk")
