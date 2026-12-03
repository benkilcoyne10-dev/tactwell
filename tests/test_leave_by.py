"""Leave-by from drive times the user teaches: the parsing, the snow buffer, the chip and the one spoken line."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from basil.clock import Clock
from basil.cos.leaveby import LeaveBy, parse_teach, snowy
from tests.conftest import CHICAGO

GAME = {"id": "g1", "title": "Basketball at Northside High", "location": "", "start": "2026-12-04T17:00:00-06:00",
        "end": "2026-12-04T19:00:00-06:00"}


def test_parsing() -> None:
    assert parse_teach("Basil, Northside High is 12 minutes away") == ("Northside High", 12)
    assert parse_teach("the gym is a 7 minute drive") == ("gym", 7)
    assert parse_teach("it takes about 20 minutes to get to the VA clinic") == ("VA clinic", 20)
    assert parse_teach("it is 5 minutes away") is None  # which place?
    assert parse_teach("Northside High is far") is None
    assert parse_teach("my meeting is 30 minutes away") is None  # time until, not a drive
    assert parse_teach("the flight is 90 minutes away") is None
    assert parse_teach("my gym is 8 minutes away") == ("gym", 8)


def test_snow_words_or_freezing_with_precip() -> None:
    assert snowy({"label": "Light snow", "temp_f": 28, "precip_pct": 60})
    assert snowy({"label": "Overcast", "temp_f": 31, "precip_pct": 70})  # freezing and likely: ice
    assert not snowy({"label": "Overcast", "temp_f": 31, "precip_pct": 10})
    assert not snowy({"label": "Rain", "temp_f": 45, "precip_pct": 90})
    assert not snowy(None)


class Cal:
    name = "google"

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return [GAME, {"id": "x", "title": "Dentist", "start": "2026-12-04T16:00:00-06:00", "end": "2026-12-04T16:30:00-06:00"}]


class Weather:
    def __init__(self, label: str) -> None:
        self.label = label

    async def get(self) -> dict[str, Any]:
        return {"hours": [{"time": "2026-12-04T16:00", "temp_f": 27, "precip_pct": 80, "label": self.label}]}


async def test_the_chip_and_one_spoken_line(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 4, 15, 0, tzinfo=CHICAGO))
    said: list[str] = []

    async def say(text: str) -> None:
        said.append(text)

    lb = LeaveBy(db, clock, Cal(), Weather("Partly cloudy"), say=say, home=lambda: True, quiet=lambda: False)
    assert await lb.answer("Basil, Northside High is 12 minutes away") == (
        "Got it: Northside High is 12 minutes away. When something on your calendar is there, I'll say when to leave.")
    up = await lb.upcoming()
    # 27°F with an 80% chance at 4 PM reads as ice ("Partly cloudy" or not): 4:48 becomes 4:38
    assert [(u["event"], u["leave_by"], u["snow"]) for u in up] == [("Basketball at Northside High", "4:38 PM", True)]
    clock.freeze(datetime(2026, 12, 4, 16, 38, tzinfo=CHICAGO))
    line = await lb.tick()
    assert line == ("Time to leave for Basketball at Northside High: Northside High is 12 minutes away, and there's snow in the "
                    "forecast, so I gave you ten more.")
    assert await lb.tick() == "" and len(said) == 1  # once
    assert await lb.answer("forget Northside High") == "Forgotten: the drive to Northside High."
    assert await lb.upcoming() == []


async def test_not_home_or_quiet_means_no_voice(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 4, 16, 50, tzinfo=CHICAGO))
    said: list[str] = []

    async def say(text: str) -> None:
        said.append(text)

    class Dry(Weather):
        async def get(self) -> dict[str, Any]:
            return {"hours": [{"time": "2026-12-04T16:00", "temp_f": 40, "precip_pct": 0, "label": "Clear"}]}

    lb = LeaveBy(db, clock, Cal(), Dry(""), say=say, home=lambda: False, quiet=lambda: False)
    lb.teach("Northside High", 12)
    assert (await lb.upcoming())[0]["leave_by"] == "4:48 PM"  # no snow: no buffer
    assert await lb.tick() == "" and said == []  # away from home: the chip only
    clock.freeze(clock.now() + timedelta(hours=1))
    assert await lb.upcoming() == []  # long past leave-by
